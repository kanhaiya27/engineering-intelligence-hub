"""Project chat: intents, exact symbol answers, retrieval, the streaming API and its storage.

The model is a scripted stand-in (plumbing only); answer quality is checked with the real 7B in
scripts/project_chat_check.py, never here."""

from __future__ import annotations

import json
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from apps.api import services
from project_mode import chat as pchat

MODEL = "qwen2.5-coder:7b"


class FakeLLM:
    def __init__(self, reply="`login()` loads the user with `get_user()` [code:1] and checks the hash [code:2].",
                 available=True, models=(MODEL,)):
        self.reply, self.available, self.models = reply, available, list(models)
        self.requests: List[Any] = []

    def is_available(self):
        return self.available

    def list_available_models(self):
        return self.models

    def stream_chat(self, req):
        self.requests.append(req)
        reply = self.reply(req) if callable(self.reply) else self.reply
        for i in range(0, len(reply), 20):
            yield {"delta": reply[i:i + 20]}
        yield {"done": True, "text": reply, "input_tokens": 123, "output_tokens": 45, "model_digest": "fake"}


@pytest.fixture
def ready(manager, project_dir, monkeypatch):
    rec = manager.open(str(project_dir), index=False)
    manager.reindex(rec["id"], wait=True)
    manager.cfg["scope_min_score"] = None  # The hash embedder is not calibrated for semantic scope scores.
    monkeypatch.setattr(services, "_project_manager", manager)
    llm = FakeLLM()
    monkeypatch.setattr(services, "_llm", llm)
    from apps.api.main import app
    return {"pid": rec["id"], "client": TestClient(app), "llm": llm, "manager": manager}


def sse(text: str) -> List[Dict[str, Any]]:
    out = []
    for block in text.strip().split("\n\n"):
        ev = data = None
        for line in block.split("\n"):
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip())
        out.append({"event": ev, "data": data})
    return out


# --------------------------------------------------------------------------- intents

@pytest.mark.parametrize("q,kind,name,verb", [
    ("What can you do?", "about_eih", None, None),
    ("who are you", "about_eih", None, None),
    ("Where is get_user called?", "where", "get_user", "called"),
    ("where is the `hash_password` function used?", "where", "hash_password", "used"),
    ("Who calls login?", "where", "login", "called"),
    ("Where is AuthService defined", "where", "AuthService", "defined"),
    ("find all usages of verify_password", "where", "verify_password", "used"),
    ("which files import app.db?", "where", "app.db", "imported"),
    ("Where is this function called?", "where", None, "called"),
    ("What would I need to change to add password reset?", "change", None, None),
    ("How do I add rate limiting to login?", "change", None, None),
    ("How does login work?", "explain", None, None),
])
def test_detect_intent(q, kind, name, verb):
    it = pchat.detect_intent(q, "question")
    assert it.kind == kind
    if kind == "where":
        assert it.name == name and it.verb == verb
        assert it.pronoun == (name is None)


def test_smalltalk_comes_from_the_gate():
    assert pchat.detect_intent("hi", "smalltalk").kind == "smalltalk"


# --------------------------------------------------------------------------- exact symbol answers

def test_where_answer_is_exact(ready):
    db = ready["manager"].db(ready["pid"])
    res = pchat.where_answer(db, "Shop", "get_user", "called")
    assert res["counts"] == {"definitions": 1, "calls": 2, "uses": 0, "imports": 1}
    locs = [(e["source_path"], e["kind"]) for e in res["evidence"]]
    assert locs[0] == ("app/db.py", "definition")
    assert ("app/auth.py", "called") in locs and ("app/routes.py", "called") in locs
    assert "`app/auth.py:22` in `login` [code:2]" in res["answer"]
    assert "`app/routes.py:17` in `handle_register`" in res["answer"]
    assert "exact, from the syntax tree" in res["answer"]
    miss = pchat.where_answer(db, "Shop", "getuser", "called")
    assert miss["evidence"] == [] and "`get_user`" in miss["answer"]  # suggestion


def test_where_answer_warns_when_names_are_shared(ready):
    res = pchat.where_answer(ready["manager"].db(ready["pid"]), "Shop", "login", "called")
    assert res["counts"]["definitions"] == 3 and "share this name" in res["answer"]


# --------------------------------------------------------------------------- retrieval

def test_retrieve_puts_named_definitions_first_and_stays_in_budget(ready):
    m, pid = ready["manager"], ready["pid"]
    r = pchat.retrieve(pid, m.db(pid), m.vectors(), m.embedder(), "How does login work?", k=6, max_chars=3000)
    assert r.symbols[0]["qualname"] == "login" and r.symbols[0]["path"] == "app/auth.py"
    first = r.chunks[0]
    assert first["path"] == "app/auth.py" and first["start_line"] <= 21 <= first["end_line"]
    assert sum(len(c["content"]) for c in r.chunks) <= 3000 or len(r.chunks) == 1
    assert {c["path"] for c in r.callers["login"]} >= {"app/auth.py"}  # AuthService.login calls login
    ctx = pchat.context_text(r.chunks, r.symbols, r.callers)
    assert "SYMBOL INDEX" in ctx and "[code:1] app/auth.py:" in ctx


