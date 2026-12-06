"""OKF knowledge API + conversations: human-only writes, conflicts, review flow, import/export.

Bundles live in a temp dir and the Qdrant/Neo4j projections are replaced by recorders, so
these tests never write to the live databases.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api import services
from apps.api.main import app
from apps.api.storage import ConversationStore
from core.config import settings

AGENT = "eih_agent/qwen2.5-coder-7b"


class Recorder:
    def __init__(self):
        self.calls = []

    def sync_concepts(self, bundle, name, ids):
        self.calls.append((name, list(ids)))
        return {}

    def sync_bundle(self, bundle, name):
        self.calls.append((name, "all"))
        return {"concepts": len(bundle.concepts)}

    def search(self, q, bundle=None, limit=8):
        return []


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    root = tmp_path / "bundles"
    (root / "kb" / "apis").mkdir(parents=True)
    (root / "kb" / "apis" / "auth.md").write_text(
        "---\ntype: API Endpoint\ntitle: Auth\ndescription: Login.\n---\n\nSee [db](/infra/db.md).\n", encoding="utf-8")
    monkeypatch.setattr(settings.okf, "root", root)
    monkeypatch.setattr(settings.okf, "state_dir", tmp_path / "state")
    monkeypatch.setattr(settings.okf, "default_bundle", "kb")
    rec = Recorder()
    monkeypatch.setattr(services, "_workspaces", {})
    monkeypatch.setattr(services, "vector_index", lambda: rec)
    monkeypatch.setattr(services, "graph_projection", lambda: rec)
    monkeypatch.setattr(services, "_conversations", ConversationStore(tmp_path / "state" / "app.sqlite3"))
    # The app.chat defaults without any configs/inference.yaml values (= the behaviour before the
    # app section existed), so these tests do not depend on the live config. Tests change it via c.app_cfg.
    from core import inference
    app_cfg = {"chat": dict(inference._APP_DEFAULTS["chat"])}
    monkeypatch.setattr(inference, "app_config", lambda: app_cfg)
    c = TestClient(app)
    c.app_cfg = app_cfg["chat"]
    c.recorder = rec
    return c


def test_bundle_listing_tree_and_concept_detail(client):
    b = client.get("/okf/bundles").json()
    assert [(x["name"], x["concepts"], x["conformant"], x["broken_links"]) for x in b] == [("kb", 1, True, 1)]
    tree = client.get("/okf/bundles/kb/tree").json()
    assert tree["count"] == 1 and tree["dirs"][0]["name"] == "apis"
    d = client.get("/okf/bundles/kb/concept/apis/auth").json()
    assert d["type"] == "API Endpoint" and d["trust_tier"] == "unverified"
    assert d["links"][0]["broken"] is True
    assert client.get("/okf/bundles/kb/concept/nope").status_code == 404
    assert client.get("/okf/bundles/missing/tree").status_code == 404


def test_human_edit_create_conflict_and_actor_validation(client):
    body = {"frontmatter": {"type": "Component", "title": "DB"}, "body": "Postgres 16.\n", "actor": "human:ava"}
    r = client.put("/okf/bundles/kb/concept/infra/db", json=body)
    assert r.status_code == 200 and client.recorder.calls == [("kb", ["infra/db"]), ("kb", ["infra/db"])]
    detail = client.get("/okf/bundles/kb/concept/infra/db").json()
    assert detail["trust_tier"] == "human-reviewed" and detail["generated_by"] == "human:ava"
    assert client.get("/okf/bundles/kb/concept/apis/auth").json()["links"][0]["broken"] is False
    stale = dict(body, base_hash="0" * 64)
    assert client.put("/okf/bundles/kb/concept/infra/db", json=stale).status_code == 409
    assert client.put("/okf/bundles/kb/concept/infra/x", json=dict(body, actor=AGENT)).status_code == 422
    assert client.put("/okf/bundles/kb/concept/../escape", json=body).status_code in (400, 404)


def test_agent_proposal_review_flow(client):
    ws = services.workspace("kb")
    p = ws.propose(kind="create", concept_id="infra/cache", frontmatter={"type": "Component", "title": "Cache"},
                   body="Redis.\n", rationale="Asked about caching.", actor=AGENT)
    listed = client.get("/okf/bundles/kb/proposals", params={"status": "pending"}).json()
    assert [x["id"] for x in listed] == [p.id]
    assert client.get(f"/okf/bundles/kb/proposals/{p.id}").json()["current"] is None
    bad = client.post(f"/okf/bundles/kb/proposals/{p.id}/approve", json={"reviewer": AGENT})
    assert bad.status_code == 422
    ok = client.post(f"/okf/bundles/kb/proposals/{p.id}/approve", json={"reviewer": "human:ava", "note": "fine"})
    assert ok.json()["status"] == "approved"
    c = client.get("/okf/bundles/kb/concept/infra/cache").json()
    assert c["generated_by"] == AGENT and c["trust_tier"] == "human-reviewed"
    assert [h["action"] for h in c["history"]] == ["approve", "propose"]
    assert "approved by `human:ava`" in client.get("/okf/bundles/kb/log").json()["log"]


def test_export_is_plain_markdown_and_import_validates(client, tmp_path):
    z = client.get("/okf/bundles/kb/export")
    assert z.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert "kb/apis/auth.md" in names and not any(".eih_state" in n for n in names)
    r = client.post("/okf/import", params={"name": "copy", "sync": "true"},
                    files={"file": ("kb.zip", z.content, "application/zip")})
    assert r.status_code == 200 and r.json()["conformance"]["conformant"]
    assert ("copy", "all") in client.recorder.calls
    assert client.post("/okf/import", params={"name": "copy"},
                       files={"file": ("kb.zip", z.content, "application/zip")}).status_code == 409
    evil = io.BytesIO()
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("../../evil.md", "---\ntype: X\n---\n")
    assert client.post("/okf/import", params={"name": "evil"},
                       files={"file": ("e.zip", evil.getvalue(), "application/zip")}).status_code == 400


def test_conversations_crud(client):
    store = services.conversations()
    conv = store.create("First question", "kb")
    store.add_message(conv["id"], "user", "hello")
    store.add_message(conv["id"], "assistant", "hi", meta={"citations": ["okf:apis/auth"]})
    assert client.get("/conversations").json()[0]["message_count"] == 2
    got = client.get(f"/conversations/{conv['id']}").json()
    assert [m["role"] for m in got["messages"]] == ["user", "assistant"]
    assert got["messages"][1]["meta"]["citations"] == ["okf:apis/auth"]
    assert client.get("/conversations", params={"q": "hello"}).json()[0]["id"] == conv["id"]
    assert client.patch(f"/conversations/{conv['id']}", json={"title": "Renamed"}).status_code == 200
    assert client.delete(f"/conversations/{conv['id']}").status_code == 200
    assert client.get(f"/conversations/{conv['id']}").status_code == 404


def test_chat_refuses_without_llm(client, monkeypatch):
    class Down:
        def is_available(self):
            return False
    monkeypatch.setattr(services, "llm", lambda: Down())
    r = client.post("/chat", json={"question": "How does auth work?"})
    assert r.status_code == 503 and "Ollama" in r.json()["detail"]


class _NavLLM:
    """Scripted provider for the chat route (unit test only, not evidence)."""

    def __init__(self, nav_replies):
        self.nav = list(nav_replies)

    def is_available(self):
        return True

    def list_available_models(self):
        return [settings.model.default_model_id, settings.okf.navigator_model]

    def generate(self, request):
        from generation.base import GenerationResponse

        sp = request.system_prompt or ""
        if sp.startswith("You navigate"):
            text = self.nav.pop(0) if self.nav else '{"open": [], "enough": true}'
        elif "knowledge_gaps" in sp:
            text = '{"knowledge_gaps": []}'
        else:
            text = "Auth handles login [okf:apis/auth]."
        return GenerationResponse(text=text, model_id=request.model_id, input_tokens=11, output_tokens=3,
                                  latency_ms=1.0, finish_reason="stop", extra={})


def test_chat_returns_the_okf_navigation_path(client, monkeypatch):
    monkeypatch.setattr(services, "llm", lambda: _NavLLM(['{"open": ["apis/"], "enough": false}',
                                                         '{"open": ["apis/auth"], "enough": true}']))
    r = client.post("/chat", json={"question": "How does auth work?", "use_code": False, "propose_updates": False})
    assert r.status_code == 200, r.text
    body = r.json()
    nav = body["okf_navigation"]
    assert nav["mode"] == "navigated" and nav["model_id"] == settings.okf.navigator_model
    assert nav["concept_ids"] == ["apis/auth"]
    assert [(s["action"], s["target"]) for s in nav["steps"] if s["action"] != "search"] == [
        ("index", ""), ("index", "apis/"), ("open", "apis/auth")]
    assert nav["concepts"][0]["reasons"][0] == "index" and nav["concepts"][0]["trust_tier"] == "unverified"
    assert nav["tokens"] == {"input": 22, "output": 6} and nav["ms"] >= 0
    assert body["citations"] == ["okf:apis/auth"] and body["invalid_citations"] == []
    assert body["measurements"]["navigation"]["llm_calls"] == 2
    assert body["measurements"]["navigation"]["gpu_energy_joules"] is None  # not measured -> not invented

    off = client.post("/chat", json={"question": "How does auth work?", "use_code": False,
                                     "propose_updates": False, "navigate": False}).json()
    assert off["okf_navigation"] is None and off["retrieval_mode"] == "semantic"


def test_chat_stream_emits_navigation_before_generation(client, monkeypatch):
    monkeypatch.setattr(services, "llm", lambda: _NavLLM(["not json", "still not json"]))
    with client.stream("POST", "/chat/stream", json={"question": "How does auth work?", "use_code": False,
                                                     "propose_updates": False}) as r:
        text = "".join(r.iter_text())
    events = [ln[7:] for ln in text.splitlines() if ln.startswith("event: ")]
    assert events[:3] == ["conversation", "navigation", "context"] and events[-1] == "answer"
    nav_data = text.split("event: navigation\ndata: ", 1)[1].split("\n", 1)[0]
    import json as _json
    assert _json.loads(nav_data)["mode"] == "fallback"  # bad JSON twice -> visible fallback


def test_batch_review_records_each_proposal_separately(client):
    ws = services.workspace("kb")
    enr = "eih_enrichment/qwen2.5-coder-7b"
    ps = [ws.propose(kind="create", concept_id=f"infra/c{i}", frontmatter={"type": "Component", "title": f"C{i}"},
                     body="Text.\n", rationale="Batch.", actor=enr) for i in range(3)]
    ids = [p.id for p in ps]
    # Agents cannot review, rejection needs a reason.
    assert client.post("/okf/bundles/kb/proposals/batch",
                       json={"reviewer": AGENT, "action": "approve", "ids": ids}).status_code == 422
    assert client.post("/okf/bundles/kb/proposals/batch",
                       json={"reviewer": "human:ava", "action": "reject", "ids": ids}).status_code == 400
    r = client.post("/okf/bundles/kb/proposals/batch",
                    json={"reviewer": "human:ava", "action": "approve", "ids": ids[:2] + ["missing0"]}).json()
    assert r["counts"] == {"approved": 2, "error": 1}
    r = client.post("/okf/bundles/kb/proposals/batch",
                    json={"reviewer": "human:ava", "action": "reject", "ids": ids, "note": "not needed"}).json()
    assert [x["status"] for x in r["results"]] == ["error", "error", "rejected"]  # already approved: refused
    audit = ws.audit_trail()
    assert sorted(a["proposal_id"] for a in audit if a["action"] == "approve") == sorted(ids[:2])
    assert [a["proposal_id"] for a in audit if a["action"] == "reject"] == [ids[2]]
    c = client.get("/okf/bundles/kb/concept/infra/c0").json()
    assert c["generated_by"] == enr and c["trust_tier"] == "human-reviewed"


def test_stale_report_and_refresh_proposal(client, tmp_path: Path, monkeypatch):
    from apps.api.routers import okf as okf_router

    proj = tmp_path / "proj"
    (proj / "docs").mkdir(parents=True)
    (proj / "docs" / "guide.md").write_text("# Guide\n\nNew.\n", encoding="utf-8")
    monkeypatch.setattr(okf_router, "_project_root", lambda: proj)
    root = settings.okf.root / "kb"
    (root / "docs").mkdir()
    (root / "docs" / "guide.md").write_text(
        "---\ntype: Project Document\nresource: docs/guide.md\ngenerated: {by: 'human:ava', at: '2026-01-01T00:00:00Z'}\n"
        "sources: [{id: file, resource: docs/guide.md}]\n---\n\nOld.\n", encoding="utf-8")
    services._workspaces.clear()
    r = client.get("/okf/bundles/kb/stale").json()
    assert r["count"] == 1 and r["items"][0]["concept_id"] == "docs/guide"
    assert r["items"][0]["action"] == "refresh_proposal" and r["items"][0]["pending_proposal"] is False
    assert client.post("/okf/bundles/kb/stale/docs/guide/refresh", json={"requested_by": "eih_agent/x"}).status_code == 422
    p = client.post("/okf/bundles/kb/stale/docs/guide/refresh", json={"requested_by": "human:ava"}).json()
    assert p["proposed_by"] == "eih_okf_refresh/0.1" and p["status"] == "pending" and p["proposed_body"] == "# Guide\n\nNew.\n"
    assert (root / "docs" / "guide.md").read_text(encoding="utf-8").endswith("Old.\n")  # proposal only
    assert client.get("/okf/bundles/kb/stale").json()["items"][0]["pending_proposal"] is True
    assert client.post("/okf/bundles/kb/stale/apis/auth/refresh", json={"requested_by": "human:ava"}).status_code == 409


def _events(text):
    import json as _json
    out = []
    for block in text.strip().split("\n\n"):
        lines = block.split("\n")
        out.append((lines[0][7:], _json.loads(lines[1][6:])))
    return out


def test_smalltalk_is_instant_and_needs_no_model(client, monkeypatch):
    class Boom:
        def is_available(self):
            raise AssertionError("small talk must not touch the LLM")
    monkeypatch.setattr(services, "llm", lambda: Boom())
    with client.stream("POST", "/chat/stream", json={"question": "hi bro"}) as r:
        ev = _events("".join(r.iter_text()))
    assert [e for e, _ in ev] == ["conversation", "delta", "answer"]
    ans = ev[-1][1]
    assert ans["mode"] == "smalltalk" and ans["input_tokens"] == 0 and ans["output_tokens"] == 0
    assert ans["concepts"] == [] and ans["code_evidence"] == [] and "Flask" in ans["answer"]
    assert ans["measurements"]["gpu_energy_joules"] is None  # not measured -> not invented
    cid = ev[0][1]["conversation_id"]
    msgs = client.get(f"/conversations/{cid}").json()["messages"]
    assert [(m["role"], m["content"][:6]) for m in msgs] == [("user", "hi bro"), ("assistant", ans["answer"][:6])]
    assert client.post("/chat", json={"question": "hi"}).json()["mode"] == "smalltalk"  # 2 letters accepted


class _RecLLM(_NavLLM):
    def __init__(self):
        super().__init__([])
        self.requests = []

    def generate(self, request):
        self.requests.append(request)
        return super().generate(request)


def test_followup_uses_the_previous_question_and_the_conversation(client, monkeypatch):
    llm = _RecLLM()
    monkeypatch.setattr(services, "llm", lambda: llm)
    body = {"use_code": False, "propose_updates": False, "navigate": False}
    first = client.post("/chat", json={"question": "How does auth work?", **body}).json()
    assert first["mode"] == "question" and "followup_of" not in first
    cid = first["conversation_id"]
    seen = []
    monkeypatch.setattr(client.recorder, "search", lambda q, bundle=None, limit=8: seen.append(q) or [])
    nxt = client.post("/chat", json={"question": "continue", "conversation_id": cid, **body}).json()
    assert nxt["mode"] == "followup" and nxt["followup_of"] == "How does auth work?"
    assert nxt["question"] == "continue" and seen == ["How does auth work?\ncontinue"]
    msgs = llm.requests[-1].messages
    assert [m["role"] for m in msgs] == ["user"]  # previous answer quoted in the prompt, not sent as a turn
    assert "PREVIOUS ANSWER (already shown" in msgs[-1]["content"] and first["answer"] in msgs[-1]["content"]
    assert "NEW information only" in msgs[-1]["content"]


def test_answers_are_stored_after_their_question_even_when_requests_overlap(client):
    """2026-12-06: 'continue' and 'hi bro' overlapped on the server and were stored q, q, a, a."""
    store = services.conversations()
    cid = store.create("t", "kb")["id"]
    q1 = store.add_message(cid, "user", "continue")
    q2 = store.add_message(cid, "user", "hi bro")
    store.add_message(cid, "assistant", "answer to continue", reply_to=q1["id"])
    store.add_message(cid, "assistant", "answer to hi bro", reply_to=q2["id"])
    got = [m["content"] for m in client.get(f"/conversations/{cid}").json()["messages"]]
    assert got == ["continue", "answer to continue", "hi bro", "answer to hi bro"]
    assert [m["content"] for m in store.history(cid, limit=3)] == got[1:]


def test_old_database_without_reply_to_is_migrated(tmp_path):
    import sqlite3
    path = tmp_path / "old.sqlite3"
    with sqlite3.connect(path) as c:
        c.executescript("CREATE TABLE conversations (id TEXT PRIMARY KEY, title TEXT NOT NULL, bundle TEXT,"
                        " created_at TEXT NOT NULL, updated_at TEXT NOT NULL);"
                        "CREATE TABLE messages (id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, role TEXT NOT NULL,"
                        " content TEXT NOT NULL, meta TEXT, created_at TEXT NOT NULL);"
                        "INSERT INTO conversations VALUES ('c', 't', NULL, '2026', '2026');"
                        "INSERT INTO messages VALUES ('m1', 'c', 'user', 'old q', NULL, '2026-01-01');"
                        "INSERT INTO messages VALUES ('m2', 'c', 'assistant', 'old a', NULL, '2026-01-02');")
    store = ConversationStore(path)
    q = store.add_message("c", "user", "new q")
    store.add_message("c", "assistant", "new a", reply_to=q["id"])
    assert [m["content"] for m in store.get("c")["messages"]] == ["old q", "old a", "new q", "new a"]


# --- app chat speed (2026-12-06, feat/app-chat-speed) ---

GAP = ('{"knowledge_gaps": [{"kind": "create", "concept_id": "apis/refresh", "type": "Component", '
       '"title": "Refresh", "body": "x", "rationale": "No concept covers it."}]}')


class _GapLLM(_NavLLM):
    """Scripted (unit test only): lists an extra chat model, files one gap, records model ids."""

    def __init__(self, models=()):
        super().__init__([])
        self.models, self.calls = list(models), []

    def list_available_models(self):
        return super().list_available_models() + self.models

    def generate(self, request):
        self.calls.append(request.model_id)
        resp = super().generate(request)
        if "knowledge_gaps" in (request.system_prompt or ""):
            resp.text = GAP
        return resp


def _sse_events(text):
    import json as _json
    out = []
    for block in text.strip().split("\n\n"):
        lines = block.splitlines()
        out.append((lines[0][7:], _json.loads(lines[1][6:])))
    return out


def test_chat_fills_unset_fields_from_the_app_config_and_client_values_win(client, monkeypatch):
    llm = _GapLLM(models=["app-chat-model"])
    monkeypatch.setattr(services, "llm", lambda: llm)
    client.app_cfg.update(chat_model="app-chat-model", navigate=True, navigator_model="same",
                          propose_updates=False, k=3, code_k=0)
    body = client.post("/chat", json={"question": "How does auth work?", "use_code": False}).json()
    assert body["model_id"] == "app-chat-model"
    assert body["okf_navigation"]["model_id"] == "app-chat-model"  # "same": no second model
    assert set(llm.calls) == {"app-chat-model"} and body["proposals"] == []
    s = body["app_settings"]
    assert (s["navigate"], s["navigator_model"], s["propose_updates"], s["k"]) == (True, "app-chat-model", False, 3)
    assert s["source"] == {"model_id": "app_config", "navigate": "app_config", "propose_updates": "app_config",
                           "k": "app_config", "code_k": "app_config"}
    # explicit client values win
    llm.calls.clear()
    body = client.post("/chat", json={"question": "How does auth work?", "use_code": False, "navigate": False,
                                      "model_id": settings.model.default_model_id}).json()
    assert body["okf_navigation"] is None and body["model_id"] == settings.model.default_model_id
    assert body["app_settings"]["source"]["navigate"] == "client"
    assert body["app_settings"]["navigator_model"] is None


def test_missing_app_config_values_keep_the_old_defaults(client, monkeypatch):
    llm = _GapLLM()
    monkeypatch.setattr(services, "llm", lambda: llm)
    body = client.post("/chat", json={"question": "How does auth work?", "use_code": False}).json()
    s = body["app_settings"]
    assert (s["model_id"], s["navigate"], s["navigator_model"], s["propose_updates"], s["k"], s["code_k"]) == (
        settings.model.default_model_id, True, settings.okf.navigator_model, True, 5, 4)
    assert s["source"]["model_id"] == "default"  # chat_model unset -> settings.model.default_model_id
    assert [p["concept_id"] for p in body["proposals"]] == ["apis/refresh"]  # POST /chat: inside the answer
    assert "proposals_pending" not in body


def test_stream_sends_checking_then_answer_then_proposals(client, monkeypatch):
    monkeypatch.setattr(services, "llm", lambda: _GapLLM())
    with client.stream("POST", "/chat/stream", json={"question": "How does auth work?", "use_code": False,
                                                     "navigate": False, "propose_updates": True}) as r:
        events = _sse_events("".join(r.iter_text()))
    kinds = [k for k, _ in events]
    assert kinds == ["conversation", "context", "delta", "checking", "answer", "proposals"]
    ans, props = events[4][1], events[5][1]
    assert ans["proposals"] == [] and ans["proposals_pending"] is True and ans["answer"]
    assert [p["concept_id"] for p in props["proposals"]] == ["apis/refresh"]
    assert props["message_id"] == ans["message_id"]
    stored = client.get(f"/conversations/{ans['conversation_id']}").json()["messages"][-1]["meta"]
    assert stored["proposals_pending"] is False and [p["concept_id"] for p in stored["proposals"]] == ["apis/refresh"]
    assert stored["stage_ms"]["proposals"] == props["ms"]


def test_stream_without_proposals_ends_with_the_answer(client, monkeypatch):
    monkeypatch.setattr(services, "llm", lambda: _GapLLM())
    client.app_cfg.update(propose_updates=False)
    with client.stream("POST", "/chat/stream", json={"question": "How does auth work?", "use_code": False,
                                                     "navigate": False}) as r:
        events = _sse_events("".join(r.iter_text()))
    assert [k for k, _ in events][-2:] == ["checking", "answer"]
    assert events[-1][1]["proposals_pending"] is False


class _LoadLLM:
    num_ctx = 12288
    model_options = {"m7": {"num_gpu": 999}}

    def __init__(self):
        self.keep_alive, self.loads = "30m", []

    def is_available(self):
        return True

    def load(self, model_id, options=None):
        self.loads.append((model_id, options, self.keep_alive))
        return {"wall_ms": 1234.5, "ollama_load_ms": 1000.0, "residency": None}


def test_warm_chat_model_loads_the_app_model_with_the_chat_options(client, monkeypatch):
    fake = _LoadLLM()
    monkeypatch.setattr(services, "_llm", None)
    monkeypatch.setattr("generation.providers.factory.build_provider", lambda name=None: fake)
    client.app_cfg.update(chat_model="m7", keep_alive="60m", warm_model_on_start=True)
    monkeypatch.setattr(services, "warm_state", {"state": "not_started"})
    info = services.warm_chat_model()
    assert fake.loads == [("m7", {"num_ctx": 12288, "num_gpu": 999}, "60m")]  # same options as a chat call
    assert info["state"] == "done" and info["keep_alive"] == "60m" and info["wall_ms"] == 1234.5
    assert services.warm_state["chat_model"]["model_id"] == "m7"


def test_app_keep_alive_unset_keeps_the_provider_default(client, monkeypatch):
    fake = _LoadLLM()
    monkeypatch.setattr(services, "_llm", None)
    monkeypatch.setattr("generation.providers.factory.build_provider", lambda name=None: fake)
    assert services.llm().keep_alive == "30m"


def test_warm_up_skips_the_model_unless_configured(client, monkeypatch):
    called = []
    monkeypatch.setattr(services, "warm_chat_model", lambda: called.append(1))
    monkeypatch.setattr(services, "code_evidence", lambda q, k: [])
    monkeypatch.setattr(services, "warm_state", {"state": "not_started"})
    services.warm_up()
    assert called == []
    client.app_cfg.update(warm_model_on_start=True)
    services.warm_up()
    assert called == [1]


# --- repeated-answer bug + off-topic guard (2026-12-06, feat/app-offtopic-guard) ---

BUG_MSG = "what if  i want to understand the whole sdlc process give me a pdf"


def test_a_new_question_is_answered_without_the_previous_turns(client, monkeypatch):
    """The bug of 2026-12-06: the Flask answer was in the prompt of the SDLC question and was repeated."""
    llm = _RecLLM()
    monkeypatch.setattr(services, "llm", lambda: llm)
    body = {"use_code": False, "propose_updates": False, "navigate": False}
    first = client.post("/chat", json={"question": "How does auth work?", **body}).json()
    cid = first["conversation_id"]
    nxt = client.post("/chat", json={"question": BUG_MSG, "conversation_id": cid, **body}).json()
    assert nxt["mode"] == "question" and "retrieval_query" not in nxt
    msgs = llm.requests[-1].messages
    assert [m["role"] for m in msgs] == ["user"]  # no earlier question / answer in the prompt
    assert "How does auth work?" not in msgs[0]["content"]
    assert "cannot create files" in msgs[0]["content"]  # the file part is declined, the knowledge part answered
    assert "no_files" in [n["kind"] for n in nxt["notices"]]
    stored = client.get(f"/conversations/{cid}").json()["messages"]
    assert [m["meta"]["mode"] for m in stored if m["role"] == "assistant"] == ["question", "question"]


def _guard(client, monkeypatch, okf, code):
    """Scope guard on with the live thresholds; retrieval scores scripted (no Qdrant)."""
    client.app_cfg.update(scope_guard=True, scope_okf_min_score=0.64, scope_code_min_score=0.65)
    monkeypatch.setattr(client.recorder, "search",
                        lambda q, bundle=None, limit=8: [{"concept_id": "apis/auth", "score": okf}])
    calls = []

    def code_evidence(q, k):
        calls.append((q, k))
        return [{"chunk_id": "r:f.py:1", "repository": "r", "source_path": "f.py", "score": code, "content": "x"}]
    monkeypatch.setattr(services, "code_evidence", code_evidence)
    return calls


class _Boom:
    def is_available(self):
        raise AssertionError("out of scope must not touch the LLM")


def test_out_of_scope_question_gets_the_fixed_reply_without_a_model_call(client, monkeypatch):
    _guard(client, monkeypatch, okf=0.57, code=0.44)  # MEASURED for "how to make gajar ka halwa"
    monkeypatch.setattr(services, "llm", lambda: _Boom())
    with client.stream("POST", "/chat/stream", json={"question": "how to make gajar ka halwa"}) as r:
        ev = _events("".join(r.iter_text()))
    assert [e for e, _ in ev] == ["conversation", "delta", "answer"]
    assert ev[0][1]["mode"] == "out_of_scope"
    ans = ev[-1][1]
    assert ans["mode"] == "out_of_scope" and ans["answer"].startswith("I can only answer questions about the indexed code")
    assert ans["input_tokens"] == 0 and ans["output_tokens"] == 0 and ans["model_id"] is None
    rel = ans["relevance"]
    assert not rel["in_scope"] and rel["okf_top_score"] == 0.57 and rel["code_top_score"] == 0.44
    assert rel["forced"] is False and ans["notices"] == []
    assert client.post("/chat", json={"question": "how to make gajar ka halwa"}).json()["mode"] == "out_of_scope"


def test_ask_anyway_forces_the_model_and_records_the_scores(client, monkeypatch):
    _guard(client, monkeypatch, okf=0.57, code=0.44)
    monkeypatch.setattr(services, "llm", lambda: _NavLLM([]))
    r = client.post("/chat", json={"question": "how to make gajar ka halwa", "force": True, "navigate": False,
                                   "propose_updates": False}).json()
    assert r["mode"] == "question" and r["relevance"]["forced"] is True and not r["relevance"]["in_scope"]
    assert r["model_id"] is not None


def test_in_scope_question_reuses_the_code_search_of_the_check(client, monkeypatch):
    calls = _guard(client, monkeypatch, okf=0.79, code=0.87)
    monkeypatch.setattr(services, "llm", lambda: _NavLLM([]))
    r = client.post("/chat", json={"question": "How does auth work?", "navigate": False,
                                   "propose_updates": False}).json()
    assert r["mode"] == "question" and r["relevance"]["in_scope"]
    assert calls == [("How does auth work?", 4)]  # one code search, not two
    assert [c["source_path"] for c in r["code_evidence"]] == ["f.py"]
    assert r["citations"] == ["okf:apis/auth"] and r["notices"] == []


def test_continue_after_an_out_of_scope_question_follows_the_last_real_question(client, monkeypatch):
    llm = _RecLLM()
    monkeypatch.setattr(services, "llm", lambda: llm)
    body = {"use_code": False, "propose_updates": False, "navigate": False}
    cid = client.post("/chat", json={"question": "How does auth work?", **body}).json()["conversation_id"]
    _guard(client, monkeypatch, okf=0.57, code=0.44)
    oos = client.post("/chat", json={"question": "how to make gajar ka halwa", "conversation_id": cid, **body}).json()
    assert oos["mode"] == "out_of_scope"
    _guard(client, monkeypatch, okf=0.79, code=0.87)
    nxt = client.post("/chat", json={"question": "continue", "conversation_id": cid, **body}).json()
    assert nxt["mode"] == "followup" and nxt["followup_of"] == "How does auth work?"
    assert "halwa" not in " ".join(m["content"] for m in llm.requests[-1].messages)


def test_answer_without_valid_citations_carries_the_no_sources_notice(client, monkeypatch):
    class _NoCite(_NavLLM):
        def generate(self, request):
            resp = super().generate(request)
            resp.text = "Auth handles login."
            return resp
    monkeypatch.setattr(services, "llm", lambda: _NoCite([]))
    r = client.post("/chat", json={"question": "How does auth work?", "use_code": False, "navigate": False,
                                   "propose_updates": False}).json()
    assert r["citations"] == [] and [n["kind"] for n in r["notices"]] == ["no_sources"]
    assert "general knowledge" in r["notices"][0]["text"]


def test_continue_gets_code_evidence_the_previous_answer_did_not_have(client, monkeypatch):
    """2026-12-06 manual check: "continue" got the same 4 chunks and repeated the answer word for word."""
    llm = _RecLLM()
    monkeypatch.setattr(services, "llm", lambda: llm)
    chunks = [{"chunk_id": f"r:f{i}.py:{i}", "repository": "r", "source_path": f"f{i}.py", "score": 0.9 - i / 100,
               "content": f"c{i}"} for i in range(10)]
    asked = []
    monkeypatch.setattr(services, "code_evidence", lambda q, k: asked.append(k) or chunks[:k])
    body = {"propose_updates": False, "navigate": False, "code_k": 4}
    first = client.post("/chat", json={"question": "How does auth work?", **body}).json()
    assert [c["source_path"] for c in first["code_evidence"]] == ["f0.py", "f1.py", "f2.py", "f3.py"]
    nxt = client.post("/chat", json={"question": "continue", "conversation_id": first["conversation_id"], **body}).json()
    assert nxt["mode"] == "followup" and asked == [4, 8]
    assert [c["source_path"] for c in nxt["code_evidence"]] == ["f4.py", "f5.py", "f6.py", "f7.py"]
    assert nxt["excluded_code_evidence"] == [f"r:f{i}.py:{i}" for i in range(4)]
    assert "NEW information only" in llm.requests[-1].messages[-1]["content"]
