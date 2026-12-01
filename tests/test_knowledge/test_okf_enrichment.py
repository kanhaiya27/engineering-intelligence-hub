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


class FakeCounter:
    """Stands in for the real tokenizer in unit tests: one 'token' per 4 characters."""

    def __init__(self):
        self.calls = 0

    def count(self, model_id, messages):
        self.calls += 1
        return sum(len(m["content"]) for m in messages) // 4


def _enricher(env, llm=None, **kw):
    kw.setdefault("token_counter", FakeCounter())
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


# ---------------------------------------------------------------------- C50: width cap and token budget


def _audit(env):
    return [json.loads(l) for l in (env["ws"].state_dir / "audit.jsonl").read_text(encoding="utf-8").splitlines()]


def test_width_cap_rejects_wide_citations_and_records_them_in_the_run_report(env):
    """A tag wider than max_citation_lines is rejected (not split); every rejection is in the run log."""
    llm = FakeLLM()
    run = _enricher(env, llm, max_citation_lines=5).run(concept_ids=[UTIL_ID], dry_run=True)
    util = run.concepts[0]
    # The pass-2 prompt states the cap.
    cite_req = next(r for r in llm.requests if r.system_prompt.startswith("You add citations"))
    assert "at most 5 lines" in cite_req.system_prompt
    # "pkg.util provides ... [src:demo/pkg/util.py#L4-L10]" covers 7 lines > 5: dropped as too wide.
    dropped = {d["sentence"].split(" [")[0]: d["reason"] for d in util.check["dropped_sentences"]}
    assert dropped["pkg.util provides helpers for URL slugs and file paths."] == (
        "invalid citation: too wide: demo/pkg/util.py#L4-L10 covers 7 lines > max 5")
    assert "demo/pkg/util.py#L4-L10" not in util.check["citations"]
    assert util.check["kept_sentences"] == 4 and util.check["tags_too_wide"] == 1
    # Every evaluated tag is recorded with its width, also the valid ones.
    widths = {t["ref"]: t["lines"] for t in util.check["citation_tags"]}
    assert widths["demo/docs/usage.rst#L4-L5"] == 2 and widths["demo/pkg/util.py#L4-L10"] == 7
    # Run log: the run, the run report file and the audit entry all carry the rejection.
    d = run.to_dict()
    assert d["max_citation_lines"] == 5
    assert d["width_rejections"] == [{"concept_id": UTIL_ID, "ref": "demo/pkg/util.py#L4-L10", "lines": 7,
                                      "section": "Purpose",
                                      "problem": "too wide: demo/pkg/util.py#L4-L10 covers 7 lines > max 5",
                                      "whole_block": False, "sentence_kept": False}]
    report = next((env["ws"].state_dir / "enrichment_runs").glob(f"*_{run.run_id}.json"))
    assert json.loads(report.read_text(encoding="utf-8"))["width_rejections"] == d["width_rejections"]
    assert '"citation_width_rejections": 1' in json.dumps(_audit(env)[-1])


def test_each_citation_records_whether_it_is_one_whole_shown_block(env):
    """C51: a tag equal to one block as shown (a copied header) is flagged; parts and cross-block ranges are not."""
    blocks = [SourceSpan("demo", "pkg/util.py", 1, 5, "code"), SourceSpan("demo", "pkg/util.py", 6, 10, "code")]
    chk = CitationChecker(env["sources"], env["ws"].bundle, blocks, max_lines=5)
    kept, rep = chk.clean(UTIL_ID, {"Purpose": "Whole block one [src:demo/pkg/util.py#L1-L5]. "
                                               "Part of block two [src:demo/pkg/util.py#L7-L8]. "
                                               "Across both blocks [src:demo/pkg/util.py#L4-L7]. "
                                               "Too wide [src:demo/pkg/util.py#L1-L10]."})
    flags = {t["ref"]: (t["whole_block"], t["problem"] is None, t["sentence_kept"]) for t in rep.tags}
    assert flags == {"demo/pkg/util.py#L1-L5": (True, True, True), "demo/pkg/util.py#L7-L8": (False, True, True),
                     "demo/pkg/util.py#L4-L7": (False, True, True), "demo/pkg/util.py#L1-L10": (False, False, False)}
    d = rep.to_dict()
    assert d["tags_whole_block"] == 1
    m = enr.citation_width_metrics([{"check": d}])
    assert (m["accepted"], m["whole_block"], m["whole_block_share"], m["source"]) == (3, 1, round(1 / 3, 4), "tag records")
    assert (m["min"], m["median"], m["max"], m["width_counts"]) == (2, 4.0, 5, {"2": 1, "4": 1, "5": 1})


