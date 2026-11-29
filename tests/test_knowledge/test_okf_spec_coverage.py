"""OKF v0.2 spec gaps closed in C47 (docs/okf_spec_coverage.md).

Progressive disclosure (§8) at every level, log.md for every write path (§9), §10.3 (agents never
author or edit a computation), the static visualizer, the bundle snapshot and the staleness report.
Unit tests only: no model, no database.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

from knowledge.okf.bundle import OKFBundle
from knowledge.okf.collaboration import CollaborationError, KnowledgeWorkspace
from knowledge.okf.document import OKFDocument
from knowledge.okf.enrichment import _FALLBACK_DESC
from knowledge.okf.producer import ACTOR as PRODUCER_ACTOR, produce_eih_bundle
from knowledge.okf.snapshot import SnapshotExists, find_snapshot, write_snapshot
from knowledge.okf.staleness import REFRESH_ACTOR, refresh_proposal, repo_checkouts, stale_report
from knowledge.okf.visualize import graph_data, render_html

EXTERNAL = Path(__file__).parent / "fixtures" / "okf_external"
AGENT = "eih_agent/qwen2.5-coder-7b"


def _w(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


def _commit(root: Path, msg: str) -> str:
    _git(root, "add", "-A")
    _git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", msg)
    return _git(root, "rev-parse", "HEAD")


@pytest.fixture
def produced(tmp_path: Path):
    """A wave-1-like registry with one cloned repository, produced into a bundle."""
    repo = tmp_path / "cache" / "demo"
    _w(repo / "pkg" / "__init__.py", '"""The demo package."""\n')
    _w(repo / "pkg" / "core.py", '"""Core logic."""\nfrom pkg import helpers\n\nclass Engine:\n    pass\n')
    _w(repo / "pkg" / "helpers.py", "class A:\n    pass\n\n\nclass B:\n    pass\n\n\ndef f():\n    pass\n")
    _w(repo / "pkg" / "sub" / "deep.py", "def g():\n    pass\n")
    _git(repo, "init", "-q")
    sha = _commit(repo, "init")
    reg = tmp_path / "proj" / "datasets" / "registry.yaml"  # where the Repository concepts' source points
    _w(reg, yaml.safe_dump({"repositories": [{"repo_id": "demo", "owner": "acme", "name": "demo", "language": "Python",
                                              "selected_tag": "v1", "selected_commit": sha, "wave": 1}]}))
    _w(tmp_path / "proj" / "docs" / "guide.md", "# Guide\n\nHow to use the demo.\n")
    bundle, rep = produce_eih_bundle(tmp_path / "b", tmp_path / "proj", reg, tmp_path / "cache", 1,
                                     [tmp_path / "proj" / "docs" / "guide.md"])
    return {"bundle": bundle, "report": rep, "repo": repo, "sha": sha, "registry": reg, "tmp": tmp_path}


# ---------------------------------------------------------------------- §8 progressive disclosure


def test_every_directory_has_an_index_listing_all_its_children(produced):
    b: OKFBundle = produced["bundle"]
    assert b.conformance().conformant and b.index_gaps() == []
    dirs = {c.path.parent for c in b.concepts.values()}
    for d in list(dirs):
        while d != b.root:
            d = d.parent
            dirs.add(d)
    for d in dirs:
        text = (d / "index.md").read_text(encoding="utf-8")
        for c in (c for c in b.concepts.values() if c.path.parent == d):
            assert f"]({c.path.name})" in text, (d, c.id)
        for sub in (s for s in dirs if s.parent == d):
            assert f"]({sub.name}/)" in text, (d, sub)
    # Every index line has a one-line summary after the link.
    for idx in b.index_files:
        for line in (l for l in idx.read_text(encoding="utf-8").splitlines() if l.startswith("* [")):
            assert re.match(r"^\* \[[^\]]+\]\([^)]+\) - \S", line), (idx, line)


def test_index_summaries_by_type_with_ast_fallback_and_directory_breakdown(produced):
    b: OKFBundle = produced["bundle"]
    helpers = b.get("code/demo/pkg/helpers.py").doc.description
    assert helpers == "Python module pkg.helpers of acme/demo. Defines 2 classes (A, B) and 1 function (f)."
    assert _FALLBACK_DESC.match(helpers)  # enrichment still treats it as "no description"
    assert _FALLBACK_DESC.match("Python module pkg.x of acme/demo.")
    assert not _FALLBACK_DESC.match("Core logic.")
    pkg = (b.root / "code" / "demo" / "pkg" / "index.md").read_text(encoding="utf-8")
    assert "# Python Module\n" in pkg and "* [pkg.core](core.py.md) - Core logic." in pkg
    assert "* [sub](sub/) - 1 concept (1 Python Module); includes deep.py" not in pkg  # titles, not file names
    assert "* [sub](sub/) - 1 concept (1 Python Module); includes pkg.sub.deep" in pkg
    root = (b.root / "index.md").read_text(encoding="utf-8")
    assert root.startswith('---\nokf_version: "0.2"\n---\n')
    assert "* [code](code/) - 4 concepts (4 Python Module); includes demo/" in root


def test_description_less_concepts_get_their_first_body_sentence(tmp_path: Path):
    _w(tmp_path / "notes" / "a.md", "---\ntype: Note\n---\n\n# Heading\n\n| table |\n\n* First real sentence. Second one.\n")
    _w(tmp_path / "notes" / "b.md", "---\ntype: Note\ndescription: |\n  Two\n  lines.\n---\n\nbody\n")
    b = OKFBundle(tmp_path)
    b.regenerate_indexes()
    text = (tmp_path / "notes" / "index.md").read_text(encoding="utf-8")
    assert "* [a](a.md) - First real sentence." in text
    assert "* [b](b.md) - Two lines." in text  # one line, whatever the description holds


def test_index_gaps_are_reported_but_never_make_a_bundle_non_conformant(tmp_path: Path):
    _w(tmp_path / "t" / "x.md", "---\ntype: Table\n---\n")
    _w(tmp_path / "t" / "y.md", "---\ntype: Table\n---\n")
    _w(tmp_path / "t" / "index.md", "# Tables\n\n* [X](x.md) - x\n")
    rep = OKFBundle(tmp_path).conformance()
    assert rep.conformant  # §11: missing index.md / entries are soft guidance
    assert rep.to_dict()["index_gaps"] == [{"directory": "/", "index": False, "missing": ["t/"]},
                                           {"directory": "t/", "index": True, "missing": ["y.md"]}]


@pytest.mark.parametrize("name", ["acme_retail", "crypto_bitcoin"])
def test_google_samples_have_complete_indexes(name):
    """Google's own samples list every child in their indexes, so the check matches upstream practice."""
    b = OKFBundle(EXTERNAL / name)
    assert b.conformance().conformant
    assert b.index_gaps() == []


