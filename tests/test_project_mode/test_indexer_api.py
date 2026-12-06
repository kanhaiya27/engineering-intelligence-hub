"""Indexing, incremental updates, collection isolation, the module map, the watcher and the API.

In-memory Qdrant + a hashed stand-in embedder (tests/test_project_mode/conftest.py); the chunker is the
real research chunker with BGE's tokenizer."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from qdrant_client.http import models as qm

from apps.api import services
from project_mode.indexer import ProjectIndexer
from project_mode.store import ProjectIndexDB
from project_mode.vectors import ProjectVectors, collection_name, make_client
from tests.test_project_mode.conftest import snapshot

PID = "abc123def456"


def make_indexer(root, tmp_path, vectors, embedder, **kw):
    db = ProjectIndexDB(tmp_path / "idx" / "index.sqlite3")
    return ProjectIndexer(PID, root, db, vectors, embedder, syntax=None, **kw), db


def test_full_index_writes_chunks_symbols_and_never_touches_the_project(project_dir, tmp_path, vectors, embedder):
    before = snapshot(project_dir)
    idx, db = make_indexer(project_dir, tmp_path, vectors, embedder)
    rep = idx.run()
    assert snapshot(project_dir) == before  # read-only: same files, same bytes, same mtimes
    assert rep.files_indexed == 12 and rep.files_unchanged == 0 and not rep.errors
    assert vectors.paths(PID) == sorted({"README.md", "docs/architecture.md", "app/__init__.py", "app/auth.py",
                                         "app/config.py", "app/db.py", "app/routes.py", "tests/test_auth.py",
                                         "web/api.js", "web/util.js", ".gitignore", "web/.gitignore"})
    assert vectors.count(PID) == rep.chunks_written == db.counts()["chunks"]
    # payload: path, language, start/end line, symbol
    hits = vectors.search(PID, embedder.embed_text("def login username password get_user verify_password"), limit=3)
    top = hits[0]
    assert top["path"] == "app/auth.py" and top["language"] == "python" and top["kind"] == "code"
    assert top["symbol"] in ("login", "AuthService") and top["start_line"] >= 1 and top["end_line"] >= top["start_line"]
    src = (project_dir / top["path"]).read_text().splitlines()
    assert top["content"].splitlines()[0] == src[top["start_line"] - 1].strip()
    # symbol and reference index
    login = {(d["path"], d["qualname"]) for d in db.definitions("login")}
    assert login == {("app/auth.py", "login"), ("app/auth.py", "AuthService.login"), ("web/api.js", "ApiClient.login")}
    callers = {(r["path"], r["context"]) for r in db.references("get_user", kinds=("call",))}
    assert callers == {("app/auth.py", "login"), ("app/routes.py", "handle_register")}


def test_incremental_reindexes_only_changed_files(project_dir, tmp_path, vectors, embedder):
    idx, db = make_indexer(project_dir, tmp_path, vectors, embedder)
    idx.run()
    # 1) nothing changed
    rep = idx.run()
    assert rep.files_indexed == 0 and rep.files_unchanged == 12
    # 2) mtime changed, content identical: hash says unchanged, mtime is remembered
    p = project_dir / "app" / "db.py"
    os.utime(p, ns=(p.stat().st_atime_ns, p.stat().st_mtime_ns + 5_000_000_000))
    rep = idx.run()
    assert rep.files_indexed == 0 and rep.files_unchanged == 12
    assert db.file_state("app/db.py")["mtime_ns"] == p.stat().st_mtime_ns
    # 3) one file edited, one added, one removed
    embedder.texts = 0
    p.write_text(p.read_text() + "\n\ndef delete_user(username: str) -> None:\n    _USERS.pop(username, None)\n")
    (project_dir / "app" / "orders.py").write_text("from app.db import get_user\n\n\ndef place_order(u):\n    return get_user(u)\n")
    (project_dir / "web" / "util.js").unlink()
    rep = idx.run()
    assert (rep.files_indexed, rep.files_removed, rep.files_unchanged) == (2, 1, 10)
    assert embedder.texts == db.file_state("app/db.py")["chunks"] + db.file_state("app/orders.py")["chunks"]
    assert "web/util.js" not in vectors.paths(PID) and db.file_state("web/util.js") is None
    assert db.definitions("delete_user")[0]["path"] == "app/db.py"
    assert {r["path"] for r in db.references("get_user", kinds=("call",))} >= {"app/orders.py"}
    assert vectors.count(PID) == db.counts()["chunks"]


def test_paths_update_handles_files_folders_and_ignored_paths(project_dir, tmp_path, vectors, embedder):
    idx, db = make_indexer(project_dir, tmp_path, vectors, embedder)
    idx.run()
    (project_dir / "app" / "config.py").write_text("SECRET_SALT = 'x'\n\n\ndef session_minutes():\n    return 60\n")
    (project_dir / "secrets" / "more.py").write_text("TOKEN = 1\n")  # gitignored: never indexed
    rep = idx.run(paths=["app/config.py", "secrets/more.py", "node_modules/left-pad/index.js"])
    assert rep.files_indexed == 1 and "secrets/more.py" not in vectors.paths(PID)
    import shutil
    shutil.rmtree(project_dir / "web")
    rep = idx.run(paths=["web"])
    assert rep.files_removed == 3 and not any(p.startswith("web/") for p in vectors.paths(PID))


def test_full_rebuild_and_collection_isolation(project_dir, tmp_path, embedder):
    client = make_client("memory")
    client.create_collection("eih_knowledge_v2", vectors_config=qm.VectorParams(size=4, distance=qm.Distance.COSINE))
    client.upsert("eih_knowledge_v2", points=[qm.PointStruct(id=1, vector=[1, 0, 0, 0], payload={"path": "app/auth.py"})])
    vectors = ProjectVectors(client)
    idx, db = make_indexer(project_dir, tmp_path, vectors, embedder)
    idx.run()
    other = ProjectVectors(client)
    other.ensure("zzz999yyy888", 384)
    rep = idx.run(full=True)
    assert rep.files_indexed == 12 and vectors.count(PID) == db.counts()["chunks"]
    vectors.delete_paths(PID, ["app/auth.py"])  # only this project's collection
    assert client.count("eih_knowledge_v2").count == 1
    assert vectors.drop(PID) is True
    assert client.collection_exists("eih_knowledge_v2") and client.collection_exists("eih_project_zzz999yyy888")
    with pytest.raises(ValueError):
        collection_name("../eih_knowledge_v2")
    with pytest.raises(ValueError):
        vectors.drop("knowledge_v2")  # not a project id: refused before any Qdrant call


def test_module_map_has_modules_files_symbols_and_edges(manager, project_dir):
    rec = manager.open(str(project_dir), index=False)
    manager.reindex(rec["id"], wait=True)
    mm = manager.module_map(rec["id"])
    mods = {m["id"]: m for m in mm["modules"]}
    assert set(mods) == {".", "app", "docs", "tests", "web"}
    assert mods["app"]["kind"] == "package"
    assert {f["path"] for f in mods["app"]["files"]} == {"app/__init__.py", "app/auth.py", "app/config.py",
                                                          "app/db.py", "app/routes.py"}
    assert {"login", "AuthService", "get_user"} <= {s["name"] for s in mods["app"]["symbols"]}
    edges = {(e["from"], e["to"]) for e in mm["edges"]}
    assert ("tests", "app") in edges  # tests/test_auth.py imports app.auth
    assert mods["tests"]["imports"] == ["app"] and "tests" in mods["app"]["imported_by"]
    assert "hashlib" in mods["app"]["external"]
    ex = next(e for e in mm["edges"] if (e["from"], e["to"]) == ("tests", "app"))["examples"][0]
    assert ex == {"file": "tests/test_auth.py", "line": 1, "imports": "app/auth.py"}


def test_manager_open_validates_paths_and_dedupes(manager, project_dir, tmp_path):
    from project_mode.manager import ProjectError
    for bad in ("", "relative/path", str(tmp_path / "missing"), str(project_dir / "README.md"),
                Path(project_dir.anchor).as_posix(), str(manager.data_dir)):
        with pytest.raises(ProjectError):
            manager.open(bad, index=False)
    a = manager.open(str(project_dir), index=False)
    b = manager.open(str(project_dir) + os.sep, index=False)
    assert a["id"] == b["id"] and len(manager.list()) == 1


def test_delete_removes_only_its_own_collection_and_index(manager, project_dir, vectors, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "main.py").write_text("def main():\n    return 1\n")
    a = manager.open(str(project_dir), index=False)
    b = manager.open(str(other), index=False)
    manager.reindex(a["id"], wait=True)
    manager.reindex(b["id"], wait=True)
    (manager.data_dir / a["id"] / "backups").mkdir()
    before = snapshot(project_dir)
    out = manager.delete(a["id"])
    assert out["collection_dropped"] and out["collection"] == f"eih_project_{a['id']}"
    assert not vectors.exists(a["id"]) and vectors.count(b["id"]) > 0
    assert manager.get(b["id"])["status"] == "ready"
    assert not (manager.data_dir / a["id"] / "index.sqlite3").exists()
    assert (manager.data_dir / a["id"] / "backups").is_dir()  # undo data is kept
    assert snapshot(project_dir) == before  # the project folder itself is untouched


def test_watcher_reindexes_a_changed_file(manager, project_dir):
    manager.watch = True
    rec = manager.open(str(project_dir), index=False)
    manager.reindex(rec["id"], wait=True)
    assert manager.get(rec["id"])["watching"]
    db = manager.db(rec["id"])
    (project_dir / "app" / "payments.py").write_text("def charge(amount):\n    return amount\n")
    deadline = time.time() + 20
    while time.time() < deadline and not db.definitions("charge"):
        time.sleep(0.2)
    assert db.definitions("charge") and db.definitions("charge")[0]["path"] == "app/payments.py"
    last = manager.get(rec["id"])["progress"]["last_run"]
    assert last["mode"] == "paths" and last["files_indexed"] >= 1
    # an ignored file never gets indexed
    (project_dir / "secrets" / "late.py").write_text("def leaked():\n    pass\n")
    (project_dir / "app" / "payments.py").write_text("def charge(amount):\n    return amount * 2\n\n\ndef refund():\n    pass\n")
    deadline = time.time() + 20
    while time.time() < deadline and not db.definitions("refund"):
        time.sleep(0.2)
    assert db.definitions("refund") and not db.definitions("leaked")


def test_api_endpoints(manager, project_dir, monkeypatch):
    monkeypatch.setattr(services, "_project_manager", manager)
    c = TestClient(services_app())
    r = c.post("/projects", json={"path": str(project_dir), "name": "Shop"})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    manager.wait(pid)
    body = c.get(f"/projects/{pid}").json()
    assert body["status"] == "ready" and body["files"] == 12 and body["chunks"] > 0 and body["symbols"] > 0
    assert body["collection"] == f"eih_project_{pid}" and body["progress"]["phase"] == "ready"
    assert body["model"] == "qwen2.5-coder:7b" and body["last_report"]["files_indexed"] == 12
    assert c.post("/projects", json={"path": str(project_dir)}).status_code == 200  # same folder, same project
    assert [p["id"] for p in c.get("/projects").json()] == [pid]
    mm = c.get(f"/projects/{pid}/map").json()
    assert mm["stats"]["modules"] == 5 and any(e["from"] == "tests" for e in mm["edges"])
    sym = c.get(f"/projects/{pid}/symbols/get_user").json()
    assert {d["path"] for d in sym["definitions"]} == {"app/db.py"}
    assert {(x["path"], x["line"]) for x in sym["calls"]} == {("app/auth.py", 22), ("app/routes.py", 17)}
    assert {x["path"] for x in sym["imports"]} == {"app/auth.py"}
    r = c.post(f"/projects/{pid}/reindex", json={"full": True})
    assert r.status_code == 202
    manager.wait(pid)
    assert c.get(f"/projects/{pid}").json()["last_report"]["mode"] == "full"
    assert c.post("/projects", json={"path": "C:/definitely/not/here"}).status_code == 400
    assert c.get("/projects/doesnotexist1").status_code == 404
    assert c.get("/projects/..%2F..%2Fetc/map").status_code in (400, 404)
    d = c.delete(f"/projects/{pid}")
    assert d.status_code == 200 and d.json()["collection_dropped"]
    assert c.get("/projects").json() == []


def test_temperature_guard_pauses_above_the_limit():
    from project_mode.gpu import TempGuard
    temps = iter([90, 84, 70])
    slept = []
    g = TempGuard(max_c=85, min_interval_s=0, read=lambda: next(temps), sleep=slept.append)
    g.check()
    assert slept == [20.0, 20.0] and g.max_seen == 90  # waits until 10 C under the limit


def services_app():
    from apps.api.main import app
    return app


def test_tree_sitter_service_is_used_for_js_when_installed(project_dir, tmp_path, vectors, embedder):
    from project_mode.manager import ProjectManager
    m = ProjectManager(tmp_path / "ts_data", cfg={"tree_sitter": True}, vectors=vectors, embedder=embedder,
                       syntax="auto", watch=False, temp_guard=False)
    try:
        svc = m.syntax()
        if svc is None:
            pytest.skip("Node / tools/treesitter not installed: regex fallback is used (covered above)")
        idx = ProjectIndexer(PID, project_dir, ProjectIndexDB(tmp_path / "ts" / "i.sqlite3"), vectors, embedder, syntax=svc)
        idx.run()
        syms = {(s["qualname"], s["method"]) for s in idx.db.symbols_in("web/api.js")}
        assert ("ApiClient", "tree_sitter") in syms and ("ApiClient.login", "tree_sitter") in syms
        chunk_symbols = {h.get("symbol") for h in vectors.search(PID, embedder.embed_text("fetchUser formatUser"), limit=10,
                                                                   paths=["web/api.js"])}
        assert "fetchUser" in chunk_symbols  # chunk boundaries from tree-sitter too
    finally:
        m.close()


def test_project_model_is_one_app_setting():
    from core.inference import load_app_config
    from project_mode.config import project_model
    cfg = load_app_config()["projects"]
    assert project_model(cfg) == "qwen2.5-coder:7b"
    assert project_model({**cfg, "model": "qwen2.5-coder:14b"}) == "qwen2.5-coder:14b"
    assert cfg["qdrant_mode"] == "embedded" and cfg["max_file_bytes"] == 1_000_000


def test_embedded_store_persists_across_reopen(tmp_path, embedder):
    v = ProjectVectors(make_client("embedded", tmp_path))
    v.ensure(PID, 384)
    from project_mode.vectors import point_id
    v.upsert(PID, [qm.PointStruct(id=point_id(PID, "a.py", i), vector=embedder.embed_text(f"text {i}"),
                                  payload={"path": "a.py"}) for i in range(50)])
    con = v.client._client.collections[collection_name(PID)].storage.storage
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    v.close()
    v2 = ProjectVectors(make_client("embedded", tmp_path))
    assert v2.count(PID) == 50
    v2.close()