def test_whole_block_share_counts_distinct_kept_citations_and_reads_old_reports():
    """Unit = distinct valid ranges in kept sentences (check.citations), as in the C50a README (71 / 38).
    A pre-C51 report has no whole_block flag: it is recomputed from budget.cite.spans_shown."""
    old = {"check": {"citations": ["r/a.py#L1-L40", "r/a.py#L3-L4", "r/a.py#L41-L80"],
                     "citation_tags": [{"ref": "r/a.py#L1-L40", "lines": 40, "problem": None}]},
           "budget": {"cite": {"spans_shown": ["r/a.py#L1-L40", "r/a.py#L41-L80", "r/docs.md#L1-L60"]}}}
    m = enr.citation_width_metrics([old])
    assert (m["accepted"], m["whole_block"], m["source"]) == (3, 2, "recomputed from spans_shown (pre-C51 report)")
    assert (m["q1"], m["median"], m["q3"]) == (21.0, 40.0, 40.0)
    assert enr.citation_width_metrics([]) == {"accepted": 0, "whole_block": 0, "whole_block_share": None,
                                              "source": "tag records"}


def test_run_report_carries_the_citation_width_metrics(env):
    run = _enricher(env, FakeLLM(), max_citation_lines=5).run(concept_ids=[UTIL_ID], dry_run=True)
    d = run.to_dict()
    cw = d["citation_widths"]
    assert cw["accepted"] == len(run.concepts[0].check["citations"]) and cw["source"] == "tag records"
    assert cw["whole_block"] == len({t["ref"] for t in run.concepts[0].check["citation_tags"]
                                     if t["whole_block"] and t["problem"] is None and t["sentence_kept"]
                                     and t["ref"] in run.concepts[0].check["citations"]})
    assert cw["max"] <= 5


def test_width_cap_off_keeps_the_old_behaviour(env):
    run = _enricher(env, max_citation_lines=None).run(concept_ids=[UTIL_ID], dry_run=True)
    assert "demo/pkg/util.py#L4-L10" in run.concepts[0].check["citations"]
    assert run.to_dict()["width_rejections"] == []
    assert enr.cite_system(None) == enr.CITE_SYSTEM


def test_checker_width_cap_boundary(env):
    spans = [SourceSpan("demo", "pkg/util.py", 1, 10, "code")]
    chk = CitationChecker(env["sources"], env["ws"].bundle, spans, max_lines=3)
    assert chk.citation_problem("demo", "pkg/util.py", 4, 6) is None          # exactly 3 lines
    assert chk.citation_problem("demo", "pkg/util.py", 4, 7).startswith("too wide: ")
    tags = []
    why, refs = chk.check_sentence(UTIL_ID, "Two tags [src:demo/pkg/util.py#L1-L2] [src:demo/pkg/util.py#L1-L9].",
                                   False, tags=tags)
    # The sentence fails on the wide tag, and both tags are recorded (not only the first failure).
    assert why.startswith("invalid citation: too wide") and refs == []
    assert [(t["lines"], t["problem"] is None) for t in tags] == [(2, True), (9, False)]


def test_budget_trims_excerpts_and_only_shown_lines_are_citable(env):
    """Over budget: excerpts are cut until prompt <= num_ctx - max_output; citations must be in what was shown."""
    full = _enricher(env).run(concept_ids=[UTIL_ID], dry_run=True).concepts[0]
    assert full.budget["cite"]["trimmed"] is False
    need = full.budget["cite"]["tokens_full"]

    counter = FakeCounter()
    llm = FakeLLM()
    e = _enricher(env, llm, token_counter=counter)
    e.prompt_budget = need - 1   # the full cite prompt no longer fits; the draft prompt still does
    rec = e.run(concept_ids=[UTIL_ID], dry_run=True).concepts[0]
    cite = rec.budget["cite"]
    assert rec.budget["draft"]["trimmed"] is False
    assert cite["trimmed"] is True and cite["tokens_sent"] <= need - 1 < cite["tokens_full"]
    assert cite["line_cap"] >= 1 and cite["spans_shown"] != cite["spans_planned"]
    # The prompt that was sent is exactly the one that was counted, and it fits.
    cite_req = next(r for r in llm.requests if r.system_prompt.startswith("You add citations"))
    assert counter.count(e.model_id, [{"role": "system", "content": cite_req.system_prompt},
                                      {"role": "user", "content": cite_req.prompt}]) == cite["tokens_sent"]
    # A line cut from the shown code excerpt can no longer be cited, though it was in the planned one.
    shown_code = next(s for s in cite["spans_shown"] if s.startswith("demo/pkg/util.py#L1-"))
    assert int(shown_code.rsplit("-L", 1)[1]) < 10
    dropped = {d["sentence"].split(" [")[0]: d["reason"] for d in rec.check["dropped_sentences"]}
    assert "not inside any excerpt" in dropped["join_parts takes two path parts and returns the joined path"]


