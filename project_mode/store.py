"""
Per-project index database (SQLite, standard library only): ``<data_dir>/<project id>/index.sqlite3``.

  files    path, language, kind, size, mtime_ns, sha256, lines, chunks, indexed_at
  symbols  where functions / classes / methods are defined
  refs     where names are called, used or imported
  imports  module specifiers per file (resolved to project files by project_mode.modules)

A file's rows are replaced in one transaction (``replace_file``), written after its vectors, so a
crash mid-way leaves the file marked as not indexed and the next run redoes it.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional

from project_mode.symbols import FileFacts

_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY, language TEXT, kind TEXT, size INTEGER, mtime_ns INTEGER,
    sha256 TEXT, lines INTEGER, chunks INTEGER, indexed_at TEXT, parse_error TEXT
);
CREATE TABLE IF NOT EXISTS symbols (
    path TEXT NOT NULL, name TEXT NOT NULL, qualname TEXT NOT NULL, kind TEXT, start_line INTEGER,
    end_line INTEGER, method TEXT
);
CREATE TABLE IF NOT EXISTS refs (
    path TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL, line INTEGER, context TEXT, target TEXT
);
CREATE TABLE IF NOT EXISTS imports (
    path TEXT NOT NULL, spec TEXT NOT NULL, line INTEGER, level INTEGER, names TEXT
);
CREATE INDEX IF NOT EXISTS ix_symbols_name ON symbols(name);
CREATE INDEX IF NOT EXISTS ix_symbols_path ON symbols(path);
CREATE INDEX IF NOT EXISTS ix_refs_name ON refs(name);
CREATE INDEX IF NOT EXISTS ix_refs_path ON refs(path);
CREATE INDEX IF NOT EXISTS ix_imports_path ON imports(path);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ProjectIndexDB:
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

    # ------------------------------------------------------------------ files
    def file_states(self) -> Dict[str, Dict[str, Any]]:
        with self._conn() as c:
            return {r["path"]: dict(r) for r in c.execute("SELECT * FROM files").fetchall()}

    def file_state(self, path: str) -> Optional[Dict[str, Any]]:
        with self._conn() as c:
            r = c.execute("SELECT * FROM files WHERE path = ?", (path,)).fetchone()
            return dict(r) if r else None

    def touch_file(self, path: str, mtime_ns: int, size: int) -> None:
        """Content unchanged (same hash): only remember the new mtime."""
        with self._conn() as c:
            c.execute("UPDATE files SET mtime_ns = ?, size = ? WHERE path = ?", (mtime_ns, size, path))

    def replace_file(self, path: str, *, language: str, kind: str, size: int, mtime_ns: int, sha256: str,
                     lines: int, chunks: int, facts: FileFacts) -> None:
        with self._conn() as c:
            self._delete(c, path)
            c.execute("INSERT INTO files VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (path, language, kind, size, mtime_ns, sha256, lines, chunks, now_iso(), facts.error))
            c.executemany("INSERT INTO symbols VALUES (?,?,?,?,?,?,?)",
                          [(path, s.name, s.qualname, s.kind, s.start_line, s.end_line, s.method) for s in facts.symbols])
            c.executemany("INSERT INTO refs VALUES (?,?,?,?,?,?)",
                          [(path, r.name, r.kind, r.line, r.context, r.target) for r in facts.refs])
            c.executemany("INSERT INTO imports VALUES (?,?,?,?,?)",
                          [(path, i.spec, i.line, i.level, json.dumps(i.names)) for i in facts.imports])

    def remove_files(self, paths: Iterable[str]) -> None:
        with self._conn() as c:
            for p in paths:
                self._delete(c, p)

    @staticmethod
    def _delete(c: sqlite3.Connection, path: str) -> None:
        for table in ("files", "symbols", "refs", "imports"):
            c.execute(f"DELETE FROM {table} WHERE path = ?", (path,))  # table names are constants

    def clear(self) -> None:
        with self._conn() as c:
            for table in ("files", "symbols", "refs", "imports"):
                c.execute(f"DELETE FROM {table}")

    # ------------------------------------------------------------------ reads
    def counts(self) -> Dict[str, int]:
        with self._conn() as c:
            out = {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("files", "symbols", "refs", "imports")}
            out["chunks"] = c.execute("SELECT COALESCE(SUM(chunks), 0) FROM files").fetchone()[0]
            return out

    def all_rows(self, table: str) -> List[Dict[str, Any]]:
        assert table in ("files", "symbols", "refs", "imports")
        with self._conn() as c:
            return [dict(r) for r in c.execute(f"SELECT * FROM {table}").fetchall()]

    def definitions(self, name: str, limit: int = 50) -> List[Dict[str, Any]]:
        """Definitions whose name or qualname equals ``name`` ("login" or "AuthService.login")."""
        with self._conn() as c:
            rows = c.execute("SELECT * FROM symbols WHERE name = ? OR qualname = ? ORDER BY path, start_line LIMIT ?",
                             (name.split(".")[-1], name, limit)).fetchall()
        rows = [dict(r) for r in rows]
        if "." in name:
            exact = [r for r in rows if r["qualname"] == name]
            rows = exact or rows
        return rows

    def references(self, name: str, kinds: Iterable[str] = ("call", "use", "import"), limit: int = 200) -> List[Dict[str, Any]]:
        kinds = list(kinds)
        short = name.split(".")[-1]
        with self._conn() as c:
            q = (f"SELECT * FROM refs WHERE name = ? AND kind IN ({','.join('?' * len(kinds))}) "
                 "ORDER BY path, line LIMIT ?")
            return [dict(r) for r in c.execute(q, (short, *kinds, limit)).fetchall()]

    def symbols_in(self, path: str) -> List[Dict[str, Any]]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM symbols WHERE path = ? ORDER BY start_line", (path,)).fetchall()]
