"""
One Qdrant collection per project: ``eih_project_<id>``.

Every operation checks the collection name against that pattern, so Project mode can never create,
write or delete any other collection (the research ``eih_knowledge_v2`` included).

Client modes (``app.projects.qdrant_mode``):
  embedded  local files under ``<data_dir>/qdrant`` (qdrant-client local mode; no Docker, no server)
  server    the Qdrant server of ``settings.vector_store`` (Docker)
  memory    in-memory (tests)
"""

from __future__ import annotations

import re
import threading
import uuid
import warnings
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from qdrant_client import QdrantClient
from qdrant_client.http import models as qm

PREFIX = "eih_project_"
_ID_RE = re.compile(r"^[a-z0-9]{6,32}$")


def collection_name(project_id: str) -> str:
    if not _ID_RE.match(project_id or ""):
        raise ValueError(f"invalid project id {project_id!r}")
    return PREFIX + project_id


def point_id(project_id: str, path: str, index: int) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"eih-project:{project_id}:{path}:{index}"))


def make_client(mode: str, data_dir: Optional[Path] = None) -> QdrantClient:
    if mode == "memory":
        return QdrantClient(":memory:")
    if mode == "embedded":
        assert data_dir is not None
        path = Path(data_dir) / "qdrant"
        path.mkdir(parents=True, exist_ok=True)
        return QdrantClient(path=str(path))
    if mode == "server":
        from core.config import settings
        return QdrantClient(host=settings.vector_store.host, port=settings.vector_store.port)
    raise ValueError(f"unknown qdrant_mode {mode!r}")


def _tune_local(client: QdrantClient, name: str) -> bool:
    """Embedded mode only: switch the collection's SQLite file to WAL + synchronous=NORMAL.

    qdrant-client's local persistence commits once per point (~8 ms each on laptop-a: 3,000 points
    24.1 s); with WAL it was 1.08 s and all points were there after reopening (MEASURED 2026-12-06).
    WAL survives an application crash; a power cut may lose the last writes, which a full Reindex
    repairs. Uses private qdrant-client attributes, so any mismatch just leaves the default."""
    try:
        con = client._client.collections[name].storage.storage  # type: ignore[attr-defined]
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        return True
    except Exception:  # noqa: BLE001 - server / memory mode or another qdrant-client version
        return False


class ProjectVectors:
    def __init__(self, client: QdrantClient):
        self.client = client
        self._lock = threading.RLock()  # qdrant local mode is not thread-safe
        try:  # collections that already exist in an embedded store
            for c in client.get_collections().collections:
                if c.name.startswith(PREFIX):
                    _tune_local(client, c.name)
        except Exception:  # noqa: BLE001
            pass

    def ensure(self, project_id: str, dim: int) -> str:
        name = collection_name(project_id)
        with self._lock:
            if not self.client.collection_exists(name):
                self.client.create_collection(name, vectors_config=qm.VectorParams(size=dim, distance=qm.Distance.COSINE))
                try:
                    with warnings.catch_warnings():  # local mode: "no effect" warning; filters still work
                        warnings.simplefilter("ignore")
                        self.client.create_payload_index(name, "path", qm.PayloadSchemaType.KEYWORD)
                except Exception:  # noqa: BLE001
                    pass
                _tune_local(self.client, name)
        return name

    def exists(self, project_id: str) -> bool:
        with self._lock:
            return self.client.collection_exists(collection_name(project_id))

    def drop(self, project_id: str) -> bool:
        """Delete this project's collection (only ever a ``eih_project_`` collection)."""
        name = collection_name(project_id)
        assert name.startswith(PREFIX)
        with self._lock:
            if self.client.collection_exists(name):
                self.client.delete_collection(name)
                return True
        return False

    def delete_paths(self, project_id: str, paths: Iterable[str]) -> None:
        paths = list(paths)
        if not paths:
            return
        name = collection_name(project_id)
        with self._lock:
            if not self.client.collection_exists(name):
                return
            for i in range(0, len(paths), 200):
                self.client.delete(name, points_selector=qm.FilterSelector(filter=qm.Filter(must=[
                    qm.FieldCondition(key="path", match=qm.MatchAny(any=paths[i:i + 200]))])))

    def upsert(self, project_id: str, points: List[qm.PointStruct]) -> None:
        if not points:
            return
        name = collection_name(project_id)
        with self._lock:
            for i in range(0, len(points), 256):
                self.client.upsert(name, points=points[i:i + 256], wait=True)

    def count(self, project_id: str) -> int:
        with self._lock:
            name = collection_name(project_id)
            if not self.client.collection_exists(name):
                return 0
            return int(self.client.count(name, exact=True).count)

    def search(self, project_id: str, vector: List[float], limit: int = 8,
               paths: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        name = collection_name(project_id)
        flt = qm.Filter(must=[qm.FieldCondition(key="path", match=qm.MatchAny(any=paths))]) if paths else None
        with self._lock:
            if not self.client.collection_exists(name):
                return []
            res = self.client.query_points(name, query=vector, limit=limit, query_filter=flt, with_payload=True)
        return [{"score": round(float(p.score), 4), **(p.payload or {})} for p in res.points]

    def chunks_at(self, project_id: str, path: str, line: Optional[int] = None, limit: int = 4) -> List[Dict[str, Any]]:
        """Chunks of one file (payloads, by start line); with ``line``: only the chunks that contain it."""
        name = collection_name(project_id)
        must = [qm.FieldCondition(key="path", match=qm.MatchValue(value=path))]
        if line is not None:
            must += [qm.FieldCondition(key="start_line", range=qm.Range(lte=line)),
                     qm.FieldCondition(key="end_line", range=qm.Range(gte=line))]
        with self._lock:
            if not self.client.collection_exists(name):
                return []
            pts, _ = self.client.scroll(name, scroll_filter=qm.Filter(must=must), limit=max(limit, 1) * 8,
                                        with_payload=True, with_vectors=False)
        rows = sorted((p.payload or {} for p in pts), key=lambda p: (p.get("start_line") or 0))
        if line is not None:  # the tightest chunk first (a symbol's own chunk before a class header)
            rows.sort(key=lambda p: (p.get("end_line") or 0) - (p.get("start_line") or 0))
        return rows[:limit]

    def paths(self, project_id: str) -> List[str]:
        """Distinct file paths that have points (for consistency checks and tests)."""
        name = collection_name(project_id)
        out, offset = set(), None
        with self._lock:
            if not self.client.collection_exists(name):
                return []
            while True:
                pts, offset = self.client.scroll(name, limit=512, offset=offset, with_payload=["path"], with_vectors=False)
                out.update((p.payload or {}).get("path") for p in pts)
                if offset is None:
                    break
        return sorted(p for p in out if p)

    def close(self) -> None:
        with self._lock:
            try:
                self.client.close()
            except Exception:  # noqa: BLE001
                pass