def test_budget_refuses_when_nothing_fits_or_the_prompt_cannot_be_counted(env):
    llm = FakeLLM()
    e = _enricher(env, llm)
    e.prompt_budget = 10
    rec = e.run(concept_ids=[UTIL_ID], dry_run=True).concepts[0]
    assert rec.status == "failed" and rec.reason.startswith("over token budget: prompt is ")
    assert llm.requests == []   # refused before any model call

    class NoTokenizer:
        def count(self, model_id, messages):
            return None

    llm = FakeLLM()
    rec = _enricher(env, llm, token_counter=NoTokenizer()).run(concept_ids=[UTIL_ID], dry_run=True).concepts[0]
    assert rec.status == "failed" and "cannot be counted" in rec.reason and llm.requests == []


def test_budget_comes_from_inference_config(env):
    from core.inference import inference_config

    cfg = inference_config()
    e = _enricher(env)
    assert e.prompt_budget == cfg.num_ctx - cfg.max_output_tokens == 12288 - 2048
    assert e.run(concept_ids=[UTIL_ID], dry_run=True).to_dict()["prompt_budget_tokens"] == 10240


@pytest.mark.integration
def test_real_tokenizer_budget_fits_fastapi_applications_py(tmp_path):
    """fastapi/applications.py overflowed on 2026-11-29 (12,087 + 2,048 > 12,288). With the budget, both
    prompts, counted with the real Qwen2.5-Coder tokenizer and chat template, leave room for the full
    2,048-token output, even with a worst-case 2,048-token draft. No model is called."""
    import yaml

    from generation.tokens import ChatTokenCounter
    from knowledge.okf.enrichment import pinned_sources

    reg_path = PROJECT_ROOT / "datasets" / "registry.yaml"
    cache = PROJECT_ROOT / ".corpus_cache"
    if not (cache / "fastapi" / ".git").exists():
        pytest.skip("no wave-1 fastapi checkout in .corpus_cache")
    entry = next(e for e in yaml.safe_load(reg_path.read_text(encoding="utf-8"))["repositories"]
                 if e["repo_id"] == "fastapi")
    head = subprocess.run(["git", "-C", str(cache / "fastapi"), "rev-parse", "HEAD"], capture_output=True,
                          text=True).stdout.strip()
    if head != entry["selected_commit"]:
        pytest.skip("fastapi checkout is not at the pinned commit")
    counter = ChatTokenCounter()
    model = "qwen2.5-coder:7b"
    if counter.count(model, [{"role": "user", "content": "x"}]) is None:
        pytest.skip("Qwen2.5-Coder tokenizer unavailable")
    sources = pinned_sources(reg_path, cache, 1, PROJECT_ROOT)

    produced = [p for p in produce_repository(entry, cache / "fastapi", "2026-12-01T00:00:00Z")
                if p.concept_id in ("code/fastapi/fastapi/applications.py", "repositories/fastapi")]
    (tmp_path / "b").mkdir()
    bundle = OKFBundle(tmp_path / "b")
    write_produced(bundle, produced)
    bundle.regenerate_indexes()
    bundle.reload()
    ws = KnowledgeWorkspace(bundle, tmp_path / "state", "b")

    # Worst-case draft: as long as the output limit allows (>= 2,048 tokens of plausible prose).
    sentence = "The FastAPI class configures routing, middleware, exception handlers and the OpenAPI schema. "
    draft = "# Purpose\n" + sentence * 120
    while counter.count(model, [{"role": "user", "content": draft}]) < 2048:
        draft += sentence * 10
    llm = FakeLLM(draft=draft, cited="# Purpose\nIt builds the app [src:fastapi/fastapi/applications.py#L1-L3].\n")
    e = OKFEnricher(ws, llm, sources, model_id=model, token_counter=counter)
    rec = e.run(concept_ids=["code/fastapi/fastapi/applications.py"], dry_run=True).concepts[0]

    assert rec.status in ("dry_run", "nothing_kept"), rec.reason
    assert rec.budget["cite"]["tokens_full"] > e.prompt_budget        # it would overflow without the budget
    assert rec.budget["cite"]["trimmed"] is True
    assert len(llm.requests) == 2
    for req in llm.requests:   # exactly what the Ollama provider counts in check_context
        n = counter.count(model, [{"role": "system", "content": req.system_prompt},
                                  {"role": "user", "content": req.prompt}])
        assert n + 2048 <= 12288
    # C50a: the cite prompt that fits is the one with the 40-line block headers rendered.
    cite_req = next(r for r in llm.requests if r.system_prompt.startswith("You add citations"))
    code = [(a, b) for p, a, b, kind in _headers(cite_req.prompt)
            if p == "fastapi/fastapi/applications.py" and kind == "code"]
    assert len(code) >= 2 and code[0][0] == 1 and all(b - a + 1 <= 40 for a, b in code)
    assert all(n2[0] == n1[1] + 1 for n1, n2 in zip(code, code[1:]))
    assert all(b - a + 1 <= 40 for p, a, b, kind in _headers(cite_req.prompt) if kind in ("code", "docstring"))