# ---------------------------------------------------------------------- §9 log.md


def test_every_producer_run_and_approval_appends_a_dated_log_entry(produced):
    b: OKFBundle = produced["bundle"]
    log = b.root / "log.md"
    today = datetime.now().date().isoformat()
    first = log.read_text(encoding="utf-8")
    assert f"## {today}" in first and f"**Update**: `{PRODUCER_ACTOR}` wrote 6 concepts (0 unchanged)" in first
    # A re-run that changes nothing is still logged.
    tmp = produced["tmp"]
    b2, rep = produce_eih_bundle(b.root, tmp / "proj", produced["registry"], tmp / "cache", 1,
                                 [tmp / "proj" / "docs" / "guide.md"])
    assert not rep.written
    second = (b2.root / "log.md").read_text(encoding="utf-8")
    assert f"**Check**: `{PRODUCER_ACTOR}` wrote 0 concepts (6 unchanged)" in second
    # An approval and a direct human edit are logged too.
    ws = KnowledgeWorkspace(b2, tmp / "state", "b")
    p = ws.propose(kind="create", concept_id="howto/run", frontmatter={"type": "How-To"}, body="Run it.\n",
                   rationale="missing", actor=AGENT)
    ws.approve(p.id, "human:ava")
    cur = b2.get("howto/run")
    ws.human_edit("howto/run", {"type": "How-To"}, "Run it twice.\n", "human:ava", cur.doc.content_hash())
    text = (b2.root / "log.md").read_text(encoding="utf-8")
    assert text.count(f"## {today}") == 1  # one heading per day, entries newest first
    assert "approved by `human:ava`" in text and "edited by `human:ava`" in text
    assert OKFBundle(b2.root).conformance().conformant


