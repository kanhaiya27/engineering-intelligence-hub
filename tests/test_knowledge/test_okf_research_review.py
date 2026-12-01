"""Research enrichment review is approve/reject only (RQ9, ASK_ME Q5, WORK_PLAN C52).

Every edit path is blocked for the research bundle (`eih_research`) and bundles derived from it
(`eih_research_*`): approving with edited frontmatter, with an edited body, or both; a direct human
edit of an existing concept; a direct human creation. Plain approve and reject still work, and the app
bundle keeps its edit paths. The API refuses the same paths and tells the UI to hide them.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api import services
from apps.api.main import app
from apps.api.storage import ConversationStore
from core.config import settings
from knowledge.okf.bundle import OKFBundle
from knowledge.okf.collaboration import PENDING, CollaborationError, KnowledgeWorkspace, is_research_bundle

AGENT = "eih_enrichment/qwen2.5-coder-7b"
HUMAN = "human:ava"
MODULE = ("---\ntype: Python Module\ntitle: core\ndescription: Core module.\n"
          "generated:\n  by: eih_okf_producer/0.1\n  at: '2026-12-01T00:00:00Z'\n---\n\nProducer text.\n")


def _bundle(root: Path) -> OKFBundle:
    (root / "code" / "demo").mkdir(parents=True)
    (root / "code" / "demo" / "core.md").write_text(MODULE, encoding="utf-8")
    return OKFBundle(root)


def _proposal(ws: KnowledgeWorkspace):
    cur = ws.bundle.get("code/demo/core")
    fm = {k: v for k, v in cur.doc.frontmatter.items() if k not in ("generated", "verified")}
    return ws.propose(kind="update", concept_id=cur.id, frontmatter=fm, body="Producer text.\n\nEnriched [src:x#L1-L2].\n",
                      rationale="enrichment", actor=AGENT, base_hash=cur.doc.content_hash())


@pytest.mark.parametrize("name", ["eih_research", "eih_research_enriched"])
def test_research_bundle_workspace_is_approve_reject_only(tmp_path: Path, name: str):
    assert is_research_bundle(name, "eih_research")
    ws = KnowledgeWorkspace(_bundle(tmp_path / name), tmp_path / "state", name=name)
    assert ws.approve_reject_only is True


@pytest.mark.parametrize("name", ["eih", "b", "research", "eih_researchx"])
def test_other_bundles_keep_their_edit_paths(tmp_path: Path, name: str):
    assert not is_research_bundle(name, "eih_research")
    ws = KnowledgeWorkspace(_bundle(tmp_path / name), tmp_path / "state", name=name)
    assert ws.approve_reject_only is False
    p = _proposal(ws)
    assert ws.approve(p.id, HUMAN, edited_body="Edited by a person.\n")["status"] == "approved"


@pytest.mark.parametrize("edit", [
    {"edited_body": "Reviewer wording.\n"},
    {"edited_frontmatter": {"type": "Python Module", "title": "core (edited)"}},
    {"edited_frontmatter": {"type": "Python Module", "title": "core"}, "edited_body": "Both.\n"},
    {"edited_body": ""},   # an empty edit is still an edit
])
def test_every_edit_path_is_refused_and_writes_nothing(tmp_path: Path, edit):
    ws = KnowledgeWorkspace(_bundle(tmp_path / "eih_research"), tmp_path / "state", name="eih_research")
    before = ws.bundle.content_hash()
    p = _proposal(ws)
    with pytest.raises(CollaborationError, match="approve or reject only"):
        ws.approve(p.id, HUMAN, note="", **edit)
    cur = ws.bundle.get("code/demo/core")
    with pytest.raises(CollaborationError, match="approve or reject only"):
        ws.human_edit(cur.id, dict(cur.doc.frontmatter), "Hand-written.\n", HUMAN, cur.doc.content_hash())
    with pytest.raises(CollaborationError, match="approve or reject only"):
        ws.human_edit("code/demo/new", {"type": "Note", "title": "New"}, "x\n", HUMAN, None)
    ws.bundle.reload()
    assert ws.bundle.content_hash() == before                  # nothing written
    assert ws.get_proposal(p.id).status == PENDING             # still open for approve/reject
    refused = [r for r in ws.audit_trail() if r["action"] == "edit_refused"]
    assert {r["path"] for r in refused} == {"approve_with_edits", "human_edit"}


def test_plain_approve_and_reject_still_work_on_the_research_bundle(tmp_path: Path):
    ws = KnowledgeWorkspace(_bundle(tmp_path / "eih_research"), tmp_path / "state", name="eih_research")
    p1 = _proposal(ws)
    r = ws.approve(p1.id, HUMAN, note="ok")
    assert r["status"] == "approved"
    doc = ws.bundle.get("code/demo/core").doc
    assert doc.generated_by == AGENT and doc.frontmatter["verified"][0]["by"] == HUMAN   # unedited: agent-authored
    p2 = _proposal(ws)
    assert ws.reject(p2.id, HUMAN, "unsupported sentence").status == "rejected"


def test_explicit_override_wins_over_the_name(tmp_path: Path):
    ws = KnowledgeWorkspace(_bundle(tmp_path / "x"), tmp_path / "state", name="x", approve_reject_only=True)
    with pytest.raises(CollaborationError):
        ws.human_edit("code/demo/new", {"type": "Note", "title": "New"}, "x\n", HUMAN, None)


# ---------------------------------------------------------------------- API


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    root = tmp_path / "bundles"
    _bundle(root / "eih_research")
    _bundle(root / "kb")
    monkeypatch.setattr(settings.okf, "root", root)
    monkeypatch.setattr(settings.okf, "state_dir", tmp_path / "state")
    monkeypatch.setattr(settings.okf, "default_bundle", "kb")
    monkeypatch.setattr(settings.okf, "research_bundle", "eih_research")
    monkeypatch.setattr(services, "_workspaces", {})
    monkeypatch.setattr(services, "_sync_listener", lambda bundle: (lambda name, ids: None))
    monkeypatch.setattr(services, "_conversations", ConversationStore(tmp_path / "state" / "app.sqlite3"))
    return TestClient(app)


def test_api_blocks_every_edit_path_on_the_research_bundle(client):
    flags = {b["name"]: b["approve_reject_only"] for b in client.get("/okf/bundles").json()}
    assert flags == {"eih_research": True, "kb": False}
    ws = services.workspace("eih_research")
    before = ws.bundle.content_hash()
    pid = _proposal(ws).id
    cur = client.get("/okf/bundles/eih_research/concept/code/demo/core").json()

    r = client.put("/okf/bundles/eih_research/concept/code/demo/core",
                   json={"frontmatter": {"type": "Python Module", "title": "core"}, "body": "x", "actor": HUMAN,
                         "base_hash": cur["content_hash"]})
    assert r.status_code == 400 and "approve or reject only" in r.json()["detail"]
    r = client.put("/okf/bundles/eih_research/concept/code/demo/brand_new",
                   json={"frontmatter": {"type": "Note", "title": "n"}, "body": "x", "actor": HUMAN, "base_hash": None})
    assert r.status_code == 400
    for edit in ({"edited_body": "mine"}, {"edited_frontmatter": {"type": "Python Module", "title": "t"}}):
        r = client.post(f"/okf/bundles/eih_research/proposals/{pid}/approve", json={"reviewer": HUMAN, **edit})
        assert r.status_code == 400 and "approve or reject only" in r.json()["detail"]
    ws.bundle.reload()
    assert ws.bundle.content_hash() == before

    # as-is approval (single and batch) and rejection are the allowed paths
    assert client.post(f"/okf/bundles/eih_research/proposals/{pid}/approve",
                       json={"reviewer": HUMAN}).json()["status"] == "approved"
    pid2 = _proposal(ws).id
    batch = client.post("/okf/bundles/eih_research/proposals/batch",
                        json={"reviewer": HUMAN, "action": "reject", "ids": [pid2], "note": "no"}).json()
    assert batch["counts"] == {"rejected": 1}


def test_api_keeps_edits_on_the_app_bundle(client):
    cur = client.get("/okf/bundles/kb/concept/code/demo/core").json()
    r = client.put("/okf/bundles/kb/concept/code/demo/core",
                   json={"frontmatter": {"type": "Python Module", "title": "core"}, "body": "x", "actor": HUMAN,
                         "base_hash": cur["content_hash"]})
    assert r.status_code == 200