# ---------------------------------------------------------------------- C50a: module source in cap-sized blocks

_HDR = __import__("re").compile(r"^\[src:([^\]#]+)#L(\d+)-L(\d+)\] \((\w+)\)$", __import__("re").M)


def _headers(prompt: str):
    return [(m.group(1), int(m.group(2)), int(m.group(3)), m.group(4)) for m in _HDR.finditer(prompt)]


def test_code_blocks_headers_are_correct_last_block_shorter_none_wider_than_cap():
    from knowledge.okf.enrichment import code_blocks

    blocks = code_blocks(SourceSpan("r", "p.py", 1, 95, "code"), 40)
    assert [b.ref for b in blocks] == ["r/p.py#L1-L40", "r/p.py#L41-L80", "r/p.py#L81-L95"]
    assert [b.end - b.start + 1 for b in blocks] == [40, 40, 15]          # only the last is shorter
    assert all(b.kind == "code" for b in blocks)
    # Contiguous and exact cover, also from a start other than 1 and after a budget cut (1-254).
    for start, end in ((1, 95), (5, 50), (1, 254), (1, 80), (7, 7)):
        bl = code_blocks(SourceSpan("r", "p.py", start, end, "code"), 40)
        assert bl[0].start == start and bl[-1].end == end
        assert all(b.end - b.start + 1 <= 40 for b in bl)
        assert all(nxt.start == cur.end + 1 for cur, nxt in zip(bl, bl[1:]))
        assert all(b.end - b.start + 1 == 40 for b in bl[:-1])
    assert [b.ref for b in code_blocks(SourceSpan("r", "p.py", 1, 254, "code"), 40)][-1] == "r/p.py#L241-L254"
    assert [b.ref for b in code_blocks(SourceSpan("r", "p.py", 1, 80, "code"), 40)] == ["r/p.py#L1-L40", "r/p.py#L41-L80"]
    assert code_blocks(SourceSpan("r", "p.py", 1, 400, "code"), None) == [SourceSpan("r", "p.py", 1, 400, "code")]


def test_cite_prompt_shows_the_module_source_in_blocks_with_their_own_headers(env):
    llm = FakeLLM()
    rec = _enricher(env, llm, max_citation_lines=4).run(concept_ids=[UTIL_ID], dry_run=True).concepts[0]
    cite_req = next(r for r in llm.requests if r.system_prompt.startswith("You add citations"))
    code = [(a, b) for p, a, b, kind in _headers(cite_req.prompt) if p == "demo/pkg/util.py" and kind == "code"]
    assert code == [(1, 4), (5, 8), (9, 10)]                               # util.py has 10 lines
    assert "[src:demo/pkg/util.py#L1-L10] (code)" not in cite_req.prompt
    # Every module-source header (code and docstring) is within the cap; the numbered lines follow each header.
    assert all(b - a + 1 <= 4 for p, a, b, kind in _headers(cite_req.prompt) if kind in ("code", "docstring"))
    assert "[src:demo/pkg/util.py#L5-L8] (code)\n   5|" in cite_req.prompt
    # The draft pass is unchanged: the code as one numbered listing, no headers.
    draft_req = next(r for r in llm.requests if r.system_prompt.startswith("You document"))
    assert "[src:" not in draft_req.prompt
    # The budget record lists the blocks as shown, and the checker accepted citations inside them.
    assert {"demo/pkg/util.py#L1-L4", "demo/pkg/util.py#L5-L8", "demo/pkg/util.py#L9-L10"} <= set(rec.budget["cite"]["spans_shown"])
    assert "demo/pkg/util.py#L9-L10" in rec.check["citations"]


