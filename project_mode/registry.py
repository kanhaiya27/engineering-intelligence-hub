"""
The local list of opened projects: ``<data_dir>/registry.sqlite3`` (SQLite, standard library).

One row per project folder (the same folder opened twice is the same project). ``status`` is one of
queued | indexing | ready | error | interrupted.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from project_mode.store import now_iso

_SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL, path_key TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL, error TEXT, files INTEGER DEFAULT 0, chunks INTEGER DEFAULT 0,
    symbols INTEGER DEFAULT 0, refs INTEGER DEFAULT 0, modules INTEGER DEFAULT 0,
    created_at TEXT NOT NULL, last_indexed_at TEXT, last_index_seconds REAL, last_report TEXT
);
"""
FIELDS = {"name", "status", "error", "files", "chunks", "symbols", "refs", "modules", "last_indexed_at",
          "last_index_seconds", "last_report"}


def path_key(path: Path) -> str:
    return os.path.normcase(str(Path(path).resolve()))


class ProjectRegistry:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript(_SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(self.path, timeout=30)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

    def add(self, path: Path, name: Optional[str] = None) -> Dict[str, Any]:
        """Register a folder; returns the existing project if this folder is already registered."""
        root = Path(path).resolve()
        key = path_key(root)
        with self._conn() as c:
            r = c.execute("SELECT * FROM projects WHERE path_key = ?", (key,)).fetchone()
            if r:
                return dict(r)
            pid = uuid.uuid4().hex[:12]
            c.execute("INSERT INTO projects (id, name, path, path_key, status, created_at) VALUES (?,?,?,?,?,?)",
                      (pid, (name or root.name or str(root))[:120], str(root), key, "queued", now_iso()))
            return dict(c.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone())

    def get(self, pid: str) -> Optional[Dict[str, Any]]:
        with self._conn() as c:
            r = c.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
            return dict(r) if r else None

    def list(self) -> List[Dict[str, Any]]:
        with self._conn() as c:
            return [dict(r) for r in c.execute(
                "SELECT * FROM projects ORDER BY COALESCE(last_indexed_at, created_at) DESC").fetchall()]

    def update(self, pid: str, **fields: Any) -> None:
        bad = set(fields) - FIELDS
        if bad:
            raise ValueError(f"unknown fields {bad}")
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)  # keys checked against FIELDS above
        with self._conn() as c:
            c.execute(f"UPDATE projects SET {cols} WHERE id = ?", (*fields.values(), pid))

    def delete(self, pid: str) -> bool:
        with self._conn() as c:
            return c.execute("DELETE FROM projects WHERE id = ?", (pid,)).rowcount > 0
