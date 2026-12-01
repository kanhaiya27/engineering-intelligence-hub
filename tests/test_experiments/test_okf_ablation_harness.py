"""RQ9 ablation harness (WORK_PLAN C51, ASK_ME Q2 = (a)).

Three configurations of System E+OKF, all with the system id system_e_okf:
producer-only bundle, enriched bundle (two manifests, each with its own okf.bundle_sha256) and the
navigation-off control (a manifest flag). The model is a recording fake and retrieval a fixed stub:
these tests check manifests, wiring and prompts, never answer quality. Nothing here is a result.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from experiments.m5.manifest import (ExperimentManifest, SystemID, code_only_problems, enrichment_derivation,
                                     okf_bundle_root)
from experiments.m5.runner import M5BenchmarkRunner
from knowledge.okf.bundle import OKFBundle
from knowledge.okf.snapshot import write_snapshot
from . import prompt_capture as pc
from .test_system_e_okf import BLOCK_HEAD, NavScriptLLM, _run

NAV = '{"open": ["code/"], "enough": false}'
NAV_REPLIES = [NAV, '{"open": ["code/fastapi/dependencies/"], "enough": false}',
               '{"open": ["code/fastapi/dependencies/utils"], "enough": true}']
MARK = "ENRICHED-MARKER: results are cached per request in dependency_cache."
ENRICHED_ID = "code/fastapi/dependencies/models"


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
    return root


def _manifests():
    return {
        "producer_only": ExperimentManifest.create_okf_research("producer_only"),
        "enriched": ExperimentManifest.create_okf_research("enriched", "eih_research_enriched"),
        "navigation_off": ExperimentManifest.create_okf_research("producer_only", navigation=False),
    }


def _runner(m, llm, tmp_path, name):
    r = M5BenchmarkRunner(manifest=m, llm_provider=llm, raw_output_dir=tmp_path / name / "raw",
                          processed_output_dir=tmp_path / name / "p")
    r.okf_snapshot_root = tmp_path / "snapshots"
    return r


def _gen(llm):
    return [q for q in llm.requests if not (q.system_prompt or "").startswith("You navigate")]


def _nav(llm):
    return [q for q in llm.requests if (q.system_prompt or "").startswith("You navigate")]


# ------------------------------------------------------------------ the three manifests

def test_two_arm_manifests_share_system_e_okf_and_store_their_own_bundle_hash(research):
    ms = _manifests()
    p, e = ms["producer_only"], ms["enriched"]
    hp = OKFBundle(research / "eih_research").content_hash()
    he = OKFBundle(research / "eih_research_enriched").content_hash()
    assert hp != he
    assert (p.okf.arm, p.okf.bundle, p.okf.bundle_sha256, p.okf.navigation) == ("producer_only", "eih_research", hp, True)
    assert (e.okf.arm, e.okf.bundle, e.okf.bundle_sha256, e.okf.navigation) == ("enriched", "eih_research_enriched", he, True)
    assert e.okf.producer_bundle_sha256 == hp and e.okf.enriched_concept_count == 1
    assert p.okf.producer_bundle_sha256 is None and p.okf.enriched_concept_count is None
    for m in ms.values():  # no new system id; A-E exactly as in the default manifest
        assert set(m.systems) == set(ExperimentManifest.create_default().systems) | {SystemID.SYSTEM_E_OKF.value}
        for sid, cfg in ExperimentManifest.create_default().systems.items():
            assert m.systems[sid] == cfg, sid
        assert m.systems["system_e_okf"].max_escalations == m.systems["system_e"].max_escalations
    hashes = {k: m.compute_hash() for k, m in ms.items()}
    assert len(set(hashes.values())) == 3
    for m in ms.values():  # a frozen file round-trips with the same hash
        again = ExperimentManifest(**json.loads(m.model_dump_json()))
        assert again.okf == m.okf and again.compute_hash() == m.compute_hash()


def test_navigation_off_is_a_flag_on_the_same_bundle(research):
    on, off = ExperimentManifest.create_okf_research("producer_only"), \
        ExperimentManifest.create_okf_research("producer_only", navigation=False)
    assert off.okf.navigation is False
    assert off.okf.model_copy(update={"navigation": True}) == on.okf  # only the flag differs in the identity
    assert "navigation off" in off.systems["system_e_okf"].system_name
    assert off.compute_hash() != on.compute_hash()
    e_off = ExperimentManifest.create_okf_research("enriched", "eih_research_enriched", navigation=False)
    assert e_off.okf.arm == "enriched" and e_off.okf.navigation is False  # the flag works on either arm


def test_pre_c51_okf_manifest_hash_is_unchanged(research):
    """An E+OKF manifest without RQ9 fields hashes as before C51 (the new keys are left out)."""
    import hashlib

    m = ExperimentManifest.create_default(okf_bundle="eih_research")
    dump = m.model_dump()
    for k in ("arm", "navigation", "producer_bundle_sha256", "enriched_concept_count"):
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


# ------------------------------------------------------------------ the three configurations run

@pytest.mark.parametrize("config", ["producer_only", "enriched"])
def test_arms_navigate_their_own_bundle(research, tmp_path, monkeypatch, config):
    m = _manifests()[config]
    llm = NavScriptLLM(NAV_REPLIES)
    r = _runner(m, llm, tmp_path, config)
    task, resp = _run(r, llm, "system_e_okf", monkeypatch)
    assert len(_nav(llm)) == 3
    nav = resp.metadata["okf_navigation"]
    assert nav["mode"] == "navigated" and nav["concept_ids"][0] == "code/fastapi/dependencies/utils"
    tr = r._evaluate_trial("system_e_okf", task, resp, 0, "dev")
    assert tr.okf_navigation_mode == "navigated" and tr.okf_navigation_calls == 3
    prompts = "\n".join(q.prompt for q in _gen(llm))
    if ENRICHED_ID in nav["concept_ids"]:  # reached as a search seed
        assert (MARK in prompts) == (config == "enriched")


def test_enriched_arm_brief_carries_the_enriched_text(research, tmp_path, monkeypatch):
    replies = [NAV, '{"open": ["code/fastapi/dependencies/"], "enough": false}',
               '{"open": ["code/fastapi/dependencies/models"], "enough": true}']
    seen = {}
    for config in ("producer_only", "enriched"):
        llm = NavScriptLLM(replies)
        _run(_runner(_manifests()[config], llm, tmp_path, config), llm, "system_e_okf", monkeypatch)
        seen[config] = _gen(llm)[0].prompt
    assert MARK in seen["enriched"] and MARK not in seen["producer_only"]


def test_navigation_off_gets_search_concepts_through_the_same_renderer(research, tmp_path, monkeypatch):
    e_llm = pc.recording_llm()
    _run(M5BenchmarkRunner(llm_provider=e_llm, raw_output_dir=tmp_path / "e", processed_output_dir=tmp_path / "ep"),
         e_llm, "system_e", monkeypatch)
    e_prompts = [q.prompt for q in e_llm.requests]

    m = _manifests()["navigation_off"]
    llm = NavScriptLLM(NAV_REPLIES)  # scripted replies are never asked for
    r = _runner(m, llm, tmp_path, "off")
    task, resp = _run(r, llm, "system_e_okf", monkeypatch)
    assert _nav(llm) == []  # no navigator call: no index.md, no model choice, no link following
    nav = resp.metadata["okf_navigation"]
    bundle = OKFBundle(research / "eih_research")
    expected = [c.id for c, _ in bundle.search(task.query, limit=m.okf.max_concepts)]
    assert expected and nav["concept_ids"] == expected  # the same lexical search that seeds navigation
    assert nav["mode"] == "search_only" and nav["stopped"] == "navigation_off" and nav["calls"] == []
    assert all(s["action"] == "search" for s in nav["steps"])
    gen = _gen(llm)
    assert len(gen) == len(e_prompts)
    for p, e_prompt in zip([q.prompt for q in gen], e_prompts):
        head, rest = p.split(BLOCK_HEAD, 1)  # the same wrapper block, at the same place
        assert head + rest[rest.index("RETRIEVED REPOSITORY EVIDENCE:"):] == e_prompt
        assert f"KNOWLEDGE BRIEF (OKF search only; {len(expected)} concept(s))" in p
        assert "[okf:" not in p and "Navigation failed" not in p
    tr = r._evaluate_trial("system_e_okf", task, resp, 0, "dev")
    assert (tr.okf_navigation_mode, tr.okf_navigation_calls, tr.okf_navigation_input_tokens) == ("search_only", 0, 0)
    assert tr.okf_navigation_energy_joules is None  # nothing measured, nothing invented
    assert tr.okf_navigation_concepts == len(expected)
    import hashlib

    rest = gen[0].prompt.split(BLOCK_HEAD, 1)[1]
    brief = rest[rest.index("\n") + 1: rest.index("RETRIEVED REPOSITORY EVIDENCE:") - 2]  # the text the model got
    assert brief.startswith("KNOWLEDGE BRIEF (OKF search only;")
    assert tr.okf_brief_chars == len(brief)
    assert tr.okf_brief_sha256 == hashlib.sha256(brief.encode("utf-8")).hexdigest()


def test_navigation_off_brief_differs_from_a_navigated_brief_only_in_the_header(research):
    """Same concepts -> same blocks: the renderer, the per-concept budget and the instructions are shared."""
    from types import SimpleNamespace

    from knowledge.okf.navigator import NavBudget, OKFNavigator

    nv = OKFNavigator(SimpleNamespace(bundle=OKFBundle(research / "eih_research"), name="eih_research"),
                      pc.recording_llm(), "m", vector_index=None)
    off = nv.search_only("How does solve_dependencies cache results?", NavBudget(max_concept_chars=30))
    on = type(off)(**{**off.__dict__, "mode": "navigated"})
    a, b = nv.brief(off, 30, citable=False).split("\n"), nv.brief(on, 30, citable=False).split("\n")
    assert a[0].startswith("KNOWLEDGE BRIEF (OKF search only;") and b[0].startswith("KNOWLEDGE BRIEF (OKF navigation,")
    assert a[1:] == b[1:]
    assert "[... truncated]" in "\n".join(a)  # max_concept_chars applies to the control as well


# ------------------------------------------------------------------ refusal when the bundle changed

@pytest.mark.parametrize("config", ["producer_only", "enriched", "navigation_off"])
def test_run_refuses_to_start_when_the_bundle_hash_changed(research, tmp_path, config):
    m = _manifests()[config]
    root = okf_bundle_root(m.okf.bundle)
    write_snapshot(OKFBundle(root), m.okf.bundle, root=tmp_path / "snapshots")
    r = _runner(m, pc.recording_llm(), tmp_path, config)
    pre = r.okf_preflight()
    assert (pre["bundle_sha256"], pre["arm"], pre["navigation"]) == \
           (m.okf.bundle_sha256, m.okf.arm, m.okf.navigation)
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
    main(["freeze", "--arm", "producer_only", "--navigation", "off", "--out", str(out / "off.json"), "--no-live"])
    loaded = {n: ExperimentManifest(**json.loads((out / f"{n}.json").read_text(encoding="utf-8")))
              for n in ("p", "e", "off")}
    assert [(m.okf.arm, m.okf.navigation) for m in loaded.values()] == \
           [("producer_only", True), ("enriched", True), ("producer_only", False)]
    assert loaded["e"].okf.producer_bundle_sha256 == loaded["p"].okf.bundle_sha256
    with pytest.raises(SystemExit, match="never overwritten"):
        main(["freeze", "--arm", "producer_only", "--out", str(out / "p.json"), "--no-live"])
    with pytest.raises(SystemExit, match="not code-only"):
        main(["freeze", "--arm", "producer_only", "--bundle", "kb", "--out", str(out / "kb.json"), "--no-live"])
