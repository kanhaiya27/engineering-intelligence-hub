"""OKF enrichment agent (C46): draft -> cite -> deterministic check -> proposal -> human approval.

A scripted fake model stands in for the 7B. These are unit tests of the workflow and the
checker only; nothing here is evidence about enrichment quality.
"""

from __future__ import annotations

import ast
import builtins
import json
import pathlib
import subprocess
import sys
from pathlib import Path
from typing import List

import pytest

from core.config import PROJECT_ROOT
from generation.base import BaseLLMProvider, GenerationRequest, GenerationResponse
from knowledge.okf import enrichment as enr
from knowledge.okf.bundle import OKFBundle
from knowledge.okf.collaboration import KnowledgeWorkspace
from knowledge.okf.document import OKFDocument
from knowledge.okf.enrichment import (CitationChecker, ContaminationError, OKFEnricher, PinnedSource, SourceSpan,
                                      split_sections)
from knowledge.okf.producer import produce_repository, write_produced

UTIL = '''import os


def slugify(text):
    """Turn text into a URL slug."""
    return text.lower().replace(" ", "-")


def join_parts(a, b):
    return os.path.join(a, b)
'''

USAGE = "Usage\n=====\n\nUse ``slugify`` to build URL slugs from titles.\nIt lower-cases the text and replaces spaces.\n"
CHANGES = "Version 1.1\n-----------\n\n- ``join_parts`` now uses os.path.join.\n"

DRAFT = """# Purpose
Helpers for slugs and paths.
# Key behaviour
slugify lower-cases text.
# Inputs and outputs
join_parts joins two parts.
# Gotchas
None.
# Related concepts
* [demo](/repositories/demo.md) - its repository.
"""

CITED = """# Purpose
pkg.util provides helpers for URL slugs and file paths. [src:demo/pkg/util.py#L4-L10]

# Key behaviour
slugify lower-cases the text and replaces spaces [src:demo/docs/usage.rst#L4-L5].
It also cures every bug [src:demo/pkg/util.py#L900-L901].
This sentence has no citation.
It cites a missing file [src:demo/pkg/nope.py#L1-L2].
It cites a real file it was never shown [src:demo/pkg/core.py#L1-L2].

# Inputs and outputs
* join_parts takes two path parts and returns the joined path [src:demo/pkg/util.py#L9-L10].

# Gotchas
None.

# Related concepts
* [demo](/repositories/demo.md) - the repository this module belongs to.
* [core](/code/demo/pkg/core.py.md) - another module of the package [src:demo/pkg/util.py#L1-L1].
* [ghost](/code/demo/pkg/ghost.py.md) - does not exist [src:demo/pkg/util.py#L1-L1].
* [web](https://example.com/x) - an external page [src:demo/pkg/util.py#L1-L1].

# Sources
* made up by the model
"""

UTIL_ID = "code/demo/pkg/util.py"
ACTOR = "eih_enrichment/qwen2.5-coder-7b"


class FakeLLM(BaseLLMProvider):
    def __init__(self, draft: str = DRAFT, cited: str = CITED):
        self.draft, self.cited, self.requests = draft, cited, []

    @property
    def provider_name(self) -> str:
        return "fake"

    def is_available(self) -> bool:
        return True

    def generate(self, request: GenerationRequest) -> GenerationResponse:
        self.requests.append(request)
        text = self.cited if (request.system_prompt or "").startswith("You add citations") else self.draft
        return GenerationResponse(text=text, model_id=request.model_id, input_tokens=100, output_tokens=30,
                                  latency_ms=1.0, finish_reason="stop", extra={"model_digest": "fake-digest"})


class FakeMeter:
    """Stands in for NvmlEnergyMeter (no GPU in unit tests)."""

    entered = 0

    def __enter__(self):
        FakeMeter.entered += 1
        return self

    def __exit__(self, *exc):
        self.result = type("M", (), {"to_dict": lambda s: {"method": "fake", "energy_j": None}})()