# ---------------------------------------------------------------------- §10.3 computations


COMPUTATION = """---
type: Attested Computation
title: Revenue
runtime: bigquery
parameters:
  - {name: year, type: integer, required: true}
attester: {resource: references/attesters/revenue.py}
---

# Computation

    SELECT SUM(amount) FROM t WHERE year = @year

# Notes

Old note.
"""


@pytest.fixture
def computation_ws(tmp_path: Path):
    _w(tmp_path / "b" / "computations" / "revenue.md", COMPUTATION)
    return KnowledgeWorkspace(OKFBundle(tmp_path / "b"), tmp_path / "state", "b")


def test_agents_cannot_author_or_edit_a_computation(computation_ws):
    ws = computation_ws
    cur = ws.bundle.get("computations/revenue")
    with pytest.raises(CollaborationError, match="§10.3"):
        ws.propose(kind="create", concept_id="computations/profit", frontmatter={"type": "Attested Computation",
                   "runtime": "dbt"}, body="# Computation\n\n    SELECT 1\n", rationale="r", actor=AGENT)
    with pytest.raises(CollaborationError, match=r"changed: \['# Computation'\]"):
        ws.propose(kind="update", concept_id=cur.id, frontmatter=dict(cur.doc.frontmatter),
                   body=cur.doc.body.replace("SUM(amount)", "SUM(amount) * 2"), rationale="r", actor=AGENT)
    with pytest.raises(CollaborationError, match=r"changed: \['runtime'\]"):
        ws.propose(kind="update", concept_id=cur.id, frontmatter={**cur.doc.frontmatter, "runtime": "postgres"},
                   body=cur.doc.body, rationale="r", actor=AGENT)
    with pytest.raises(CollaborationError, match="whether a concept is an Attested Computation"):
        ws.propose(kind="update", concept_id=cur.id, frontmatter={**cur.doc.frontmatter, "type": "Metric"},
                   body=cur.doc.body, rationale="r", actor=AGENT)
    assert ws.list_proposals() == []


def test_agents_may_still_describe_or_deprecate_a_computation(computation_ws):
    ws = computation_ws
    cur = ws.bundle.get("computations/revenue")
    p = ws.propose(kind="update", concept_id=cur.id, frontmatter={**cur.doc.frontmatter, "description": "Revenue."},
                   body=cur.doc.body.replace("Old note.", "New note."), rationale="clarify", actor=AGENT)
    assert p.status == "pending"
    assert ws.propose(kind="deprecate", concept_id=cur.id, frontmatter=None, body=None, rationale="replaced",
                      actor=AGENT).proposed_frontmatter["status"] == "deprecated"
    # People write computations directly (they are the authority §10.3 protects).
    ws.human_edit(cur.id, dict(cur.doc.frontmatter), cur.doc.body.replace("@year", "@fiscal_year"), "human:ava",
                  cur.doc.content_hash())
    assert "@fiscal_year" in ws.bundle.get(cur.id).doc.body


# ---------------------------------------------------------------------- visualizer


EVIL = "</script><script>alert(1)</script><img src=x onerror=alert(2)> & \u2028"


def _evil_bundle(tmp_path: Path) -> OKFBundle:
    _w(tmp_path / "a.md", f"---\ntype: Note\ntitle: \"{EVIL[:20]}\"\ndescription: d\n---\n\n{EVIL}\n\n[b](/b.md)\n")
    _w(tmp_path / "b.md", "---\ntype: Table\n---\n\nSee [a](a.md).\n")
    return OKFBundle(tmp_path)