def test_citation_across_adjacent_blocks_is_accepted_and_the_cap_still_rejects(env):
    from knowledge.okf.enrichment import code_blocks

    shown = code_blocks(SourceSpan("demo", "pkg/util.py", 1, 10, "code"), 4)
    chk = CitationChecker(env["sources"], env["ws"].bundle, shown, max_lines=4)
    assert chk.citation_problem("demo", "pkg/util.py", 3, 6) is None        # 4 lines, crosses L4/L5, all shown
    assert chk.citation_problem("demo", "pkg/util.py", 3, 7).startswith("too wide: ")   # 5 > 4: still rejected
    assert chk.citation_problem("demo", "pkg/util.py", 1, 10).startswith("too wide: ")
    gap = [SourceSpan("demo", "pkg/util.py", 1, 4, "code"), SourceSpan("demo", "pkg/util.py", 9, 10, "code")]
    chk = CitationChecker(env["sources"], env["ws"].bundle, gap, max_lines=4)
    assert "not inside any excerpt" in chk.citation_problem("demo", "pkg/util.py", 4, 5)   # line 5 never shown


def test_token_budget_holds_with_the_block_headers_included(env):
    """The headers cost tokens: the counted prompt is the rendered one (with every header) and fits."""
    full = _enricher(env, max_citation_lines=3).run(concept_ids=[UTIL_ID], dry_run=True).concepts[0]
    plain = _enricher(env, max_citation_lines=None).run(concept_ids=[UTIL_ID], dry_run=True).concepts[0]
    assert full.budget["cite"]["tokens_full"] > plain.budget["cite"]["tokens_full"]   # headers are counted

    counter, llm = FakeCounter(), FakeLLM()
    e = _enricher(env, llm, token_counter=counter, max_citation_lines=3)
    e.prompt_budget = full.budget["cite"]["tokens_full"] - 1
    rec = e.run(concept_ids=[UTIL_ID], dry_run=True).concepts[0]
    cite = rec.budget["cite"]
    assert cite["trimmed"] is True and cite["tokens_sent"] <= e.prompt_budget
    cite_req = next(r for r in llm.requests if r.system_prompt.startswith("You add citations"))
    sent = counter.count(e.model_id, [{"role": "system", "content": cite_req.system_prompt},
                                      {"role": "user", "content": cite_req.prompt}])
    assert sent == cite["tokens_sent"] <= e.prompt_budget
    # The shown code is a prefix of the module, in blocks of at most 3 lines, exactly as rendered.
    code = [(a, b) for p, a, b, kind in _headers(cite_req.prompt) if p == "demo/pkg/util.py" and kind == "code"]
    assert code[0][0] == 1 and all(b - a + 1 <= 3 for a, b in code) and code[-1][1] < 10
    assert [f"demo/pkg/util.py#L{a}-L{b}" for a, b in code] == [
        s for s in cite["spans_shown"] if s.startswith("demo/pkg/util.py#") and s not in
        {f"demo/pkg/util.py#L{x}-L{y}" for _, x, y, k in _headers(cite_req.prompt) if k == "docstring"}]


def test_empty_module_is_skipped_without_a_model_call(env, tmp_path):
    """An empty module (0 lines, e.g. fastapi/openapi/__init__.py) crashed prompt building before C50a."""
    repo = env["repo"]
    (repo / "pkg" / "empty.py").write_text("", encoding="utf-8")
    run_git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
    run_git("add", "-A")
    run_git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "empty")
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    entry = dict(env["entry"], selected_commit=sha)
    write_produced(env["ws"].bundle, produce_repository(entry, repo, "2026-12-01T00:00:00Z"))
    env["ws"].bundle.reload()
    llm = FakeLLM()
    sources = {"demo": PinnedSource("demo", repo, sha)}
    e = OKFEnricher(env["ws"], llm, sources, meter_factory=FakeMeter, token_counter=FakeCounter())
    rec = e.run(concept_ids=["code/demo/pkg/empty.py"], dry_run=True).concepts[0]
    assert rec.status == "skipped" and rec.reason == "pkg/empty.py is empty at the pinned commit"
    assert llm.requests == []