def _git_repo(root: Path) -> str:
    (root / "pkg").mkdir(parents=True)
    (root / "docs").mkdir()
    (root / "pkg" / "__init__.py").write_text('"""The package."""\n', encoding="utf-8")
    (root / "pkg" / "util.py").write_text(UTIL, encoding="utf-8")
    (root / "pkg" / "core.py").write_text('"""Core logic of the demo package, which is long enough."""\n'
                                          "from pkg import util\n", encoding="utf-8")
    (root / "docs" / "usage.rst").write_text(USAGE, encoding="utf-8")
    (root / "CHANGES.rst").write_text(CHANGES, encoding="utf-8")
    run = lambda *a: subprocess.run(["git", "-C", str(root), *a], check=True, capture_output=True)  # noqa: E731
    run("init", "-q")
    run("add", "-A")
    run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
    return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


@pytest.fixture
def env(tmp_path: Path):
    sha = _git_repo(tmp_path / "repo")
    entry = {"repo_id": "demo", "owner": "acme", "name": "demo", "language": "Python", "selected_tag": "v1",
             "selected_commit": sha, "wave": 1}
    produced = produce_repository(entry, tmp_path / "repo", "2026-11-22T00:00:00Z")
    (tmp_path / "b").mkdir()
    bundle = OKFBundle(tmp_path / "b")
    write_produced(bundle, produced)
    bundle.regenerate_indexes()
    bundle.reload()
    ws = KnowledgeWorkspace(bundle, tmp_path / "state", "b")
    sources = {"demo": PinnedSource("demo", tmp_path / "repo", sha)}
    return {"ws": ws, "sources": sources, "sha": sha, "entry": entry, "repo": tmp_path / "repo", "bundle_dir": tmp_path / "b"}


def _files(root: Path):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _enricher(env, llm=None, **kw):
    return OKFEnricher(env["ws"], llm or FakeLLM(), env["sources"], meter_factory=FakeMeter, machine_id="laptop-a", **kw)


# ---------------------------------------------------------------------- the whole workflow


def test_draft_cite_check_propose_approve_and_producer_rerun(env):
    before = _files(env["bundle_dir"])
    llm = FakeLLM()
    FakeMeter.entered = 0
    run = _enricher(env, llm).run(limit=None)
    util = next(c for c in run.concepts if c.concept_id == UTIL_ID)
    assert util.status == "proposed" and util.reason == "no description"

    # Pass 1 saw numbered source lines and the AST facts; pass 2 saw the doc excerpts with headers.
    mine = [r for r in llm.requests if r.prompt.split(None, 2)[1] == UTIL_ID]
    draft_req = next(r for r in mine if r.system_prompt.startswith("You document"))
    assert "   4| def slugify(text):" in draft_req.prompt and "function join_parts(a, b) lines 9-10" in draft_req.prompt
    cite_req = next(r for r in mine if r.system_prompt.startswith("You add citations"))
    assert "[src:demo/docs/usage.rst#L1-L5] (doc)" in cite_req.prompt
    assert "[src:demo/CHANGES.rst#L1-L4] (changelog)" in cite_req.prompt
    assert util.draft_input_tokens == 100 and util.cite_output_tokens == 30 and util.model_digest == "fake-digest"

    # The checker dropped every failing sentence and kept the rest.
    dropped = {d["sentence"].split(" [")[0]: d["reason"] for d in util.check["dropped_sentences"]}
    assert dropped["It also cures every bug"].startswith("invalid citation: lines 900-901 outside")
    assert dropped["This sentence has no citation."] == "no citation"
    assert "does not exist at" in dropped["It cites a missing file"]
    assert "not inside any excerpt" in dropped["It cites a real file it was never shown"]
    assert "does not resolve" in dropped["[ghost](/code/demo/pkg/ghost.py.md) - does not exist"]
    assert dropped["[web](https://example.com/x) - an external page"].startswith("external link")
    assert util.check["kept_sentences"] == 5

    # Proposal only: the bundle is byte-for-byte unchanged.
    assert _files(env["bundle_dir"]) == before
    p = env["ws"].get_proposal(util.proposal_id)
    assert p.proposed_by == ACTOR and p.kind == "update" and p.status == "pending"
    assert {"src": "demo/docs/usage.rst#L4-L5",
            "resource": f"https://github.com/acme/demo/blob/{env['sha']}/docs/usage.rst#L4-L5"} in p.evidence
    body = p.proposed_body
    assert "cures" not in body and "no citation" not in body and "ghost" not in body and "example.com" not in body
    assert "made up by the model" not in body  # the model's own Sources section is discarded
    assert "# Sources\n\n* [src:demo/pkg/util.py#L4-L10](" in body
    assert body.startswith(env["ws"].bundle.get(UTIL_ID).doc.body.rstrip())  # producer text kept as-is
    assert p.proposed_frontmatter["description"] == "pkg.util provides helpers for URL slugs and file paths."
    assert [s["title"] for s in p.proposed_frontmatter["sources"][1:]] == [
        "demo/pkg/util.py#L4-L10", "demo/docs/usage.rst#L4-L5", "demo/pkg/util.py#L9-L10", "demo/pkg/util.py#L1-L1"]

    # Run report outside the bundle, one audit record, energy per batch.
    reports = list((env["ws"].state_dir / "enrichment_runs").glob("*.json"))
    assert len(reports) == 1 and json.loads(reports[0].read_text(encoding="utf-8"))["machine_id"] == "laptop-a"
    assert run.batches[0]["energy"] == {"method": "fake", "energy_j": None}
    picked = [c for c in run.concepts if c.status != "skipped"]
    assert FakeMeter.entered == len(run.batches) == len(picked)  # batch size 1: one counter window per concept
    assert any(a["action"] == "enrichment_run" for a in env["ws"].audit_trail())

    # A person approves; trust fields are set by the workflow.
    res = env["ws"].approve(p.id, "human:ava", "checked the citations")
    assert res["status"] == "approved"
    env["ws"].bundle.reload()
    doc = env["ws"].bundle.get(UTIL_ID).doc
    assert doc.generated_by == ACTOR and doc.frontmatter["verified"][0]["by"] == "human:ava"
    assert doc.trust_tier == "human-reviewed"
    approved = doc.serialize()

    # The producer runs again: the approved concept is left untouched.
    again = write_produced(env["ws"].bundle, produce_repository(env["entry"], env["repo"], "2026-12-01T00:00:00Z"))
    assert UTIL_ID in again.skipped_not_owned
    env["ws"].bundle.reload()
    assert env["ws"].bundle.get(UTIL_ID).doc.serialize() == approved

    # And enrichment does not pick it again (no longer the producer's text).
    picked, _ = _enricher(env).select()
    assert UTIL_ID not in [c for c, _ in picked]


