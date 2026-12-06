"""
Index a user's project: chunks + BGE vectors into ``eih_project_<id>``, symbols/references into the
project's SQLite index.

Reuses the research chunkers unchanged (``ingestion/processors/chunker.UniversalChunker``: Python on
AST boundaries, docs on headings, every chunk within BGE's 512-token window) and the BGE embedder.

Incremental by default: a file is re-indexed only when its size/mtime changed AND its SHA-256
differs from the indexed one; removed files lose their vectors and symbols. ``full=True`` drops the
project's collection and index first. The project folder is only ever read.
"""

from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from qdrant_client.http import models as qm

from knowledge.schemas.artifacts import ArtifactType, KnowledgeChunk, ProgrammingLanguage, SourceFile
from project_mode import scanner
from project_mode.gpu import TempGuard
from project_mode.store import ProjectIndexDB
from project_mode.symbols import FileFacts, extract
from project_mode.vectors import ProjectVectors, point_id

_ARTIFACT = {"code": ArtifactType.SOURCE_CODE, "test": ArtifactType.TEST, "doc": ArtifactType.MARKDOWN,
             "config": ArtifactType.CONFIGURATION}
_PL = {pl.value: pl for pl in ProgrammingLanguage}


class _CachedSyntax:
    """Tree-sitter service wrapper: the symbol extractor and the chunker parse each file once."""

    def __init__(self, svc):
        self.svc = svc
        self._key: Optional[Tuple[str, int, int]] = None
        self._val: Optional[Dict[str, Any]] = None

    def parse(self, lang: str, source: str) -> Dict[str, Any]:
        key = (lang, hash(source), len(source))
        if key != self._key:
            self._val = self.svc.parse(lang, source)
            self._key = key
        return self._val  # type: ignore[return-value]


@dataclass
class IndexReport:
    mode: str = "incremental"
    files_seen: int = 0
    files_indexed: int = 0
    files_unchanged: int = 0
    files_removed: int = 0
    chunks_written: int = 0
    errors: List[Dict[str, str]] = field(default_factory=list)
    skipped: Dict[str, int] = field(default_factory=dict)
    timings_s: Dict[str, float] = field(default_factory=dict)
    gpu_max_temp_c: Optional[int] = None
    gpu_paused_s: float = 0.0
    cancelled: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return dict(self.__dict__)


