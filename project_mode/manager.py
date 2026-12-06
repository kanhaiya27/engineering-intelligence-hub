"""
Project mode service for the API: open / list / delete projects, background indexing with
progress, live re-indexing (watchdog), the module map and symbol lookups.

Safety: the user's project folder is only read. Everything Project mode writes goes under
``data_dir`` (registry, ``<id>/index.sqlite3``, the embedded Qdrant). Deleting a project removes
only its own ``eih_project_<id>`` collection and its index folder, never the project folder.
"""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from core.logging import get_logger
from project_mode.config import data_dir as _cfg_data_dir
from project_mode.config import projects_config
from project_mode.gpu import TempGuard
from project_mode.indexer import ProjectIndexer
from project_mode.modules import build_module_map
from project_mode.registry import ProjectRegistry
from project_mode.scanner import IGNORE_FILES
from project_mode.store import ProjectIndexDB, now_iso
from project_mode.vectors import ProjectVectors, collection_name, make_client
from project_mode.watcher import ProjectWatcher

logger = get_logger(__name__)


class ProjectError(ValueError):
    """A request the manager refuses (bad path, unknown project, busy)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class ProjectManager:
    def __init__(self, data_dir: Optional[Path] = None, *, cfg: Optional[Dict[str, Any]] = None,
                 vectors: Optional[ProjectVectors] = None, embedder=None, syntax: Any = "auto",
                 watch: Optional[bool] = None, temp_guard: bool = True):
        self.cfg = dict(cfg or projects_config())
        self.data_dir = Path(data_dir or _cfg_data_dir(self.cfg)).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.registry = ProjectRegistry(self.data_dir / "registry.sqlite3")
        self._vectors, self._embedder, self._syntax = vectors, embedder, syntax
        self.watch = bool(self.cfg.get("watch", True) if watch is None else watch)
        self.use_temp_guard = temp_guard
        self._lock = threading.RLock()
        self._run_locks: Dict[str, threading.Lock] = {}
        self._progress: Dict[str, Dict[str, Any]] = {}
        self._threads: Dict[str, threading.Thread] = {}
        self._stops: Dict[str, threading.Event] = {}
        self._watchers: Dict[str, ProjectWatcher] = {}
        self._stores: Dict[str, Any] = {}

    # ------------------------------------------------------------------ lazy services
    def vectors(self) -> ProjectVectors:
        with self._lock:
            if self._vectors is None:
                self._vectors = ProjectVectors(make_client(str(self.cfg.get("qdrant_mode", "embedded")), self.data_dir))
            return self._vectors

    def embedder(self):
        with self._lock:
            if self._embedder is None:
                from knowledge.vector.embeddings import BGEEmbeddingModel
                self._embedder = BGEEmbeddingModel()
            return self._embedder

    def syntax(self):
        """The WASM tree-sitter service if Node and tools/treesitter are installed, else None (regex)."""
        with self._lock:
            if self._syntax == "auto":
                self._syntax = None
                if self.cfg.get("tree_sitter", True):
                    try:
                        from ingestion.processors.syntax_chunker import TreeSitterService
                        svc = TreeSitterService()
                        if svc.parse("javascript", "function probe() {}\n").get("ok"):
                            self._syntax = svc
                    except Exception as exc:  # noqa: BLE001 - optional: regex fallback
                        logger.info(f"Project mode: tree-sitter unavailable, using regex symbols ({exc})")
            return self._syntax

    def db(self, pid: str) -> ProjectIndexDB:
        collection_name(pid)  # validates the id (no path tricks)
        return ProjectIndexDB(self.data_dir / pid / "index.sqlite3")

    # ------------------------------------------------------------------ projects
    def validate_path(self, path: str) -> Path:
        if not path or not str(path).strip():
            raise ProjectError("path is required")
        p = Path(str(path).strip().strip('"')).expanduser()
        if not p.is_absolute():
            raise ProjectError("path must be absolute (e.g. C:\\code\\myproject)")
        if not p.exists():
            raise ProjectError(f"folder not found: {p}")
        if not p.is_dir():
            raise ProjectError(f"not a folder: {p}")
        p = p.resolve()
        if p.parent == p:
            raise ProjectError("a whole drive is too broad: open a project folder")
        if p == Path.home().resolve():
            raise ProjectError("the home folder is too broad: open a project folder")
        if p == self.data_dir or self.data_dir in p.parents:
            raise ProjectError("this folder is EIH's own data folder")
        return p

    def open(self, path: str, name: Optional[str] = None, index: bool = True) -> Dict[str, Any]:
        root = self.validate_path(path)
        rec = self.registry.add(root, name)
        if index and rec["status"] in ("queued", "error", "interrupted"):
            self.reindex(rec["id"])
        elif self.watch and rec["status"] == "ready":
            self._start_watcher(rec["id"])
        return self.get(rec["id"])

    def _record(self, pid: str) -> Dict[str, Any]:
        rec = self.registry.get(pid)
        if rec is None:
            raise ProjectError(f"project {pid} not found", 404)
        return rec

    def get(self, pid: str) -> Dict[str, Any]:
        rec = self._record(pid)
        out = {k: v for k, v in rec.items() if k not in ("path_key", "last_report")}
        out["last_report"] = json.loads(rec["last_report"]) if rec.get("last_report") else None
        out["collection"] = collection_name(pid)
        out["progress"] = self._progress.get(pid)
        out["indexing"] = self.busy(pid)
        w = self._watchers.get(pid)
        out["watching"] = bool(w and w.running)
        out["model"] = str(self.cfg.get("model"))
        return out

    def list(self) -> List[Dict[str, Any]]:
        return [self.get(r["id"]) for r in self.registry.list()]

    def busy(self, pid: str) -> bool:
        lock = self._run_locks.get(pid)
        return bool(lock and lock.locked())

    def delete(self, pid: str) -> Dict[str, Any]:
        self._record(pid)
        stop = self._stops.get(pid)
        if stop:
            stop.set()
        t = self._threads.get(pid)
        if t and t.is_alive():
            t.join(timeout=60)
        w = self._watchers.pop(pid, None)
        if w:
            w.stop()
        self._stores.pop(pid, None)
        dropped = self.vectors().drop(pid)
        folder = self.data_dir / pid
        removed: List[str] = []
        import gc
        gc.collect()  # apps.api.storage leaves SQLite connections to the GC; on Windows an open one locks the file
        if folder.is_dir():
            for child in folder.iterdir():
                if child.name == "backups":  # Phase 4 undo data is kept until the user removes it
                    continue
                shutil.rmtree(child) if child.is_dir() else child.unlink()
                removed.append(child.name)
        self.registry.delete(pid)
        self._progress.pop(pid, None)
        return {"deleted": pid, "collection": collection_name(pid), "collection_dropped": dropped,
                "index_files_removed": removed}

    # ------------------------------------------------------------------ indexing
    def reindex(self, pid: str, full: bool = False, wait: bool = False) -> bool:
        """Start (or with wait=True, run) an index pass. False = already indexing."""
        self._record(pid)
        if self.busy(pid):
            return False
        self._progress[pid] = {"phase": "queued", "files_done": 0, "files_total": 0, "chunks": 0,
                               "full": full, "started_at": now_iso()}
        if wait:
            return self._run(pid, None, full)
        t = threading.Thread(target=self._run, args=(pid, None, full), daemon=True, name=f"eih-index-{pid}")
        self._threads[pid] = t
        t.start()
        return True

    def update_paths(self, pid: str, paths: Iterable[str]) -> bool:
        """Re-index only these project-relative paths (watcher). False = busy, try later.
        A changed .gitignore / .eihignore changes which files belong to the index: rescan everything."""
        paths = sorted(set(paths))
        if any(p.rsplit("/", 1)[-1] in IGNORE_FILES for p in paths):
            return self._run(pid, None, False)
        return self._run(pid, paths, False)

    def _run(self, pid: str, paths: Optional[List[str]], full: bool) -> bool:
        lock = self._run_locks.setdefault(pid, threading.Lock())
        if not lock.acquire(blocking=False):
            return False
        try:
            rec = self.registry.get(pid)
            if rec is None:
                return True
            if paths is None:
                self.registry.update(pid, status="indexing", error=None)
            stop = self._stops.setdefault(pid, threading.Event())
            stop.clear()

            def progress(p: Dict[str, Any]) -> None:
                self._progress[pid] = {**self._progress.get(pid, {}), **p}

            guard = None
            if self.use_temp_guard:
                guard = TempGuard(max_c=int(self.cfg.get("max_gpu_temp_c", 85)),
                                  on_wait=lambda t: progress({"phase": f"cooling (GPU {t} C)"}))
            indexer = ProjectIndexer(pid, Path(rec["path"]), self.db(pid), self.vectors(), self.embedder(),
                                     syntax=self.syntax(), max_file_bytes=int(self.cfg.get("max_file_bytes", 1_000_000)),
                                     max_data_file_bytes=int(self.cfg.get("max_data_file_bytes", 100_000)),
                                     embed_batch=int(self.cfg.get("embed_batch", 64)), excluded=[self.data_dir],
                                     temp_guard=guard, progress=progress, stop=stop)
            try:
                if not Path(rec["path"]).is_dir():
                    raise FileNotFoundError(f"project folder is gone: {rec['path']}")
                rep = indexer.run(paths=paths, full=full)
            except Exception as exc:  # noqa: BLE001 - shown to the user, never hidden
                logger.exception(f"Project {pid} indexing failed")
                self.registry.update(pid, status="error", error=str(exc)[:500])
                progress({"phase": "error", "error": str(exc)[:500]})
                return True
            if rep.cancelled:
                return True
            counts = self.db(pid).counts()
            mm = build_module_map(self.db(pid))
            fields: Dict[str, Any] = dict(files=counts["files"], chunks=self.vectors().count(pid),
                                          symbols=counts["symbols"], refs=counts["refs"],
                                          modules=mm["stats"]["modules"], status="ready", error=None)
            if paths is None:
                fields.update(last_indexed_at=now_iso(), last_index_seconds=rep.timings_s.get("total"),
                              last_report=json.dumps(rep.to_dict()))
            self.registry.update(pid, **fields)
            progress({"phase": "ready", "last_run": {"mode": rep.mode, "files_indexed": rep.files_indexed,
                                                     "files_removed": rep.files_removed,
                                                     "seconds": rep.timings_s.get("total"), "at": now_iso(),
                                                     "paths": (paths or [])[:20]}})
            if self.watch:
                self._start_watcher(pid)
            return True
        finally:
            lock.release()

    def wait(self, pid: str, timeout: float = 600) -> None:
        t = self._threads.get(pid)
        if t is not None:
            t.join(timeout)

    # ------------------------------------------------------------------ watcher
    def _start_watcher(self, pid: str) -> None:
        with self._lock:
            w = self._watchers.get(pid)
            if w and w.running:
                return
            rec = self.registry.get(pid)
            if rec is None or not Path(rec["path"]).is_dir():
                return
            w = ProjectWatcher(Path(rec["path"]), lambda paths, _pid=pid: self.update_paths(_pid, paths),
                               debounce_s=float(self.cfg.get("watch_debounce_s", 1.5)), excluded=[self.data_dir])
            try:
                w.start()
            except Exception as exc:  # noqa: BLE001 - manual Reindex still works
                logger.warning(f"Project {pid}: file watcher failed to start: {exc}")
                return
            self._watchers[pid] = w

    def resume(self) -> None:
        """At API start: catch up on changes made while EIH was closed, then watch again."""
        for rec in self.registry.list():
            if rec["status"] == "indexing":
                self.registry.update(rec["id"], status="interrupted")
            if Path(rec["path"]).is_dir():
                self.reindex(rec["id"])

    # ------------------------------------------------------------------ queries
    def module_map(self, pid: str) -> Dict[str, Any]:
        self._record(pid)
        return {"project_id": pid, **build_module_map(self.db(pid))}

    def symbol(self, pid: str, name: str) -> Dict[str, Any]:
        self._record(pid)
        db = self.db(pid)
        refs = db.references(name)
        return {"project_id": pid, "name": name, "definitions": db.definitions(name),
                "calls": [r for r in refs if r["kind"] == "call"],
                "uses": [r for r in refs if r["kind"] == "use"],
                "imports": [r for r in refs if r["kind"] == "import"]}

    def conversations(self, pid: str):
        """This project's chat history: ``<data_dir>/<id>/chat.sqlite3`` (separate from /chat's history)."""
        self._record(pid)
        from apps.api.storage import ConversationStore
        with self._lock:
            store = self._stores.get(pid)
            if store is None:
                store = self._stores[pid] = ConversationStore(self.data_dir / pid / "chat.sqlite3")
            return store

    def read_file(self, pid: str, path: str, start: int = 1, end: Optional[int] = None,
                  max_lines: int = 400) -> Dict[str, Any]:
        """Lines of an INDEXED file of the project (read-only). Paths that are not in the index (git-ignored,
        outside the folder, ``..``) are refused, so this never shows a file the indexer skipped."""
        rec = self._record(pid)
        path = str(path or "").replace("\\", "/").lstrip("/")
        row = self.db(pid).file_state(path)
        if row is None:
            raise ProjectError(f"not an indexed file of this project: {path}", 404)
        root = Path(rec["path"]).resolve()
        target = (root / path).resolve()
        if root not in target.parents:
            raise ProjectError("path outside the project", 400)
        try:
            lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as exc:
            raise ProjectError(f"cannot read {path}: {exc}", 404) from exc
        start = max(1, int(start or 1))
        end = min(len(lines), int(end or start + 59), start + max_lines - 1)
        return {"project_id": pid, "path": path, "language": row["language"], "start_line": start, "end_line": end,
                "total_lines": len(lines), "content": "\n".join(lines[start - 1:end])}

    def close(self) -> None:
        for stop in self._stops.values():
            stop.set()
        for w in list(self._watchers.values()):
            w.stop()
        self._watchers.clear()
        for t in list(self._threads.values()):
            t.join(timeout=30)
        if self._vectors is not None:
            self._vectors.close()
        if self._syntax not in (None, "auto"):
            try:
                self._syntax.close()
            except Exception:  # noqa: BLE001
                pass
