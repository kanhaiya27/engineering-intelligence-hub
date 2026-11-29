"""System E+OKF (WORK_PLAN C45): A-E unchanged, E+OKF = E + a navigation brief, identity frozen.

The model is a recording fake and retrieval a fixed stub: these tests check prompts, wiring and
accounting, never answer quality. Nothing here is a result.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from experiments.m5.manifest import ExperimentManifest, SystemID, okf_identity, okf_mismatches
from experiments.m5.metrics import OKF_NAVIGATION_FIELDS
from experiments.m5.runner import M5BenchmarkRunner, _trial_json
from knowledge.okf.bundle import OKFBundle
from knowledge.schemas.tasks import EngTaskRequest
from . import prompt_capture as pc

FIXTURE = Path(__file__).parent / "fixtures" / "prompts_before_c45.json"
BLOCK_HEAD = "OKF KNOWLEDGE BRIEF (background from the curated knowledge base; it is NOT repository evidence"


def _w(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def okf_root(tmp_path, monkeypatch):
    from core.config import settings

    root = tmp_path / "bundles"
    b = root / "kb"
    _w(b / "index.md", "---\nokf_version: \"0.2\"\n---\n\n# Directories\n\n* [flask](flask/) - 2 concepts\n")
    _w(b / "flask" / "index.md", "# Component\n\n* [Dispatch](dispatch.md) - How a request reaches a view.\n")
    _w(b / "flask" / "dispatch.md", "---\ntype: Component\ntitle: Dispatch\ndescription: How a request reaches a view.\n"
                                    "---\n\nURL rules map to endpoints; see [routing](routing.md).\n")
    _w(b / "flask" / "routing.md", "---\ntype: Component\ntitle: Routing\nstatus: deprecated\n---\n\nWerkzeug Map.\n")
    monkeypatch.setattr(settings.okf, "root", root)
    return b


class NavScriptLLM:
    """Recording fake: scripted navigator replies, fixed answer for every generation call."""

    def __new__(cls, nav_replies):
        llm = pc.recording_llm()
        replies = list(nav_replies)
        base = llm.generate

        def generate(request):
            if (request.system_prompt or "").startswith("You navigate"):
                from generation.base import GenerationResponse

                llm.requests.append(request)
                text = replies.pop(0) if replies else '{"open": [], "enough": true}'
                return GenerationResponse(text=text, model_id=request.model_id, input_tokens=33, output_tokens=7,
                                          latency_ms=1.0, finish_reason="stop", extra={"model_digest": "fake-digest"})
            return base(request)

        llm.generate = generate
        return llm


def _okf_runner(llm, tmp_path):
    m = ExperimentManifest.create_default(okf_bundle="kb")
    return M5BenchmarkRunner(manifest=m, llm_provider=llm, raw_output_dir=tmp_path / "raw",
                             processed_output_dir=tmp_path / "processed")


def _run(runner, llm, system_id, monkeypatch):
    pc.install_stubs(monkeypatch)
    task = pc.first_dev_task()
    runner._graph_store = object()
    req = EngTaskRequest(task_id=task.task_id, query=task.query, repository=task.repository)
    return task, runner._execute_system(system_id, task, llm)


# ------------------------------------------------------------------ A-E unchanged

def test_a_to_e_and_routed_prompts_are_byte_identical_to_before_c45(monkeypatch):
    """The fixture was captured on master f61a58f (before E+OKF) with the same harness."""
    before = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert before["captured_at_commit"].startswith("f61a58f")
    now = pc.capture(monkeypatch=monkeypatch)
    assert now["task_id"] == before["task_id"]
    assert set(now["systems"]) == set(pc.SYSTEMS)
    for sid in pc.SYSTEMS:
        assert now["systems"][sid] == before["systems"][sid], sid
    assert sum(len(v) for v in now["systems"].values()) == 12  # E and E_routed escalate 3 times each


def test_default_manifest_hash_is_unchanged_and_has_no_e_okf():
    """The hash depends on runtime settings (.env), so it is checked against the pre-C45 formula
    in the same environment: sha256 of the dump, which had no `okf` key before C45."""
    import hashlib

    m = ExperimentManifest.create_default()
    dump = m.model_dump()
    assert dump.pop("okf") is None
    old_formula = hashlib.sha256(json.dumps(dump, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    assert m.compute_hash() == old_formula
    assert m.okf is None and SystemID.SYSTEM_E_OKF.value not in m.systems
    # the capture on master f61a58f, taken without .env, matched this branch without .env (4adaaedb8462b641)
    assert len(json.loads(FIXTURE.read_text(encoding="utf-8"))["default_manifest_hash"]) == 16


def test_e_okf_is_not_in_any_default_run_list():
    from scripts.job_queue import ALL_SYSTEMS, EXTRA_SYSTEMS

    assert "system_e_okf" not in ALL_SYSTEMS and EXTRA_SYSTEMS == ["system_e_okf"]


def test_raw_records_of_other_systems_carry_no_okf_fields(tmp_path, monkeypatch):
    llm = pc.recording_llm()
    r = M5BenchmarkRunner(llm_provider=llm, raw_output_dir=tmp_path / "raw", processed_output_dir=tmp_path / "p")
    task, resp = _run(r, llm, "system_e", monkeypatch)
    rec = json.loads(_trial_json(r._evaluate_trial("system_e", task, resp, 0, "dev")))
    assert not set(rec) & OKF_NAVIGATION_FIELDS


# ------------------------------------------------------------------ E+OKF = E + brief

def test_e_okf_prompt_is_e_prompt_plus_the_brief(okf_root, tmp_path, monkeypatch):
    e_llm = pc.recording_llm()
    e_runner = M5BenchmarkRunner(llm_provider=e_llm, raw_output_dir=tmp_path / "e", processed_output_dir=tmp_path / "ep")
    _run(e_runner, e_llm, "system_e", monkeypatch)
    e_prompts = [q.prompt for q in e_llm.requests]

    llm = NavScriptLLM(['{"open": ["flask/"], "enough": false}', '{"open": ["flask/dispatch"], "enough": false}',
                        '{"open": ["flask/routing"], "enough": true}'])
    runner = _okf_runner(llm, tmp_path)
    _, resp = _run(runner, llm, "system_e_okf", monkeypatch)
    nav_calls = [q for q in llm.requests if (q.system_prompt or "").startswith("You navigate")]
    gen = [q for q in llm.requests if not (q.system_prompt or "").startswith("You navigate")]
    assert len(nav_calls) == 3 and len(gen) == len(e_prompts) == 4  # navigated once per task, not per attempt
    assert nav_calls[0].model_id == "qwen2.5-coder:7b"  # research navigator = the fixed model (one model, C2)
    for okf_prompt, e_prompt, okf_req, e_req in zip([q.prompt for q in gen], e_prompts, gen, e_llm.requests):
        head, rest = okf_prompt.split(BLOCK_HEAD, 1)
        block_end = rest.index("RETRIEVED REPOSITORY EVIDENCE:")
        assert head + rest[block_end:] == e_prompt  # removing the brief gives E's prompt exactly
        assert (okf_req.system_prompt, okf_req.model_id, okf_req.max_tokens, okf_req.temperature) == \
               (e_req.system_prompt, e_req.model_id, e_req.max_tokens, e_req.temperature)
        assert "[okf:" not in okf_prompt  # the brief is background, not a citable source for E's gate
        assert "`flask/dispatch` Dispatch (Component; unverified" in okf_prompt
        assert "DEPRECATED, do not rely on them as current: `flask/routing`" in okf_prompt
    nav = resp.metadata["okf_navigation"]
    assert nav["mode"] == "navigated" and nav["concept_ids"][:2] == ["flask/dispatch", "flask/routing"]


def test_e_okf_trial_counts_navigation_and_reports_it_separately(okf_root, tmp_path, monkeypatch):
    llm = NavScriptLLM(['{"open": ["flask/"], "enough": false}', '{"open": ["flask/dispatch"], "enough": true}'])
    runner = _okf_runner(llm, tmp_path)
    task, resp = _run(runner, llm, "system_e_okf", monkeypatch)
    tr = runner._evaluate_trial("system_e_okf", task, resp, 0, "dev")
    assert (tr.okf_navigation_calls, tr.okf_navigation_input_tokens, tr.okf_navigation_output_tokens) == (2, 66, 14)
    assert tr.input_tokens == 4 * 100 + 66 and tr.output_tokens == 4 * 20 + 14  # inside the totals too
    assert tr.okf_navigation_mode == "navigated" and tr.okf_navigation_concepts >= 1
    assert tr.okf_navigation_model_digest == "fake-digest"
    assert tr.okf_navigation_energy_joules is None  # the fake reports no energy: never invented
    assert "okf_navigation" in tr.latency_breakdown_ms
    rec = json.loads(_trial_json(tr))
    assert OKF_NAVIGATION_FIELDS <= set(rec)


def test_e_okf_navigation_failure_is_visible_and_the_trial_still_runs(okf_root, tmp_path, monkeypatch):
    llm = NavScriptLLM(["not json", "still not json"])
    runner = _okf_runner(llm, tmp_path)
    task, resp = _run(runner, llm, "system_e_okf", monkeypatch)
    tr = runner._evaluate_trial("system_e_okf", task, resp, 0, "dev")
    assert tr.okf_navigation_mode == "fallback"
    assert "invalid navigator reply" in resp.metadata["okf_navigation"]["fallback_reason"]


def test_e_okf_needs_an_okf_manifest(tmp_path, monkeypatch):
    llm = pc.recording_llm()
    r = M5BenchmarkRunner(llm_provider=llm, raw_output_dir=tmp_path / "r", processed_output_dir=tmp_path / "p")
    with pytest.raises(RuntimeError, match="manifest frozen with an OKF bundle"):
        _run(r, llm, "system_e_okf", monkeypatch)
    with pytest.raises(RuntimeError, match="manifest frozen with an OKF bundle"):
        r.okf_preflight()


# ------------------------------------------------------------------ frozen identity

def test_manifest_records_bundle_hash_and_navigator(okf_root):
    m = ExperimentManifest.create_default(okf_bundle="kb")
    ident = m.okf
    assert ident.bundle == "kb" and ident.concept_count == 2
    assert ident.bundle_sha256 == OKFBundle(okf_root).content_hash() and ident.bundle_sha256.startswith("sha256:")
    assert ident.navigator_model == "qwen2.5-coder:7b" and ident.navigator_model_digest is None  # static freeze
    assert ident.seed_search == "lexical"
    assert m.systems["system_e_okf"].max_escalations == m.systems["system_e"].max_escalations
    assert m.compute_hash() != ExperimentManifest.create_default().compute_hash()
    again = ExperimentManifest(**json.loads(m.model_dump_json()))  # a frozen file round-trips
    assert again.okf == ident and again.compute_hash() == m.compute_hash()


def test_bundle_hash_covers_concepts_only_and_detects_edits(okf_root):
    h = OKFBundle(okf_root).content_hash()
    _w(okf_root / "log.md", "# Update Log\n\n## 2026-11-29\n* touched\n")
    _w(okf_root / "flask" / "index.md", "# Component\n\n* [Dispatch](dispatch.md)\n")
    assert OKFBundle(okf_root).content_hash() == h  # derived files are not knowledge
    m = ExperimentManifest.create_default(okf_bundle="kb")
    (okf_root / "flask" / "routing.md").write_text("---\ntype: Component\ntitle: Routing\n---\n\nChanged.\n",
                                                   encoding="utf-8")
    assert OKFBundle(okf_root).content_hash() != h
    assert [d["field"] for d in okf_mismatches(m)] == ["okf.bundle_sha256"]


def test_preflight_refuses_a_changed_bundle_or_model(okf_root, tmp_path, monkeypatch):
    m = ExperimentManifest.create_default(okf_bundle="kb")
    m.okf.navigator_model_digest = "digest-at-freeze"
    llm = pc.recording_llm()
    r = M5BenchmarkRunner(manifest=m, llm_provider=llm, raw_output_dir=tmp_path / "r", processed_output_dir=tmp_path / "p")
    r.okf_snapshot_root = tmp_path / "snapshots"
    with pytest.raises(RuntimeError, match="no bundle snapshot records"):
        r.okf_preflight()  # C47: an E+OKF run must cite a committed snapshot of this bundle
    from knowledge.okf.snapshot import write_snapshot

    snap = write_snapshot(OKFBundle(okf_root), "kb", root=tmp_path / "snapshots")
    pre = r.okf_preflight()
    assert pre["bundle_sha256"] == m.okf.bundle_sha256 == snap["content_hash"]
    assert pre["bundle_snapshot"].endswith("bundle_snapshot_kb.json")
    assert [d["field"] for d in okf_mismatches(m, live_digest="another-digest")] == ["okf.navigator_model_digest"]
    _w(okf_root / "flask" / "new.md", "---\ntype: Note\n---\n\nnew\n")
    with pytest.raises(RuntimeError, match="okf.bundle_sha256"):
        r.okf_preflight()


def test_okf_identity_live_needs_the_model_digest(okf_root, monkeypatch):
    import generation.providers.factory as factory

    class NoModel:
        def model_digest(self, model):
            return None

    monkeypatch.setattr(factory, "build_provider", lambda name=None: NoModel())
    with pytest.raises(RuntimeError, match="not pulled"):
        okf_identity("kb", live=True)


# ------------------------------------------------------------------ analysis and trace

def test_ablation_list_has_e_to_e_okf():
    from experiments.m5.analysis import compute_ablation_deltas

    s = {"composite_quality_mean": 0.5, "latency_ms_mean": 1.0, "total_tokens_mean": 10.0,
         "total_energy_joules_mean": 1.0, "cost_usd_mean": 0.0, "co2e_grams_mean": 0.1, "quality_per_joule_mean": 0.5}
    deltas = compute_ablation_deltas({"system_e": s, "system_e_okf": dict(s, total_tokens_mean=15.0)})
    assert [(d.transition, d.delta_total_tokens) for d in deltas] == [("E -> E+OKF (Add OKF navigation)", 5.0)]
    assert len(compute_ablation_deltas({"system_d": s, "system_e": s})) == 1  # nothing added without E+OKF


def test_trace_request_okf_only_with_system_e():
    from pydantic import ValidationError

    from apps.api.contract.v1 import TraceRequest
    from apps.api.routers.trace_v1 import _system_key

    assert _system_key(TraceRequest(query="How?", system="E", okf_navigation=True)) == "E+OKF"
    assert _system_key(TraceRequest(query="How?", system="D")) == "D"
    with pytest.raises(ValidationError, match="only valid with system E"):
        TraceRequest(query="How?", system="B", okf_navigation=True)


def test_pipeline_page_can_trace_e_okf(okf_root, tmp_path, monkeypatch):
    from apps.api import trace_adapter
    from core.config import settings

    monkeypatch.setattr(settings.okf, "default_bundle", "kb")
    llm = NavScriptLLM(['{"open": ["flask/"], "enough": false}', '{"open": ["flask/dispatch"], "enough": true}'])
    r = M5BenchmarkRunner(llm_provider=llm, raw_output_dir=tmp_path / "r", processed_output_dir=tmp_path / "p")
    r._graph_store = object()
    monkeypatch.setattr(trace_adapter, "_runner", r)
    pc.install_stubs(monkeypatch)
    t = trace_adapter.run_trace("How does Flask dispatch a request to a view?", "E+OKF", "req-1")
    assert t.system.value == "E" and t.okf_navigation is not None  # contract 1.1.0: E + okf_navigation
    nav = t.okf_navigation
    assert nav.bundle == "kb" and nav.mode == "navigated" and nav.navigator_model == "qwen2.5-coder:7b"
    assert [c.concept_id for c in nav.concepts][0] == "flask/dispatch"
    assert nav.input_tokens.value == 66 and nav.energy_joules.value is None
    assert all(a.verification.executed for a in t.attempts)  # E's gate ran
    plain = trace_adapter.run_trace("How does Flask dispatch a request to a view?", "E", "req-2")
    assert plain.okf_navigation is None