def test_producer_never_rewrites_a_verified_concept_it_wrote(env):
    bundle = env["ws"].bundle
    cur = bundle.get(UTIL_ID).doc
    fm = dict(cur.frontmatter, verified=[{"by": "human:ava", "at": "2026-11-29T00:00:00Z"}])
    bundle.write_concept(UTIL_ID, OKFDocument(frontmatter=fm, body=cur.body + "\nReviewed.\n"))
    bundle.reload()
    rep = write_produced(bundle, produce_repository(env["entry"], env["repo"], "2026-12-01T00:00:00Z"))
    assert UTIL_ID in rep.skipped_not_owned


# ---------------------------------------------------------------------- selection, failures, dry run


def test_selection_skips_human_text_pending_and_unsupported_types(env):
    ws = env["ws"]
    e = _enricher(env)
    picked, _ = e.select()
    assert (UTIL_ID, "no description") in picked
    assert all(cid.startswith("code/") for cid, _ in picked)  # Repository concepts are not enriched
    with pytest.raises(ValueError):
        e.select(types=["Repository"])
    # A person's concept is never selected, however thin.
    ws.human_edit("code/demo/pkg/mine", {"type": "Python Module", "title": "mine"}, "x\n", "human:ava", None)
    ws.bundle.reload()
    assert "code/demo/pkg/mine" not in [c for c, _ in e.select()[0]]
    # One pending enrichment proposal per concept.
    e.run(concept_ids=[UTIL_ID])
    first = e.select()[1]
    assert any(r.reason == "an enrichment proposal is already pending" for r in first)


def test_limit_dry_run_and_nothing_kept(env):
    before = _files(env["bundle_dir"])
    run = _enricher(env).run(concept_ids=[UTIL_ID], dry_run=True)
    assert [c.status for c in run.concepts] == ["dry_run"] and not env["ws"].list_proposals()
    uncited = FakeLLM(cited="# Purpose\nIt does things.\n# Related concepts\n* [demo](/repositories/demo.md) - repo.\n")
    run = _enricher(env, uncited).run(concept_ids=[UTIL_ID])
    assert run.concepts[0].status == "nothing_kept" and not env["ws"].list_proposals()
    assert _files(env["bundle_dir"]) == before