class ProjectIndexer:
    def __init__(self, project_id: str, root: Path, db: ProjectIndexDB, vectors: ProjectVectors, embedder,
                 chunker=None, syntax=None, *, max_file_bytes: int = 1_000_000, max_data_file_bytes: int = 100_000,
                 embed_batch: int = 64,
                 excluded: Iterable[Path] = (), temp_guard: Optional[TempGuard] = None,
                 progress: Optional[Callable[[Dict[str, Any]], None]] = None,
                 stop: Optional[threading.Event] = None):
        from ingestion.processors.chunker import CodeAwareChunker, UniversalChunker
        self.pid = project_id
        self.root = Path(root).resolve()
        self.db, self.vectors, self.embedder = db, vectors, embedder
        self.syntax = _CachedSyntax(syntax) if syntax is not None else None
        self.chunker = chunker or UniversalChunker(code_chunker=CodeAwareChunker(syntax=self.syntax))
        self.max_file_bytes, self.embed_batch = max_file_bytes, embed_batch
        self.max_data_file_bytes = max_data_file_bytes
        self._known: set = set()  # paths that already have vectors (only these need a delete before upsert)
        self.excluded = list(excluded)
        self.temp_guard = temp_guard
        self._progress = progress or (lambda p: None)
        self.stop = stop or threading.Event()
        self._timers: Dict[str, float] = {}

    # ------------------------------------------------------------------ helpers
    def _t(self, key: str, dt: float) -> None:
        self._timers[key] = self._timers.get(key, 0.0) + dt

    def _facts_and_chunks(self, e: scanner.FileEntry, text: str) -> Tuple[FileFacts, List[KnowledgeChunk]]:
        parsed = None
        if self.syntax is not None and e.kind in ("code", "test") and e.language in ("javascript", "typescript", "java",
                                                                                     "go", "rust", "c", "cpp"):
            from ingestion.processors.syntax_chunker import language_id
            lang = language_id(_PL.get(e.language), e.path)
            if lang:
                try:
                    parsed = self.syntax.parse(lang, text)
                except Exception as exc:  # noqa: BLE001 - service failure: regex symbols + window chunks
                    parsed = {"ok": False, "error": str(exc)[:200]}
        facts = extract(text, e.language, parsed) if e.kind in ("code", "test") else FileFacts()
        art = SourceFile(artifact_id=f"{self.pid}:{e.path}", artifact_type=_ARTIFACT[e.kind], repository=self.pid,
                         source_path=e.path, raw_content=text, language=_PL.get(e.language, ProgrammingLanguage.OTHER),
                         size_bytes=e.size, is_test_file=e.kind == "test")
        try:
            chunks = self.chunker.chunk(art)
        except Exception as exc:  # noqa: BLE001 - e.g. tree-sitter stopped: fall back to the plain chunker
            if self.syntax is None:
                raise
            from ingestion.processors.chunker import CodeAwareChunker, UniversalChunker
            facts.error = (facts.error or "") + f" chunker fallback: {exc}"[:200]
            chunks = UniversalChunker(code_chunker=CodeAwareChunker()).chunk(art)
        return facts, chunks

    @staticmethod
    def _embed_text(path: str, c: KnowledgeChunk) -> str:
        md = c.metadata or {}
        label = md.get("symbol_name") or md.get("section_title")
        head = f"File: {path}" + (f" | {label}" if label and not str(label).startswith("<") else "")
        return f"{head}\n{c.content}"

    def _payload(self, e: scanner.FileEntry, c: KnowledgeChunk) -> Dict[str, Any]:
        md = c.metadata or {}
        symbol = md.get("symbol_name") or md.get("section_title")
        p = {"project_id": self.pid, "path": e.path, "language": e.language, "kind": e.kind,
             "start_line": c.start_line, "end_line": c.end_line, "symbol": symbol,
             "chunk_type": md.get("chunk_type"), "chunk_index": c.chunk_index, "content": c.content}
        if md.get("parts"):
            p.update(part=md.get("part"), parts=md.get("parts"))
        return p

    # ------------------------------------------------------------------ run
    def run(self, paths: Optional[Iterable[str]] = None, full: bool = False) -> IndexReport:
        rep = IndexReport(mode="full" if full else ("paths" if paths is not None else "incremental"))
        self._timers = {}
        t_all = time.perf_counter()
        dim = int(getattr(self.embedder, "embedding_dimension", 384))
        if full:
            self.vectors.drop(self.pid)
            self.db.clear()
        self.vectors.ensure(self.pid, dim)
        states = self.db.file_states()
        self._known = set(states)

        t0 = time.perf_counter()
        self._progress({"phase": "scanning", "files_done": 0, "files_total": 0, "chunks": 0})
        if paths is None:
            res = scanner.scan(self.root, self.max_file_bytes, self.excluded, self.max_data_file_bytes)
            candidates = res.files
            rep.skipped = res.skipped
            seen = {e.path for e in candidates}
            removed = sorted(p for p in states if p not in seen)
        else:
            candidates, removed = self._resolve_paths(paths, states)
        self._t("scan", time.perf_counter() - t0)
        rep.files_seen = len(candidates)

        if removed:
            t0 = time.perf_counter()
            self.vectors.delete_paths(self.pid, removed)
            self.db.remove_files(removed)
            rep.files_removed = len(removed)
            self._t("write", time.perf_counter() - t0)

        pending: List[Tuple[scanner.FileEntry, str, int, FileFacts, List[KnowledgeChunk]]] = []
        n_pending = 0
        for i, e in enumerate(candidates):
            if self.stop.is_set():
                rep.cancelled = True
                break
            st = states.get(e.path)
            if st and not full and st["mtime_ns"] == e.mtime_ns and st["size"] == e.size:
                rep.files_unchanged += 1
                continue
            t0 = time.perf_counter()
            try:
                data = e.abs_path.read_bytes()
            except OSError as exc:
                rep.errors.append({"path": e.path, "error": f"read: {exc}"[:200]})
                continue
            sha = hashlib.sha256(data).hexdigest()
            self._t("read_hash", time.perf_counter() - t0)
            if st and not full and st["sha256"] == sha:
                self.db.touch_file(e.path, e.mtime_ns, e.size)
                rep.files_unchanged += 1
                continue
            text = data.decode("utf-8", errors="replace")
            t0 = time.perf_counter()
            try:
                facts, chunks = self._facts_and_chunks(e, text)
            except Exception as exc:  # noqa: BLE001 - one bad file never stops the project
                rep.errors.append({"path": e.path, "error": f"chunk: {exc}"[:200]})
                continue
            finally:
                self._t("parse_chunk", time.perf_counter() - t0)
            lines = text.count("\n") + (0 if text.endswith("\n") else 1)
            pending.append((e, sha, lines, facts, chunks))
            n_pending += len(chunks)
            if n_pending >= self.embed_batch * 8:
                self._flush(pending, rep)
                pending, n_pending = [], 0
            if i % 25 == 0:
                self._progress({"phase": "indexing", "files_done": i + 1, "files_total": len(candidates),
                                "chunks": rep.chunks_written})
        if pending:
            self._flush(pending, rep)
        self._progress({"phase": "done", "files_done": len(candidates), "files_total": len(candidates),
                        "chunks": rep.chunks_written})
        if self.temp_guard is not None:
            rep.gpu_max_temp_c, rep.gpu_paused_s = self.temp_guard.max_seen, round(self.temp_guard.paused_s, 1)
        self._timers["total"] = time.perf_counter() - t_all
        rep.timings_s = {k: round(v, 3) for k, v in self._timers.items()}
        return rep

    def _flush(self, pending, rep: IndexReport) -> None:
        texts: List[str] = []
        owners: List[Tuple[scanner.FileEntry, KnowledgeChunk]] = []
        for e, _sha, _lines, _facts, chunks in pending:
            for c in chunks:
                texts.append(self._embed_text(e.path, c))
                owners.append((e, c))
        t0 = time.perf_counter()
        # One encode call per flush: sentence-transformers sorts its inputs by length inside a call, so
        # batches of similar length pad less. The temperature guard runs once per flush.
        if self.temp_guard is not None:
            self.temp_guard.check()
        vecs: List[List[float]] = self.embedder.embed_batch(texts, batch_size=self.embed_batch) if texts else []
        self._t("embed", time.perf_counter() - t0)
        t0 = time.perf_counter()
        # Only files that were indexed before have old points. In the local Qdrant a delete-by-filter scans
        # the whole collection, so skipping it for new files matters (PROGRESS-A 2026-12-06).
        self.vectors.delete_paths(self.pid, [e.path for e, *_ in pending if e.path in self._known])
        points = [qm.PointStruct(id=point_id(self.pid, e.path, c.chunk_index), vector=v, payload=self._payload(e, c))
                  for (e, c), v in zip(owners, vecs)]
        self.vectors.upsert(self.pid, points)
        for e, sha, lines, facts, chunks in pending:
            self.db.replace_file(e.path, language=e.language, kind=e.kind, size=e.size, mtime_ns=e.mtime_ns,
                                 sha256=sha, lines=lines, chunks=len(chunks), facts=facts)
        self._t("write", time.perf_counter() - t0)
        rep.files_indexed += len(pending)
        rep.chunks_written += len(points)

    def _resolve_paths(self, paths: Iterable[str], states: Dict[str, Dict[str, Any]]):
        """Changed paths (files or folders, project-relative) -> (entries to (re)index, paths to remove)."""
        cands: Dict[str, scanner.FileEntry] = {}
        removed = set()
        for raw in paths:
            p = str(raw).replace("\\", "/").strip("/")
            if not p or p.startswith("../"):
                continue
            absp = self.root / p
            if absp.is_dir():
                sub = scanner.scan(absp, self.max_file_bytes, self.excluded, self.max_data_file_bytes)
                known_under = {k for k in states if k.startswith(p + "/")}
                for e in sub.files:
                    rel = f"{p}/{e.path}"
                    full_e = scanner.check_path(self.root, rel, self.max_file_bytes, self.excluded, self.max_data_file_bytes)
                    if full_e:
                        cands[rel] = full_e
                removed |= {k for k in known_under if k not in cands}
                continue
            e = scanner.check_path(self.root, p, self.max_file_bytes, self.excluded, self.max_data_file_bytes)
            if e is not None:
                cands[p] = e
            else:
                removed |= {k for k in states if k == p or k.startswith(p + "/")}
        return [cands[k] for k in sorted(cands)], sorted(removed)