def test_visualizer_is_self_contained_and_makes_no_network_calls(tmp_path: Path):
    html = render_html(_evil_bundle(tmp_path / "b"), "demo")
    assert html.count("<script") == 2 and html.count("</script>") == 2  # bundle text closed nothing
    assert "default-src 'none'" in html  # the browser itself refuses any request
    code = re.sub(r'<script type="application/json" id="okf-data">.*?</script>', "", html, flags=re.S)
    for banned in ("http://", "https://", "src=", "href=", "fetch(", "XMLHttpRequest", "WebSocket", "import(",
                   "@import", "url(", "innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert banned not in code, banned
    assert "textContent" in code


def test_visualizer_embeds_the_bundle_as_escaped_json(tmp_path: Path):
    b = _evil_bundle(tmp_path / "b")
    html = render_html(b, "<demo>")
    assert "<title>OKF bundle: &lt;demo&gt;</title>" in html
    raw = re.search(r'<script type="application/json" id="okf-data">(.*?)</script>', html, re.S).group(1)
    assert "<" not in raw and ">" not in raw and "\u2028" not in raw
    data = json.loads(raw)
    assert data == graph_data(b, "<demo>")
    a = next(n for n in data["nodes"] if n["id"] == "a")
    assert EVIL in a["body"]  # escaped in transport, unchanged in content
    ids = [n["id"] for n in data["nodes"]]
    assert sorted(map(tuple, data["edges"])) == [(ids.index("a"), ids.index("b")), (ids.index("b"), ids.index("a"))]
    assert data["content_hash"] == b.content_hash()


def test_visualizer_renders_google_samples(tmp_path: Path):
    for name in ("acme_retail", "crypto_bitcoin"):
        b = OKFBundle(EXTERNAL / name)
        data = graph_data(b, name)
        assert data["concepts"] == len(b.concepts) > 0 and data["links"] == len(b.concept_edges())


# ---------------------------------------------------------------------- snapshot (bundle as code)


def test_snapshot_records_hash_and_count_and_never_overwrites(produced, tmp_path: Path):
    b: OKFBundle = produced["bundle"]
    root = tmp_path / "snaps"
    day = datetime(2026, 11, 29).date()
    s = write_snapshot(b, "eih", root=root, day=day, machine_id="laptop-a")
    path = root / "2026-11-29" / "bundle_snapshot.json"
    assert s["written"] and Path(s["path"]) == path
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["content_hash"] == b.content_hash() and saved["concept_count"] == len(b.concepts) == 6
    assert saved["machine_id"] == "laptop-a" and saved["generated_by"] == {"eih_okf_producer": 6}
    assert write_snapshot(b, "eih", root=root, day=day)["written"] is False  # same hash: no-op
    assert find_snapshot(b.content_hash(), root) == path
    _w(b.root / "notes" / "new.md", "---\ntype: Note\n---\n")
    b.reload()
    with pytest.raises(SnapshotExists):
        write_snapshot(b, "eih", root=root, day=day)
    assert json.loads(path.read_text(encoding="utf-8"))["content_hash"] == saved["content_hash"]
    assert find_snapshot(b.content_hash(), root) is None
    assert write_snapshot(b, "other", root=root, day=day)["path"].endswith("bundle_snapshot_other.json")


# ---------------------------------------------------------------------- staleness


def test_stale_report_covers_stale_after_changed_sources_and_lineage(tmp_path: Path):
    proj = tmp_path / "proj"
    _w(proj / "docs" / "guide.md", "# Guide\n\nNew text.\n")
    b = tmp_path / "b"
    old = "2026-01-01T00:00:00Z"
    _w(b / "notes" / "expired.md", "---\ntype: Note\nstale_after: 2026-02-01T00:00:00Z\n---\n\nx\n")
    _w(b / "notes" / "fresh.md", "---\ntype: Note\nstale_after: 2999-01-01T00:00:00Z\n---\n\nx\n")
    _w(b / "eih" / "docs" / "guide.md", "---\ntype: Project Document\nresource: docs/guide.md\n"
       f"generated: {{by: 'human:ava', at: '{old}'}}\nverified: [{{by: 'human:ava', at: '{old}'}}]\n"
       "sources: [{id: file, resource: docs/guide.md}]\n---\n\n# Guide\n\nOld text.\n")
    _w(b / "eih" / "docs" / "gone.md", "---\ntype: Note\n"
       f"generated: {{by: 'human:ava', at: '{old}'}}\nsources: [{{id: f, resource: docs/missing.md}}]\n---\n\nx\n")
    _w(b / "eih" / "docs" / "outside.md", "---\ntype: Note\n"
       f"generated: {{by: 'human:ava', at: '{old}'}}\nsources: [{{id: f, resource: ../../etc/passwd}}, "
       "{id: w, resource: 'https://example.com/x'}]\n---\n\nx\n")
    _w(b / "derived.md", "---\ntype: Metric\n"
       f"generated: {{by: 'human:ava', at: '{old}'}}\nsources: [{{id: g, resource: /eih/docs/guide.md}}]\n---\n\nx\n")
    _w(b / "eih" / "docs" / "guide2.md", "---\ntype: Note\n"
       "generated: {by: 'human:ava', at: '2026-03-01T00:00:00Z'}\n---\n\nx\n")
    bundle = OKFBundle(b)
    # derived.md's source concept was rewritten after it
    g = bundle.get("eih/docs/guide")
    g.doc.frontmatter["generated"]["at"] = "2026-06-01T00:00:00Z"
    bundle.write_concept(g.id, g.doc)
    items = {i.concept_id: i for i in stale_report(bundle, proj, now=datetime(2026, 11, 29, tzinfo=timezone.utc))}
    assert set(items) == {"notes/expired", "eih/docs/guide", "eih/docs/gone", "derived"}
    assert items["notes/expired"].reasons[0]["kind"] == "stale_after" and items["notes/expired"].action == "review"
    assert items["eih/docs/guide"].reasons[0]["kind"] == "source_changed"
    assert items["eih/docs/guide"].action == "refresh_proposal"  # human-written mirror of one file
    assert items["eih/docs/gone"].reasons == [{"kind": "source_missing", "detail": "docs/missing.md no longer exists"}]
    assert "source concept eih/docs/guide was rewritten" in items["derived"].reasons[0]["detail"]


def test_stale_report_detects_changed_code_at_the_checkout(produced):
    b: OKFBundle = produced["bundle"]
    repo = produced["repo"]
    repos = repo_checkouts(produced["registry"], produced["tmp"] / "cache")
    assert repos == {"acme/demo": repo}
    assert stale_report(b, produced["tmp"] / "proj", repos) == []  # checkout == pinned commit
    _w(repo / "pkg" / "core.py", '"""Core logic, changed."""\n')
    head = _commit(repo, "change")
    items = stale_report(b, produced["tmp"] / "proj", repos)
    assert [i.concept_id for i in items] == ["code/demo/pkg/core.py"]
    assert head[:12] in items[0].reasons[0]["detail"] and items[0].action == "producer"


def test_refresh_proposal_is_a_proposal_only(tmp_path: Path):
    proj = tmp_path / "proj"
    _w(proj / "docs" / "guide.md", "# Guide\n\nNew text.\n")
    old = "2026-01-01T00:00:00Z"
    _w(tmp_path / "b" / "eih" / "docs" / "guide.md", "---\ntype: Project Document\nresource: docs/guide.md\n"
       f"generated: {{by: 'human:ava', at: '{old}'}}\nsources: [{{id: file, resource: docs/guide.md}}]\n---\n\nOld.\n")
    _w(tmp_path / "b" / "notes" / "n.md", "---\ntype: Note\nstale_after: 2026-02-01T00:00:00Z\n---\n\nx\n")
    ws = KnowledgeWorkspace(OKFBundle(tmp_path / "b"), tmp_path / "state", "b")
    before = (tmp_path / "b" / "eih" / "docs" / "guide.md").read_bytes()
    p = refresh_proposal(ws, "eih/docs/guide", proj, requested_by="human:ava")
    assert p.proposed_by == REFRESH_ACTOR and p.kind == "update" and p.status == "pending"
    assert p.proposed_body == "# Guide\n\nNew text.\n"
    assert {"kind": "requested_by", "actor": "human:ava"} in p.evidence
    assert (tmp_path / "b" / "eih" / "docs" / "guide.md").read_bytes() == before
    with pytest.raises(CollaborationError, match="Project Document"):
        refresh_proposal(ws, "notes/n", proj)


def test_unicode_line_separators_in_text_survive_a_round_trip():
    """Round-trip (4.1): U+2028/U+2029, NEL and form feed inside a body are text, not line ends."""
    text = "---\ntype: Note\n---\n\nPara\u2028same line\u2029\x85\x0c end\r\nCRLF line\n"
    doc = OKFDocument.parse(text)
    assert doc.body == "Para\u2028same line\u2029\x85\x0c end\nCRLF line\n"
    assert OKFDocument.parse(doc.serialize()).body == doc.body
