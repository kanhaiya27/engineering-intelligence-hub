"""GET /chat/evidence/code/{chunk_id}: read-only lookup of a cited code chunk ([code:N]).

Uses an in-memory Qdrant with the corpus payload shape, so the live collection is never touched.
"""

from __future__ import annotations

from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from qdrant_client import models as qm

from apps.api import services
from apps.api.main import app
from core.config import settings
from knowledge.vector.qdrant import QdrantVectorStore, _uuid_from_string

CHUNK = "pallets/flask:src/flask/app.py:abc123:chunk:7"


@pytest.fixture
def store(monkeypatch):
    s = QdrantVectorStore(in_memory=True)
    client = s._ensure_connected()
    monkeypatch.setattr(settings.vector_store, "collection_name", "test_code_chunks")
    client.create_collection("test_code_chunks", vectors_config=qm.VectorParams(size=4, distance=qm.Distance.COSINE))
    client.upsert("test_code_chunks", points=[qm.PointStruct(
        id=_uuid_from_string(CHUNK), vector=[0.1, 0.2, 0.3, 0.4],
        payload={"chunk_id": CHUNK, "repository": "pallets/flask", "artifact_type": "source_code",
                 "content": "def dispatch_request(self):\n    return self.view_functions[rule.endpoint](**req.view_args)",
                 "start_line": 880, "end_line": 881,
                 "metadata": {"file_path": "src/flask/app.py", "extension": ".py", "commit_sha": "deadbeef"}})])
    monkeypatch.setattr(services, "_qdrant_reader", lambda: s)
    return client


def test_returns_the_cited_chunk_with_lines_and_writes_nothing(store):
    c = TestClient(app)
    before = store.count("test_code_chunks").count
    r = c.get(f"/chat/evidence/code/{quote(CHUNK, safe='')}")
    assert r.status_code == 200
    body = r.json()
    assert body["chunk_id"] == CHUNK and body["repository"] == "pallets/flask"
    assert body["source_path"] == "src/flask/app.py" and (body["start_line"], body["end_line"]) == (880, 881)
    assert body["extension"] == ".py" and body["content"].startswith("def dispatch_request")
    assert store.count("test_code_chunks").count == before  # read-only


def test_unknown_chunk_is_404_and_only_get_is_allowed(store):
    c = TestClient(app)
    assert c.get("/chat/evidence/code/nope:chunk:1").status_code == 404
    assert c.post(f"/chat/evidence/code/{quote(CHUNK, safe='')}").status_code == 405
    assert c.delete(f"/chat/evidence/code/{quote(CHUNK, safe='')}").status_code == 405


def test_qdrant_down_is_503(monkeypatch):
    def down():
        raise ConnectionError("connection refused")
    monkeypatch.setattr(services, "_qdrant_reader", down)
    r = TestClient(app).get("/chat/evidence/code/x:chunk:1")
    assert r.status_code == 503 and "Qdrant unavailable" in r.json()["detail"]