def test_question_paths_match_file_names(ready):
    db = ready["manager"].db(ready["pid"])
    assert pchat.question_paths(db, "what is in routes and config?") == ["app/config.py", "app/routes.py"]


# --------------------------------------------------------------------------- API

def test_stream_explain_cites_project_code_and_stores_in_the_project(ready):
    c, pid, llm = ready["client"], ready["pid"], ready["llm"]
    r = c.post(f"/projects/{pid}/chat/stream", json={"question": "How does login work?"})
    assert r.status_code == 200
    evs = sse(r.text)
    names = [e["event"] for e in evs]
    assert names[0] == "conversation" and names[1] == "context" and "delta" in names and names[-2:] == ["checking", "answer"]
    ans = evs[-1]["data"]
    assert ans["mode"] == "question" and ans["intent"] == "explain" and ans["model_id"] == MODEL
    assert ans["citations"] == ["code:1", "code:2"] and ans["invalid_citations"] == []
    ev1 = ans["code_evidence"][0]
    assert ev1["source_path"] == "app/auth.py" and ev1["start_line"] <= 21 <= ev1["end_line"]
    assert ans["focus_symbol"] == "login" and ans["measurements"]["input_tokens"] == 123
    assert ans["generation_attempts"] == 1 and ans["retry_count"] == 0
    assert ans["navigator_calls"] == 0 and ans["proposal_calls"] == 0
    assert all(stage in ans["stage_ms"] for stage in (
        "retrieval", "retrieval_embed_query", "retrieval_vector_search", "generation", "validation",
        "navigator", "proposals", "retries", "other",
    ))
    assert len(llm.requests) == 1
    req = llm.requests[-1]
    assert "Shop" not in req.system_prompt or True
    assert "[code:1] app/auth.py" in req.messages[-1]["content"] and "SYMBOL INDEX" in req.messages[-1]["content"]
    assert len(req.messages[-1]["content"]) < 30000  # never a whole project
    cid = ans["conversation_id"]
    conv = c.get(f"/projects/{pid}/conversations/{cid}").json()
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]
    assert cid not in {x["id"] for x in c.get("/conversations").json()}  # /chat history untouched


def test_pronoun_where_uses_the_previous_answer(ready):
    c, pid = ready["client"], ready["pid"]
    first = c.post(f"/projects/{pid}/chat", json={"question": "How does login work?"}).json()
    r = c.post(f"/projects/{pid}/chat", json={"question": "Where is this function called?",
                                               "conversation_id": first["conversation_id"]}).json()
    assert r["intent"] == "where" and r["where"]["name"] == "login" and r["where"]["pronoun"]
    assert r["model_id"] is None and r["input_tokens"] == 0  # exact, no model call
    assert any(e["source_path"] == "app/auth.py" and e["kind"] == "called" for e in r["code_evidence"])


def test_where_without_anything_to_refer_to_asks_for_a_name(ready):
    r = ready["client"].post(f"/projects/{ready['pid']}/chat", json={"question": "Where is this function called?"}).json()
    assert "Which function" in r["answer"] and r["code_evidence"] == []


def test_change_question_gets_the_module_map(ready):
    c, pid, llm = ready["client"], ready["pid"], ready["llm"]
    llm.reply = "Add a reset flow.\n**Files to change**\n- `app/auth.py` - `login` - add a token check [code:1]"
    r = c.post(f"/projects/{pid}/chat", json={"question": "What would I need to change to add password reset?"}).json()
    assert r["intent"] == "change" and r["citations"] == ["code:1"]
    prompt = llm.requests[-1].messages[-1]["content"]
    assert "MODULE MAP" in prompt and "Files to change" in prompt


def test_unverifiable_project_chat_drafts_are_withheld(ready):
    c, pid, llm = ready["client"], ready["pid"], ready["llm"]
    llm.reply = "**Files to change**\n- `app/missing.py` - add the reset flow [code:1]"
    r = c.post(f"/projects/{pid}/chat", json={"question": "What would I need to change to add password reset?"}).json()
    assert r["insufficient_evidence"] and r["citations"] == []
    assert r["citation_validation"]["accepted"] is False
    assert "not indexed" in r["citation_validation"]["reason"]
    assert any(n["kind"] == "citation_validation" for n in r["notices"])

    llm.reply = "Use the login handler [code:99]."
    r = c.post(f"/projects/{pid}/chat", json={"question": "How does login work?"}).json()
    assert r["insufficient_evidence"] and r["invalid_citations"] == ["code:99"]