def test_model_failure_is_recorded_and_the_run_continues(env):
    class Down(FakeLLM):
        def generate(self, request):
            raise ConnectionError("ollama down")

    run = _enricher(env, Down()).run(limit=2)
    assert [c.status for c in run.concepts] == ["failed", "failed"]
    assert "ollama down" in run.concepts[0].reason


# ---------------------------------------------------------------------- checker details


def test_checker_and_section_parser(env):
    src = env["sources"]["demo"]
    spans = [SourceSpan("demo", "pkg/util.py", 1, 10, "code")]
    chk = CitationChecker(env["sources"], env["ws"].bundle, spans)
    assert chk.citation_problem("demo", "pkg/util.py", 4, 6) is None
    assert "unknown repository" in chk.citation_problem("other", "pkg/util.py", 1, 1)
    assert "outside" in chk.citation_problem("demo", "pkg/util.py", 0, 1)
    assert "outside" in chk.citation_problem("demo", "pkg/util.py", 5, 4)
    assert src.lines("../etc/passwd") is None and src.lines("C:/x") is None
    why, _ = chk.check_sentence(UTIL_ID, "Bad tag [src:demo/pkg/util.py#L1].", related=False)
    assert why == "malformed citation tag"
    why, _ = chk.check_sentence(UTIL_ID, "Escapes [x](../../../../etc.md) [src:demo/pkg/util.py#L1-L1].", False)
    assert "does not resolve" in why
    s = split_sections("```markdown\n## Purpose:\nA.\n### Key behavior\nB.\n# Other\nC.\n```")
    assert s == {"Purpose": "A.", "Key behaviour": "B."}


# ---------------------------------------------------------------------- contamination guard


def test_enrichment_module_never_imports_or_names_benchmark_data():
    path = Path(enr.__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert not any(a.name.split(".")[0] == "benchmark" for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[0] != "benchmark"
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            low = node.value.lower().replace("\\", "/")
            assert "benchmark/" not in low and "splits_v" not in low and "retrieval_labels" not in low
    # Importing it (and everything it imports) loads no benchmark module.
    code = ("import sys, knowledge.okf.enrichment, scripts.okf_produce; "
            "print([m for m in sys.modules if m == 'benchmark' or m.startswith('benchmark.')])")
    out = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


def test_enrichment_run_reads_nothing_under_benchmark(env, monkeypatch):
    seen: List[str] = []
    real_open, real_run = builtins.open, subprocess.run
    real_read = pathlib.Path.read_text

    def rec_open(file, *a, **k):
        seen.append(str(file))
        return real_open(file, *a, **k)

    def rec_read(self, *a, **k):
        seen.append(str(self))
        return real_read(self, *a, **k)

    def rec_run(args, *a, **k):
        seen.extend(str(x) for x in args)
        return real_run(args, *a, **k)

    monkeypatch.setattr(builtins, "open", rec_open)
    monkeypatch.setattr(pathlib.Path, "read_text", rec_read)
    monkeypatch.setattr(enr.subprocess, "run", rec_run)
    run = _enricher(env).run()
    assert any(c.status == "proposed" for c in run.concepts)
    forbidden = (PROJECT_ROOT / "benchmark").resolve()
    for s in seen:
        assert "benchmark" not in s.replace("\\", "/").lower().split("/"), s
        try:
            assert forbidden not in Path(s).resolve().parents
        except (OSError, ValueError):
            pass


def test_pinned_source_refuses_the_benchmark_directory():
    with pytest.raises(ContaminationError):
        PinnedSource("x", PROJECT_ROOT / "benchmark" / "data", "0" * 40, project_root=PROJECT_ROOT)


def test_enrichment_run_never_writes_log_md(env):
    """Decision 2026-11-29 (docs/okf_spec_coverage.md §log.md): an enrichment run does not write log.md;
    an enriched concept reaches log.md only through the normal approval entry."""
    log = env["bundle_dir"] / "log.md"
    assert not log.exists()
    run = _enricher(env).run(limit=None)
    assert any(c.status == "proposed" for c in run.concepts) and not log.exists()
    pid = next(c.proposal_id for c in run.concepts if c.concept_id == UTIL_ID)
    env["ws"].approve(pid, "human:ava")
    text = log.read_text(encoding="utf-8")
    assert text.count("\n* ") == 1 and f"proposed by `{ACTOR}`, approved by `human:ava`" in text
