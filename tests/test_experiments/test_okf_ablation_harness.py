"""RQ9 ablation harness (WORK_PLAN C51, ASK_ME Q2 = (a)).

Configurations of System E+OKF, all with the system id system_e_okf: producer-only bundle and enriched
bundle (two manifests, each with its own okf.bundle_sha256), and the navigation-off control on either arm
(a manifest flag). The control uses, per task and trial, the same number of concepts k as the navigated run
of the same arm, read from that run's trial records. Navigated runs here go through the real JobQueue, so
the control reads the same files a real run writes. The model is a recording fake and retrieval a fixed
stub: these tests check manifests, wiring and prompts, never answer quality. Nothing here is a result.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from experiments.m5.manifest import (ExperimentManifest, SystemID, code_only_problems, enrichment_derivation,
                                     matched_k_from_run, okf_bundle_root)
from experiments.m5.runner import M5BenchmarkRunner, _trial_json
from knowledge.okf.bundle import OKFBundle
from knowledge.okf.snapshot import write_snapshot
from scripts.job_queue import JobQueue, ThermalGuard, build_plan
from . import prompt_capture as pc
from .test_system_e_okf import BLOCK_HEAD, NavScriptLLM

NAV = '{"open": ["code/"], "enough": false}'
NAV_REPLIES = [NAV, '{"open": ["code/fastapi/dependencies/"], "enough": false}',
               '{"open": ["code/fastapi/dependencies/utils"], "enough": true}']
# Navigated run, per trial: trial 0 walks to utils; trial 1 gets invalid replies and falls back to search.
# So k differs between trials of the same task, and matching per (task, trial) is actually exercised.
TRIAL_REPLIES = {0: NAV_REPLIES, 1: ["not json", "still not json"]}
MARK = "ENRICHED-MARKER: results are cached per request in dependency_cache."
ENRICHED_ID = "code/fastapi/dependencies/models"
ARMS = ["producer_only", "enriched"]


def _w(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _module(title: str, desc: str, body: str) -> str:
    return f"---\ntype: Python Module\ntitle: \"{title}\"\ndescription: \"{desc}\"\n---\n\n{body}\n"


def _enrich(bundle_root: Path, cid: str = ENRICHED_ID, by: str = "eih_enrichment/qwen2.5-coder-7b",
            verified_by: str | None = "human:avaneesh") -> None:
    ver = f"verified:\n- by: {verified_by}\n  at: '2026-12-02T10:00:00Z'\n" if verified_by else ""
    _w(bundle_root / f"{cid}.md",
       "---\ntype: Python Module\ntitle: fastapi.dependencies.models\ndescription: Dependant model.\n"
       f"generated:\n  by: {by}\n  at: '2026-12-02T09:00:00Z'\n{ver}---\n\n{MARK}\n")


@pytest.fixture
def research(tmp_path, monkeypatch):
    """okf_bundles/ with a code-only eih_research, its enriched copy, and a non-code bundle kb."""
    from core.config import settings

    root = tmp_path / "bundles"
    r = root / "eih_research"
    _w(r / "index.md", "# Directories\n\n* [code](code/) - code\n* [repositories](repositories/) - repos\n")
    _w(r / "repositories" / "index.md", "# Repository\n\n* [fastapi-fastapi](fastapi-fastapi.md) - fastapi/fastapi\n")
    _w(r / "repositories" / "fastapi-fastapi.md", "---\ntype: Repository\ntitle: fastapi/fastapi\n---\n\nPinned.\n")
    _w(r / "code" / "index.md", "# Directories\n\n* [fastapi](fastapi/) - 3 concepts\n")
    _w(r / "code" / "fastapi" / "index.md", "# Directories\n\n* [dependencies](dependencies/) - 2 concepts\n\n"
                                            "# Python Module\n\n* [fastapi.routing](routing.md) - APIRoute.\n")
    _w(r / "code" / "fastapi" / "routing.md", _module("fastapi.routing", "APIRoute and request handling.",
                                                      "Routes call [solve_dependencies](dependencies/utils.md)."))
    _w(r / "code" / "fastapi" / "dependencies" / "index.md",
       "# Python Module\n\n* [fastapi.dependencies.utils](utils.md) - solve_dependencies.\n"
       "* [fastapi.dependencies.models](models.md) - Dependant model.\n")
    _w(r / "code" / "fastapi" / "dependencies" / "utils.md",
       _module("fastapi.dependencies.utils", "Dependency resolution: solve_dependencies.",
               "Resolves sub-dependencies; see [models](models.md)."))
    _w(r / "code" / "fastapi" / "dependencies" / "models.md",
       _module("fastapi.dependencies.models", "Dependant model.", "Python module models of fastapi/fastapi."))
    shutil.copytree(r, root / "eih_research_enriched")
    _enrich(root / "eih_research_enriched")
    _w(root / "kb" / "flask" / "dispatch.md", "---\ntype: Component\ntitle: Dispatch\n---\n\nURL rules.\n")
    monkeypatch.setattr(settings.okf, "root", root)
    monkeypatch.setattr(settings.okf, "research_bundle", "eih_research")
    pc.install_stubs(monkeypatch)
    return root


def _arm(arm: str, **kw) -> ExperimentManifest:
    if arm == "producer_only":
        return ExperimentManifest.create_okf_research("producer_only", **kw)
    return ExperimentManifest.create_okf_research("enriched", "eih_research_enriched", **kw)


def _runner(m, llm, tmp_path, name):
    r = M5BenchmarkRunner(manifest=m, llm_provider=llm, raw_output_dir=tmp_path / name / "raw",
                          processed_output_dir=tmp_path / name / "p")
    r.okf_snapshot_root = tmp_path / "snapshots"
    r._graph_store = object()
    return r


def _gen(llm):
    return [q for q in llm.requests if not (q.system_prompt or "").startswith("You navigate")]


def _nav(llm):
    return [q for q in llm.requests if (q.system_prompt or "").startswith("You navigate")]


def _queue_run(m, tmp_path, name, replies_for_trial, trials=2, llms=None):
    """Run system_e_okf on the first dev task through the real JobQueue; returns (run_dir, results by trial)."""
    task = pc.first_dev_task()
    plan = build_plan(["system_e_okf"], [task.task_id], trials, 42)

    def execute(unit):
        llm = NavScriptLLM(replies_for_trial.get(unit["trial_index"], []))
        if llms is not None:
            llms[unit["trial_index"]] = llm
        r = _runner(m, llm, tmp_path, f"{name}_{unit['trial_index']}")
        resp = r._execute_system("system_e_okf", task, llm, trial_index=unit["trial_index"])
        return json.loads(_trial_json(r._evaluate_trial("system_e_okf", task, resp, unit["trial_index"], "dev")))

    run_dir = tmp_path / "queue" / name
    config = {"split": "dev", "systems": ["system_e_okf"], "manifest_hash": m.compute_hash(), "okf": m.okf.model_dump()}
    q = JobQueue(run_dir, config, plan, execute, ThermalGuard(read_temp=lambda: None), log=lambda s: None)
    q.run()
    rows = {r["trial_index"]: r for r in q.latest().values()}
    assert all(r["status"] == "ok" for r in rows.values()), [r["error"] for r in rows.values()]
    return run_dir, {t: r["result"] for t, r in rows.items()}


def _navigated(arm, tmp_path):
    m = _arm(arm)
    run_dir, res = _queue_run(m, tmp_path, f"nav_{arm}", TRIAL_REPLIES)
    return m, run_dir, {t: r["okf_k"] for t, r in res.items()}


# ------------------------------------------------------------------ the two arm manifests

def test_two_arm_manifests_share_system_e_okf_and_store_their_own_bundle_hash(research):
    p, e = _arm("producer_only"), _arm("enriched")
    hp = OKFBundle(research / "eih_research").content_hash()
    he = OKFBundle(research / "eih_research_enriched").content_hash()
    assert hp != he
    assert (p.okf.arm, p.okf.bundle, p.okf.bundle_sha256, p.okf.navigation) == ("producer_only", "eih_research", hp, True)
    assert (e.okf.arm, e.okf.bundle, e.okf.bundle_sha256, e.okf.navigation) == ("enriched", "eih_research_enriched", he, True)
    assert e.okf.producer_bundle_sha256 == hp and e.okf.enriched_concept_count == 1
    assert p.okf.producer_bundle_sha256 is None and p.okf.enriched_concept_count is None
    assert p.okf.matched_k is None and e.okf.matched_k is None
    for m in (p, e):  # no new system id; A-E exactly as in the default manifest
        assert set(m.systems) == set(ExperimentManifest.create_default().systems) | {SystemID.SYSTEM_E_OKF.value}
        for sid, cfg in ExperimentManifest.create_default().systems.items():
            assert m.systems[sid] == cfg, sid
        assert m.systems["system_e_okf"].max_escalations == m.systems["system_e"].max_escalations
        again = ExperimentManifest(**json.loads(m.model_dump_json()))  # a frozen file round-trips
        assert again.okf == m.okf and again.compute_hash() == m.compute_hash()
    assert p.compute_hash() != e.compute_hash()


def test_pre_c51_okf_manifest_hash_is_unchanged(research):
    """An E+OKF manifest without RQ9 fields hashes as before C51 (the new keys are left out)."""
    m = ExperimentManifest.create_default(okf_bundle="eih_research")
    dump = m.model_dump()
    for k in ("arm", "navigation", "producer_bundle_sha256", "enriched_concept_count", "matched_k", "matched_k_source"):
        dump["okf"].pop(k)
    assert m.compute_hash() == hashlib.sha256(json.dumps(dump, sort_keys=True).encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------------ freezing refuses the wrong bundle

def test_freeze_refuses_a_bundle_that_is_not_code_only(research):
    assert code_only_problems(okf_bundle_root("eih_research")) == []
    assert "not code-only" in code_only_problems(okf_bundle_root("kb"))[0]
    with pytest.raises(ValueError, match="not code-only"):
        ExperimentManifest.create_okf_research("producer_only", "kb")
    with pytest.raises(ValueError, match="bundle not found"):
        ExperimentManifest.create_okf_research("producer_only", "nope")
    with pytest.raises(ValueError, match="unknown RQ9 arm"):
        ExperimentManifest.create_okf_research("both")
    with pytest.raises(ValueError, match="needs its own bundle directory"):
        ExperimentManifest.create_okf_research("enriched")
    with pytest.raises(ValueError, match="different directory"):
        ExperimentManifest.create_okf_research("enriched", "eih_research")


@pytest.mark.parametrize("change, reason", [
    (lambda e: _enrich(e, by="human:avaneesh"), "edited by a reviewer"),
    (lambda e: _enrich(e, verified_by=None), "not approved by a person"),
    (lambda e: _enrich(e, by="eih_agent/chat"), "not by the enrichment agent"),
    (lambda e: _w(e / "code" / "fastapi" / "extra.md", _module("x", "y", "z")), "not in the producer bundle"),
    (lambda e: (e / "code" / "fastapi" / "routing.md").unlink(), "missing from the enriched bundle"),
    (lambda e: shutil.copy(e.parent / "eih_research" / f"{ENRICHED_ID}.md", e / f"{ENRICHED_ID}.md"),
     "nothing is enriched"),
])
def test_enriched_bundle_must_be_producer_plus_approved_enrichment_only(research, change, reason):
    e = research / "eih_research_enriched"
    change(e)
    problems, _ = enrichment_derivation(research / "eih_research", e)
    assert any(reason in p for p in problems), problems
    with pytest.raises(ValueError, match=reason):
        ExperimentManifest.create_okf_research("enriched", "eih_research_enriched")


# ------------------------------------------------------------------ navigated arms

@pytest.mark.parametrize("arm", ARMS)
def test_navigated_arms_walk_their_own_bundle_and_record_k(research, tmp_path, arm):
    m = _arm(arm)
    llms = {}
    _, res = _queue_run(m, tmp_path, f"nav_{arm}", {0: NAV_REPLIES}, trials=1, llms=llms)
    assert len(_nav(llms[0])) == 3
    tr = res[0]
    assert tr["okf_navigation_mode"] == "navigated" and tr["okf_navigation_calls"] == 3
    # k is recorded in every E+OKF trial: the concepts the walk put in the brief
    assert tr["okf_k"] == tr["okf_navigation_concepts"] >= 1
    assert (tr["okf_k_mode"], tr["okf_k_target"]) == ("navigated", None)


def test_enriched_arm_brief_carries_the_enriched_text(research, tmp_path):
    replies = [NAV, '{"open": ["code/fastapi/dependencies/"], "enough": false}',
               '{"open": ["code/fastapi/dependencies/models"], "enough": true}']
    seen = {}
    for arm in ARMS:
        llm = NavScriptLLM(replies)
        _runner(_arm(arm), llm, tmp_path, arm)._execute_system("system_e_okf", pc.first_dev_task(), llm, 0)
        seen[arm] = _gen(llm)[0].prompt
    assert MARK in seen["enriched"] and MARK not in seen["producer_only"]


# ------------------------------------------------------------------ navigation-off control, both arms

@pytest.mark.parametrize("arm", ARMS)
def test_control_runs_on_both_arms_with_the_navigated_k_per_task_and_trial(research, tmp_path, arm):
    nav_m, nav_dir, nav_k = _navigated(arm, tmp_path)
    assert len(set(nav_k.values())) == 2, nav_k  # trials differ, so per-trial matching is tested

    off = _arm(arm, navigation=False, navigated_run=nav_dir)
    task = pc.first_dev_task()
    assert off.okf.arm == arm and off.okf.navigation is False
    assert off.okf.matched_k == {f"{task.task_id}|{t}": k for t, k in nav_k.items()}
    src = off.okf.matched_k_source
    assert src["run_id"] == nav_dir.name and src["manifest_hash"] == nav_m.compute_hash() and src["units"] == 2
    assert src["results_sha256"] == hashlib.sha256((nav_dir / "results.jsonl").read_bytes()).hexdigest()
    # only the flag and the matched k differ from the navigated identity of the same arm
    assert off.okf.model_copy(update={"navigation": True, "matched_k": None, "matched_k_source": None}) == nav_m.okf
    assert "navigation off" in off.systems["system_e_okf"].system_name
    assert off.compute_hash() != nav_m.compute_hash()

    llms = {}
    _, res = _queue_run(off, tmp_path, f"off_{arm}", {}, llms=llms)
    bundle = OKFBundle(okf_bundle_root(off.okf.bundle))
    for t, tr in res.items():
        assert _nav(llms[t]) == []  # no navigator call: no index.md, no model choice, no link following
        assert (tr["okf_k"], tr["okf_k_target"], tr["okf_k_mode"]) == (nav_k[t], nav_k[t], "matched")
        assert tr["okf_k"] == tr["okf_navigation_concepts"] == nav_k[t]  # control k == navigated k
        assert (tr["okf_navigation_mode"], tr["okf_navigation_calls"], tr["okf_navigation_input_tokens"]) == \
               ("search_only", 0, 0)
        assert tr["okf_navigation_energy_joules"] is None  # nothing measured, nothing invented
        top_k = [c.id for c, _ in bundle.search(task.query, limit=nav_k[t])]
        brief = _gen(llms[t])[0].prompt
        assert f"KNOWLEDGE BRIEF (OKF search only; {nav_k[t]} concept(s))" in brief
        assert [cid for cid in top_k if f"`{cid}`" in brief] == top_k  # the top k of the same lexical search
    if arm == "enriched" and ENRICHED_ID in [c.id for c, _ in bundle.search(task.query, limit=max(nav_k.values()))]:
        assert any(MARK in _gen(l)[0].prompt for l in llms.values())


def test_control_prompt_is_e_prompt_plus_a_brief_in_the_same_block(research, tmp_path):
    e_llm = pc.recording_llm()
    e = M5BenchmarkRunner(llm_provider=e_llm, raw_output_dir=tmp_path / "e", processed_output_dir=tmp_path / "ep")
    e._graph_store = object()
    task = pc.first_dev_task()
    e._execute_system("system_e", task, e_llm)
    e_prompts = [q.prompt for q in e_llm.requests]

    _, nav_dir, nav_k = _navigated("producer_only", tmp_path)
    off = _arm("producer_only", navigation=False, navigated_run=nav_dir)
    llm = NavScriptLLM([])
    r = _runner(off, llm, tmp_path, "off")
    resp = r._execute_system("system_e_okf", task, llm, trial_index=0)
    gen = _gen(llm)
    assert len(gen) == len(e_prompts)
    for p, e_prompt in zip([q.prompt for q in gen], e_prompts):
        head, rest = p.split(BLOCK_HEAD, 1)  # the same wrapper block, at the same place
        assert head + rest[rest.index("RETRIEVED REPOSITORY EVIDENCE:"):] == e_prompt
        assert "[okf:" not in p and "Navigation failed" not in p
    tr = r._evaluate_trial("system_e_okf", task, resp, 0, "dev")
    rest = gen[0].prompt.split(BLOCK_HEAD, 1)[1]
    brief = rest[rest.index("\n") + 1: rest.index("RETRIEVED REPOSITORY EVIDENCE:") - 2]  # the text the model got
    assert brief.startswith(f"KNOWLEDGE BRIEF (OKF search only; {nav_k[0]} concept(s))")
    assert tr.okf_brief_chars == len(brief)
    assert tr.okf_brief_sha256 == hashlib.sha256(brief.encode("utf-8")).hexdigest()


def test_control_brief_differs_from_a_navigated_brief_only_in_the_header(research):
    """Same concepts -> same blocks: the renderer, the per-concept budget and the instructions are shared."""
    from types import SimpleNamespace

    from knowledge.okf.navigator import NavBudget, OKFNavigator

    nv = OKFNavigator(SimpleNamespace(bundle=OKFBundle(research / "eih_research"), name="eih_research"),
                      pc.recording_llm(), "m", vector_index=None)
    off = nv.search_only("How does solve_dependencies cache results?", NavBudget(max_concept_chars=30), k=2)
    assert len(off.concept_ids) == 2
    # fewer matching concepts than k: the control gets what the search finds (okf_k < okf_k_target is recorded)
    assert len(nv.search_only("How does solve_dependencies cache results?", NavBudget(), k=5).concept_ids) == 2
    on = type(off)(**{**off.__dict__, "mode": "navigated"})
    a, b = nv.brief(off, 30, citable=False).split("\n"), nv.brief(on, 30, citable=False).split("\n")
    assert a[0].startswith("KNOWLEDGE BRIEF (OKF search only;") and b[0].startswith("KNOWLEDGE BRIEF (OKF navigation,")
    assert a[1:] == b[1:]
    assert "[... truncated]" in "\n".join(a)  # max_concept_chars applies to the control as well
    assert nv.search_only("How does solve_dependencies cache results?", NavBudget(), k=0).concept_ids == []


# ------------------------------------------------------------------ the control refuses without navigated k

def test_control_cannot_be_frozen_without_a_finished_navigated_run_of_the_same_arm(research, tmp_path):
    with pytest.raises(ValueError, match="needs --navigated-run"):
        _arm("producer_only", navigation=False)
    with pytest.raises(ValueError, match="records missing"):
        _arm("producer_only", navigation=False, navigated_run=tmp_path / "no_such_run")
    _, enr_dir, _ = _navigated("enriched", tmp_path)
    with pytest.raises(ValueError, match="another OKF identity"):  # k of the other arm
        _arm("producer_only", navigation=False, navigated_run=enr_dir)
    _, nav_dir, _ = _navigated("producer_only", tmp_path)
    # a run that is itself navigation-off
    off_run = tmp_path / "queue" / "fake_off"
    shutil.copytree(nav_dir, off_run)
    rj = json.loads((off_run / "run.json").read_text(encoding="utf-8"))
    rj["config"]["okf"]["navigation"] = False
    (off_run / "run.json").write_text(json.dumps(rj), encoding="utf-8")
    with pytest.raises(ValueError, match="itself a navigation-off run"):
        _arm("producer_only", navigation=False, navigated_run=off_run)
    # an unfinished navigated run: one unit errored
    bad = tmp_path / "queue" / "bad"
    shutil.copytree(nav_dir, bad)
    rows = [json.loads(l) for l in (bad / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    rows[-1] = {**rows[-1], "status": "error", "result": None, "error": "boom"}
    (bad / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    with pytest.raises(ValueError, match="no finished k for 1 unit"):
        _arm("producer_only", navigation=False, navigated_run=bad)


def test_control_refuses_to_run_when_a_unit_has_no_navigated_k(research, tmp_path):
    _, nav_dir, _ = _navigated("producer_only", tmp_path)
    off = _arm("producer_only", navigation=False, navigated_run=nav_dir)
    task = pc.first_dev_task()
    llm = NavScriptLLM([])
    r = _runner(off, llm, tmp_path, "off")
    with pytest.raises(RuntimeError, match="no navigated k for task .* trial 2"):
        r._execute_system("system_e_okf", task, llm, trial_index=2)  # the navigated run had trials 0 and 1
    with pytest.raises(RuntimeError, match="no navigated k"):
        r._execute_system("system_e_okf", task, llm)  # no trial index: k cannot be looked up
    plan = build_plan(["system_e", "system_e_okf"], [task.task_id], 3, 42)
    assert r.okf_control_missing_k(plan) == [f"system_e_okf|{task.task_id}|2"]  # job_queue refuses before unit 1


def test_control_refuses_when_the_navigated_records_changed_or_are_gone(research, tmp_path):
    _, nav_dir, _ = _navigated("producer_only", tmp_path)
    off = _arm("producer_only", navigation=False, navigated_run=nav_dir)
    write_snapshot(OKFBundle(okf_bundle_root("eih_research")), "eih_research", root=tmp_path / "snapshots")
    r = _runner(off, pc.recording_llm(), tmp_path, "off")
    pre = r.okf_preflight()
    assert pre["navigation"] is False and pre["matched_k_source"]["run_id"] == nav_dir.name
    with open(nav_dir / "results.jsonl", "a", encoding="utf-8") as f:
        f.write("\n")
    with pytest.raises(RuntimeError, match="changed since the control was frozen"):
        r.okf_preflight()
    (nav_dir / "results.jsonl").unlink()
    with pytest.raises(RuntimeError, match="navigated trial records missing"):
        r.okf_preflight()


def test_rq9_control_without_matched_k_refuses_and_the_fallback_is_only_outside_rq9(research, tmp_path):
    _, nav_dir, _ = _navigated("producer_only", tmp_path)
    off = _arm("producer_only", navigation=False, navigated_run=nav_dir)
    stripped = off.model_copy(update={"okf": off.okf.model_copy(update={"matched_k": None, "matched_k_source": None})})
    r = _runner(stripped, NavScriptLLM([]), tmp_path, "stripped")
    with pytest.raises(RuntimeError, match="no matched k"):
        r._execute_system("system_e_okf", pc.first_dev_task(), r.llm_provider, trial_index=0)
    write_snapshot(OKFBundle(okf_bundle_root("eih_research")), "eih_research", root=tmp_path / "snapshots")
    with pytest.raises(RuntimeError, match="max_concepts fallback is not used for RQ9"):
        r.okf_preflight()
    # Documented fallback (not RQ9): a manifest without an arm, navigation off -> top max_concepts.
    fb = ExperimentManifest.create_default(okf_bundle="eih_research")
    fb.okf = fb.okf.model_copy(update={"navigation": False})
    llm = NavScriptLLM([])
    rf = _runner(fb, llm, tmp_path, "fallback")
    task = pc.first_dev_task()
    resp = rf._execute_system("system_e_okf", task, llm, trial_index=0)
    tr = rf._evaluate_trial("system_e_okf", task, resp, 0, "dev")
    hits = OKFBundle(okf_bundle_root("eih_research")).search(task.query, limit=fb.okf.max_concepts)
    assert (tr.okf_k_mode, tr.okf_k_target, tr.okf_k) == ("max_concepts", None, len(hits))


# ------------------------------------------------------------------ refusal when the bundle changed

@pytest.mark.parametrize("config", ["producer_only", "enriched", "off_producer_only", "off_enriched"])
def test_run_refuses_to_start_when_the_bundle_hash_changed(research, tmp_path, config):
    arm = config.replace("off_", "")
    if config.startswith("off_"):
        _, nav_dir, _ = _navigated(arm, tmp_path)
        m = _arm(arm, navigation=False, navigated_run=nav_dir)
    else:
        m = _arm(arm)
    root = okf_bundle_root(m.okf.bundle)
    write_snapshot(OKFBundle(root), m.okf.bundle, root=tmp_path / "snapshots")
    r = _runner(m, pc.recording_llm(), tmp_path, config)
    pre = r.okf_preflight()
    assert (pre["bundle_sha256"], pre["arm"], pre["navigation"]) == (m.okf.bundle_sha256, m.okf.arm, m.okf.navigation)
    _w(root / "code" / "fastapi" / "routing.md", _module("fastapi.routing", "APIRoute.", "Changed after freezing."))
    with pytest.raises(RuntimeError, match="okf.bundle_sha256"):
        r.okf_preflight()
    with pytest.raises(RuntimeError, match="okf.bundle_sha256"):
        r.run_split(split_name="dev", system_ids=["system_e_okf"], trials_count=1, max_tasks=1)


def test_job_queue_refuses_a_real_e_okf_run_without_an_rq9_manifest(research, tmp_path):
    from scripts.job_queue import m5_executor

    with pytest.raises(RuntimeError, match="needs --manifest with an RQ9 manifest"):
        m5_executor("ollama", None, "dev", ["system_e", "system_e_okf"])
    legacy = tmp_path / "legacy.json"  # an E+OKF manifest without an arm (pre-C51 style)
    legacy.write_text(ExperimentManifest.create_default(okf_bundle="eih_research").model_dump_json(), encoding="utf-8")
    with pytest.raises(RuntimeError, match="needs --manifest with an RQ9 manifest"):
        m5_executor("ollama", str(legacy), "dev", ["system_e_okf"])


def test_freeze_cli_writes_each_configuration_and_never_overwrites(research, tmp_path, capsys):
    from scripts.okf_manifest import main

    out = tmp_path / "m"
    main(["freeze", "--arm", "producer_only", "--out", str(out / "p.json"), "--no-live"])
    main(["freeze", "--arm", "enriched", "--bundle", "eih_research_enriched", "--out", str(out / "e.json"), "--no-live"])
    with pytest.raises(SystemExit, match="needs --navigated-run"):
        main(["freeze", "--arm", "producer_only", "--navigation", "off", "--out", str(out / "off.json"), "--no-live"])
    _, nav_dir, nav_k = _navigated("producer_only", tmp_path)
    main(["freeze", "--arm", "producer_only", "--navigation", "off", "--navigated-run", str(nav_dir),
          "--out", str(out / "off.json"), "--no-live"])
    assert '"matched_k_units": 2' in capsys.readouterr().out
    loaded = {n: ExperimentManifest(**json.loads((out / f"{n}.json").read_text(encoding="utf-8")))
              for n in ("p", "e", "off")}
    assert [(m.okf.arm, m.okf.navigation) for m in loaded.values()] == \
           [("producer_only", True), ("enriched", True), ("producer_only", False)]
    assert loaded["e"].okf.producer_bundle_sha256 == loaded["p"].okf.bundle_sha256
    assert sorted(loaded["off"].okf.matched_k.values()) == sorted(nav_k.values())
    assert loaded["off"].compute_hash() == _arm("producer_only", navigation=False, navigated_run=nav_dir).compute_hash()
    with pytest.raises(SystemExit, match="never overwritten"):
        main(["freeze", "--arm", "producer_only", "--out", str(out / "p.json"), "--no-live"])
    with pytest.raises(SystemExit, match="not code-only"):
        main(["freeze", "--arm", "producer_only", "--bundle", "kb", "--out", str(out / "kb.json"), "--no-live"])


def test_matched_k_reads_records_written_before_okf_k_existed(research, tmp_path):
    """Older navigated records carry only okf_navigation_concepts: k is read from it."""
    m, nav_dir, nav_k = _navigated("producer_only", tmp_path)
    rows = [json.loads(l) for l in (nav_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    for r in rows:
        r["result"].pop("okf_k")
    (nav_dir / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    k_map, _ = matched_k_from_run(nav_dir, m.okf.model_copy(update={"navigation": False}))
    assert sorted(k_map.values()) == sorted(nav_k.values())