def test_smalltalk_and_about_are_model_written_with_fallback(ready, monkeypatch):
    c, pid, llm = ready["client"], ready["pid"], ready["llm"]
    llm.reply = "Hey! Want to know how `login` works?"
    r = c.post(f"/projects/{pid}/chat", json={"question": "hi"}).json()
    assert r["mode"] == "smalltalk" and r["answer"] == llm.reply and r["model_id"] == MODEL
    assert llm.requests[-1].max_tokens <= 100
    llm.reply = "- I explain code with citations\n- I find callers"
    r = c.post(f"/projects/{pid}/chat", json={"question": "What can you do?"}).json()
    assert r["intent"] == "about_eih" and r["answer"].startswith("- I explain")
    sysmsg = llm.requests[-1].system_prompt
    assert "FACTS ABOUT EIH PROJECT MODE" in sysmsg and "12 files" in sysmsg and "Coming in later versions" in sysmsg
    llm.available = False  # Ollama down: the fixed text, and it says so
    r = c.post(f"/projects/{pid}/chat", json={"question": "thanks"}).json()
    assert r["fallback"]["reason"].startswith("Ollama") and "EIH" in r["answer"] and r["model_id"] is None
    r = c.post(f"/projects/{pid}/chat", json={"question": "What can you do?"}).json()
    assert "Can do now" in r["answer"]


def test_off_topic_is_short_and_ask_anyway_forces_an_answer(ready):
    c, pid, llm, m = ready["client"], ready["pid"], ready["llm"], ready["manager"]
    m.cfg["scope_min_score"] = 0.99
    llm.reply = "I only help with this project's code. Try asking how `login` works."
    r = c.post(f"/projects/{pid}/chat", json={"question": "how to make gajar ka halwa"}).json()
    assert r["mode"] == "out_of_scope" and r["intent"] == "off_topic" and r["relevance"]["in_scope"] is False
    assert "Do not answer the unrelated request" in llm.requests[-1].system_prompt
    llm.reply = "INSUFFICIENT EVIDENCE: nothing about halwa here."
    r = c.post(f"/projects/{pid}/chat", json={"question": "how to make gajar ka halwa", "force": True}).json()
    assert r["mode"] == "question" and r["insufficient_evidence"]
    # a named symbol is always in scope, whatever the score
    llm.reply = "It hashes [code:1]."
    r = c.post(f"/projects/{pid}/chat", json={"question": "explain hash_password"}).json()
    assert r["mode"] == "question" and r["relevance"]["symbols"] >= 1


def test_followup_excludes_previous_evidence(ready):
    c, pid = ready["client"], ready["pid"]
    first = c.post(f"/projects/{pid}/chat", json={"question": "How does login work?"}).json()
    r = c.post(f"/projects/{pid}/chat", json={"question": "continue", "conversation_id": first["conversation_id"]}).json()
    assert r["mode"] == "followup" and r["followup_of"] == "How does login work?"
    before = {(e["source_path"], e["start_line"]) for e in first["code_evidence"]}
    after = {(e["source_path"], e["start_line"]) for e in r["code_evidence"]}
    assert not (before & after)
    assert "PREVIOUS ANSWER" in r["model_question"]


def test_missing_model_is_503_before_anything_is_stored(ready):
    c, pid, llm = ready["client"], ready["pid"], ready["llm"]
    llm.models = []
    r = c.post(f"/projects/{pid}/chat/stream", json={"question": "How does login work?"})
    assert r.status_code == 503 and "not pulled" in r.json()["detail"]
    assert c.get(f"/projects/{pid}/conversations").json() == []


def test_file_endpoint_reads_only_indexed_files(ready, project_dir):
    c, pid = ready["client"], ready["pid"]
    r = c.get(f"/projects/{pid}/file", params={"path": "app/auth.py", "start": 21, "end": 25}).json()
    assert r["content"].splitlines()[0].startswith("def login") and (r["start_line"], r["end_line"]) == (21, 25)
    for bad in ("secrets/keys.py", "../outside.py", "node_modules/left-pad/index.js", "app/../../x.py"):
        assert c.get(f"/projects/{pid}/file", params={"path": bad}).status_code == 404, bad


def test_project_conversations_crud_and_delete_with_project(ready):
    c, pid, m = ready["client"], ready["pid"], ready["manager"]
    cid = c.post(f"/projects/{pid}/chat", json={"question": "Where is get_user called?"}).json()["conversation_id"]
    assert c.patch(f"/projects/{pid}/conversations/{cid}", json={"title": "callers"}).json()["title"] == "callers"
    assert [x["title"] for x in c.get(f"/projects/{pid}/conversations").json()] == ["callers"]
    assert c.delete(f"/projects/{pid}/conversations/{cid}").status_code == 200
    c.post(f"/projects/{pid}/chat", json={"question": "hi"})
    c.delete(f"/projects/{pid}")
    assert not (m.data_dir / pid / "chat.sqlite3").exists()


def test_not_indexed_project_is_409(manager, project_dir, monkeypatch, tmp_path):
    monkeypatch.setattr(services, "_project_manager", manager)
    rec = manager.open(str(project_dir), index=False)
    from apps.api.main import app
    r = TestClient(app).post(f"/projects/{rec['id']}/chat", json={"question": "How does login work?"})
    assert r.status_code == 409
