"""
Live updates: watch a project folder and hand changed paths to the indexer after a quiet period.

watchdog reports created / modified / deleted / moved files and folders. Events in default-skipped
folders (``.git``, ``node_modules``, ``.venv*``, ...) or in the EIH data folder are dropped here; the
indexer applies the full rules (.gitignore, size, type) and its mtime + hash check, so an event for
an unchanged or ignored file costs nothing.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Callable, Iterable, Optional, Set

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from project_mode.scanner import DEFAULT_SKIP_DIRS, SKIP_DIR_PREFIXES, SKIP_DIR_SUFFIXES


def _skipped_part(rel: str) -> bool:
    for part in rel.split("/")[:-1]:
        low = part.lower()
        if low in DEFAULT_SKIP_DIRS or low.startswith(SKIP_DIR_PREFIXES) or low.endswith(SKIP_DIR_SUFFIXES):
            return True
    return False


class ProjectWatcher(FileSystemEventHandler):
    def __init__(self, root: Path, on_changes: Callable[[Set[str]], bool], debounce_s: float = 1.5,
                 excluded: Iterable[Path] = ()):
        """``on_changes(paths)`` returns False when it could not run now (e.g. indexing busy): retried."""
        self.root = Path(root).resolve()
        self.on_changes = on_changes
        self.debounce_s = debounce_s
        self.excluded = [Path(p).resolve() for p in excluded]
        self._pending: Set[str] = set()
        self._last_event = 0.0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._observer: Optional[Observer] = None
        self._thread: Optional[threading.Thread] = None
        self.events_seen = 0
        self.batches = 0

    # ------------------------------------------------------------------ events
    def _rel(self, p: str) -> Optional[str]:
        try:
            ap = Path(p).resolve()
            rel = ap.relative_to(self.root).as_posix()
        except (ValueError, OSError):
            return None
        for ex in self.excluded:
            try:
                ap.relative_to(ex)
                return None
            except ValueError:
                pass
        if rel in ("", "."):
            return None
        return None if _skipped_part(rel + "/_") else rel  # every part, the last one included

    def add(self, rel_paths: Iterable[str]) -> None:
        with self._lock:
            self._pending.update(rel_paths)
            self._last_event = time.monotonic()

    def on_any_event(self, event: FileSystemEvent) -> None:  # noqa: D401 - watchdog callback
        if event.event_type in ("opened", "closed_no_write"):
            return
        if event.is_directory and event.event_type == "modified":
            return  # a folder's mtime changes with every file event inside it
        rels = [self._rel(event.src_path)]
        if getattr(event, "dest_path", None):
            rels.append(self._rel(event.dest_path))
        rels = [r for r in rels if r]
        if rels:
            self.events_seen += 1
            self.add(rels)

    # ------------------------------------------------------------------ loop
    def _loop(self) -> None:
        while not self._stop.wait(0.25):
            with self._lock:
                ready = self._pending and time.monotonic() - self._last_event >= self.debounce_s
                batch = set(self._pending) if ready else set()
                if ready:
                    self._pending.clear()
            if batch:
                ok = False
                try:
                    ok = self.on_changes(batch) is not False
                except Exception:  # noqa: BLE001 - keep watching; the manager records the error
                    ok = True
                if ok:
                    self.batches += 1
                else:
                    self.add(batch)  # busy: try again after the next quiet period

    def start(self) -> None:
        self._observer = Observer()
        self._observer.schedule(self, str(self.root), recursive=True)
        self._observer.daemon = True
        self._observer.start()
        self._thread = threading.Thread(target=self._loop, daemon=True, name=f"eih-watch-{self.root.name}")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._observer is not None:
            self._observer.stop()
            self._observer.join(timeout=5)
        if self._thread is not None:
            self._thread.join(timeout=5)

    @property
    def running(self) -> bool:
        return bool(self._observer and self._observer.is_alive())
