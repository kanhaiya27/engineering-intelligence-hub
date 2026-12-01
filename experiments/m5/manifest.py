"""
Engineering Intelligence Hub — Controlled Experiment Manifest (Phase-2 M5)
==========================================================================
Defines the frozen experimental parameters and system specifications for the
M5 comparative benchmark.

Reproducibility Principle:
Every experimental run is bound to a cryptographically hashed manifest.
All variables not under active investigation are FROZEN across all systems.
"""

from __future__ import annotations

import hashlib
import json
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field


class SystemID(str, Enum):
    """The five experimental systems under comparison in M5."""
    BASELINE_A = "baseline_a"  # LLM only (no RAG, no graph, no gate)
    BASELINE_B = "baseline_b"  # Fixed Hybrid RAG (dense + BM25, no graph, no gate)
    SYSTEM_C   = "system_c"    # Task-Aware Adaptive RAG (M1 + M3, no graph, no gate)
    SYSTEM_D   = "system_d"    # Task-Aware + Knowledge Graph RAG (M1 + M2 + M3, no gate)
    SYSTEM_E   = "system_e"    # Full Proposed System (M1 + M2 + M3 + M4 Quality Gate & Escalation)
    # E + task-aware model routing 1.5B -> 3B -> 7B (plan C1 "model tier selected per
    # task", RQ4). One added capability over E, so delta(E -> E_routed) isolates routing.
    SYSTEM_E_ROUTED = "system_e_routed"
    # E + an OKF navigation brief (index.md -> concept -> link, knowledge/okf/navigator.py)
    # prepended to the context (WORK_PLAN C45). One added capability over E, so
    # delta(E -> E+OKF) isolates OKF navigation. Not part of the default run list.
    SYSTEM_E_OKF = "system_e_okf"


class SystemConfig(BaseModel):
    """Configuration specification for one experimental system."""
    system_id: SystemID
    system_name: str
    description: str
    task_classifier_enabled: bool = False
    retrieval_mode: str = "none"  # "none" | "fixed_hybrid" | "adaptive"
    graph_context_enabled: bool = False
    quality_gate_enabled: bool = False
    escalation_enabled: bool = False
    max_escalations: int = 0
    model_routing_enabled: bool = False
    default_top_k: int = 5
    default_dense_weight: float = 0.70
    default_sparse_weight: float = 0.30

    model_config = ConfigDict(use_enum_values=True)


class FrozenVariables(BaseModel):
    """Parameters frozen across all five systems to ensure a controlled ablation."""
    # Repository Snapshots
    repositories: Dict[str, str] = Field(
        default={
            "pallets/flask": "3.0.3",
            "fastapi/fastapi": "0.111.0",
        },
        description="Pinned immutable repository commit tags",
    )

    # Base LLM Generation Constraints
    llm_provider: str = "ollama"
    llm_model_id: str = "gpt-4o-mini"
    llm_num_ctx: int = 12288
    llm_num_gpu: int = 999
    temperature: float = 0.1
    max_output_tokens: int = 2048
    random_seed: int = 42

    # Embedding Subsystem
    embedding_model_id: str = "BAAI/bge-small-en-v1.5"
    embedding_device: str = "cuda"
    embedding_dimension: int = 384

    # Sustainability & Pricing Parameters
    carbon_intensity_gco2_per_kwh: float = 233.0  # UK national grid 2024 average
    cpu_tdp_watts: float = 45.0
    gpu_tdp_watts: float = 60.0  # RTX 4050 Laptop TGP
    input_cost_per_1m_tokens_usd: float = 0.15
    output_cost_per_1m_tokens_usd: float = 0.60

    # Retrieval and data identity (master prompt Step 1g). Static: file hashes and names.
    retrieval_config_sha256: Optional[str] = None   # configs/retrieval.yaml (strategies, thresholds)
    inference_config_sha256: Optional[str] = None   # configs/inference.yaml (models, ctx, output limit)
    models_config_sha256: Optional[str] = None      # configs/models.yaml (routing ladder)
    vector_collection: Optional[str] = None
    benchmark_tasks_sha256: Optional[str] = None    # benchmark/data/meib_phase1_tasks.json
    benchmark_splits_sha256: Optional[str] = None   # benchmark/data/splits_v1.0.json
    retrieval_labels_sha256: Optional[str] = None   # benchmark/data/retrieval_labels_v1.json
    graph_build_report_sha256: Optional[str] = None  # experiments/results/graph_build/*/graph_build_wave1.json
    # Live: read from the running services when a manifest is frozen with live=True.
    collection_points: Optional[int] = None
    graph_nodes: Optional[int] = None
    graph_edges: Optional[int] = None

    # Experimental Repetitions
    trials_per_task: int = 3

    model_config = ConfigDict(use_enum_values=True)

    @classmethod
    def from_runtime(cls, live: bool = False) -> "FrozenVariables":
        """The values the pipelines will ACTUALLY use, read from the same sources they read.

        The class defaults above are historical (gpt-4o-mini, UK grid, 2 repos) and
        were never read by any pipeline, so a manifest built from them certified
        settings that did not run. Every manifest is now built from runtime values,
        and `runtime_mismatches()` refuses a manifest that differs from them.
        """
        from core.config import settings
        from core.inference import inference_config
        from sustainability.carbon.estimator import CarbonEstimator

        sus = settings.sustainability
        local = settings.model.default_provider == "ollama"
        ids = static_data_identity()
        if live:
            ids.update(live_data_identity())
        return cls(
            repositories=wave1_repository_pins(),
            llm_provider=settings.model.default_provider,
            llm_model_id=settings.model.default_model_id,
            llm_num_ctx=inference_config().num_ctx,
            llm_num_gpu=inference_config().num_gpu,
            temperature=settings.model.temperature,
            max_output_tokens=settings.model.max_tokens,
            random_seed=inference_config().seed,
            embedding_model_id=settings.vector_store.embedding_model,
            embedding_dimension=settings.vector_store.embedding_dimension,
            carbon_intensity_gco2_per_kwh=CarbonEstimator.from_settings().carbon_intensity,
            cpu_tdp_watts=sus.cpu_tdp_watts,
            gpu_tdp_watts=sus.gpu_tdp_watts,
            input_cost_per_1m_tokens_usd=0.0 if local else sus.default_input_cost_per_1m_tokens,
            output_cost_per_1m_tokens_usd=0.0 if local else sus.default_output_cost_per_1m_tokens,
            **ids,
        )


def wave1_repository_pins() -> Dict[str, str]:
    """repo name -> pinned commit for every wave-1 repository in datasets/registry.yaml."""
    import yaml

    from core.config import PROJECT_ROOT

    registry = yaml.safe_load((PROJECT_ROOT / "datasets" / "registry.yaml").read_text(encoding="utf-8"))
    entries = registry.get("repositories", []) if isinstance(registry, dict) else registry
    return {
        f"{e.get('owner', '')}/{e['name']}".lstrip("/"): e["selected_commit"]
        for e in entries
        if e.get("wave") == 1 and e.get("selected_commit")
    }


LIVE_FIELDS = ("collection_points", "graph_nodes", "graph_edges")


def _sha256_file(path: Path) -> Optional[str]:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def graph_build_report() -> Optional[Path]:
    """The wave-1 graph build report (exactly one expected)."""
    from core.config import PROJECT_ROOT

    found = sorted((PROJECT_ROOT / "experiments" / "results" / "graph_build").glob("*/graph_build_wave1.json"))
    if len(found) > 1:
        raise RuntimeError(f"several wave-1 graph build reports: {found}")
    return found[0] if found else None


def static_data_identity() -> Dict[str, Any]:
    """Hashes of the configs and data files a run depends on; no service is contacted."""
    from core.config import PROJECT_ROOT, settings

    data = PROJECT_ROOT / "benchmark" / "data"
    report = graph_build_report()
    return {
        "retrieval_config_sha256": _sha256_file(PROJECT_ROOT / "configs" / "retrieval.yaml"),
        "inference_config_sha256": _sha256_file(PROJECT_ROOT / "configs" / "inference.yaml"),
        "models_config_sha256": _sha256_file(PROJECT_ROOT / "configs" / "models.yaml"),
        "vector_collection": settings.vector_store.collection_name,
        "benchmark_tasks_sha256": _sha256_file(data / "meib_phase1_tasks.json"),
        "benchmark_splits_sha256": _sha256_file(data / "splits_v1.0.json"),
        "retrieval_labels_sha256": _sha256_file(data / "retrieval_labels_v1.json"),
        "graph_build_report_sha256": _sha256_file(report) if report else None,
    }


def live_data_identity() -> Dict[str, Any]:
    """Point count of the vector collection and node/edge counts of the live graph."""
    from core.config import settings
    from knowledge.graph.neo4j import Neo4jGraphStore
    from knowledge.vector.qdrant import QdrantVectorStore

    vs = QdrantVectorStore()
    gs = settings.graph_store
    graph = Neo4jGraphStore(uri=gs.uri, username=gs.username, password=gs.password)
    if not graph.is_available():
        raise RuntimeError("Neo4j is not reachable; the graph identity cannot be checked")
    return {"collection_points": vs.count(settings.vector_store.collection_name),
            "graph_nodes": graph.count_nodes(), "graph_edges": graph.count_edges()}


def runtime_mismatches(manifest: "ExperimentManifest", live: bool = False) -> List[Dict[str, Any]]:
    """Fields where the manifest differs from what the pipelines would actually run with.

    With live=True the running Qdrant collection and Neo4j graph are checked too, and the live
    graph must equal the graph build report (a graph changed after its build, even by 2 test
    nodes, is not the graph the report describes).
    """
    want = FrozenVariables.from_runtime(live=live).model_dump()
    have = manifest.frozen_variables.model_dump()
    skip = {"trials_per_task"} | (set() if live else set(LIVE_FIELDS))
    out = [{"field": k, "manifest": have.get(k), "runtime": v}
           for k, v in want.items() if k not in skip and have.get(k) != v]
    if live:
        report = graph_build_report()
        if report is None:
            out.append({"field": "graph_build_report", "manifest": None, "runtime": "missing"})
        else:
            rb = json.loads(report.read_text(encoding="utf-8"))["results"]["read_back"]
            if (rb["nodes"], rb["edges"]) != (want["graph_nodes"], want["graph_edges"]):
                out.append({"field": "graph_vs_build_report",
                            "manifest": {"nodes": rb["nodes"], "edges": rb["edges"]},
                            "runtime": {"nodes": want["graph_nodes"], "edges": want["graph_edges"]}})
    return out


class OKFIdentity(BaseModel):
    """What System E+OKF navigates, frozen with the manifest (WORK_PLAN C45).

    The bundle is identified by the hash of its concept files (index.md / log.md are derived),
    the navigator by its model tag and Ollama digest. A run refuses to start when the bundle
    on disk or the pulled model no longer matches (``okf_mismatches``).
    """
    bundle: str
    bundle_sha256: str
    concept_count: int
    navigator_model: str
    navigator_model_digest: Optional[str] = None  # read from Ollama when frozen with live=True
    # Seeds come from the bundle files only (lexical), so they depend on nothing outside the
    # hashed bundle; the app's semantic seeds use the eih_okf Qdrant projection, which is not
    # part of this identity.
    seed_search: str = "lexical"
    max_depth: int = 3
    max_concepts: int = 8
    max_open: int = 4
    seed_k: int = 3
    max_concept_chars: int = 2500
    # RQ9 harness (WORK_PLAN C51, ASK_ME Q2 = (a)). Unset/default on manifests frozen before C51, and
    # then left out of the hash (OKF_HASH_DEFAULTS), so those manifests keep their hash.
    # arm: which research bundle this manifest freezes; both arms share system_e_okf.
    arm: Optional[Literal["producer_only", "enriched"]] = None
    # False = the navigation-off control: the same bundle text, chosen by lexical search only, without
    # the index -> concept -> link walk (OKFNavigator.search_only, docs/okf.md §2f).
    navigation: bool = True
    # Enriched arm only: the producer-only bundle it was derived from, and how many concepts differ.
    producer_bundle_sha256: Optional[str] = None
    enriched_concept_count: Optional[int] = None
    # Navigation-off control only (C51): k per unit "task_id|trial_index", read at freeze time from the
    # navigated run of the same arm (its trial records' okf_k), and where it came from (run, manifest
    # hash, sha256 of its results.jsonl). The control uses exactly that k; without it an RQ9 control
    # refuses to run. Unset (None) = the documented fallback (max_concepts), never used for RQ9.
    matched_k: Optional[Dict[str, int]] = None
    matched_k_source: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(use_enum_values=True)

    def budget(self):
        from knowledge.okf.navigator import NavBudget

        return NavBudget(max_depth=self.max_depth, max_concepts=self.max_concepts, max_open=self.max_open,
                         seed_k=self.seed_k, max_concept_chars=self.max_concept_chars)


def okf_bundle_root(bundle: str) -> Path:
    from core.config import settings

    return Path(settings.okf.root) / bundle


def okf_identity(bundle: str, live: bool = False, navigator_model: Optional[str] = None) -> OKFIdentity:
    """Identity of `bundle` as it is on disk now; the navigator digest only with live=True.

    The research navigator defaults to the fixed answering model (configs/inference.yaml):
    Systems A-E use one model (C2), and on this 6 GB GPU a second model would be swapped in
    and out of VRAM on every task.
    """
    from core.inference import inference_config
    from knowledge.okf.bundle import OKFBundle

    b = OKFBundle(okf_bundle_root(bundle))
    model = navigator_model or inference_config().fixed_model
    digest = None
    if live:
        from generation.providers.factory import build_provider

        digest = build_provider("ollama").model_digest(model)
        if not digest:
            raise RuntimeError(f"navigator model '{model}' is not pulled in Ollama; its digest cannot be recorded")
    return OKFIdentity(bundle=bundle, bundle_sha256=b.content_hash(), concept_count=len(b.concepts),
                       navigator_model=model, navigator_model_digest=digest)


def okf_mismatches(manifest: "ExperimentManifest", live_digest: Optional[str] = None) -> List[Dict[str, Any]]:
    """Where System E+OKF's frozen identity differs from the bundle on disk / the pulled model."""
    ident = manifest.okf
    if ident is None:
        return [{"field": "okf", "manifest": None, "runtime": "System E+OKF needs a manifest frozen with an OKF bundle"}]
    now = okf_identity(ident.bundle, navigator_model=ident.navigator_model)
    out = [{"field": f"okf.{k}", "manifest": getattr(ident, k), "runtime": getattr(now, k)}
           for k in ("bundle_sha256", "concept_count") if getattr(ident, k) != getattr(now, k)]
    if live_digest is not None and live_digest != ident.navigator_model_digest:
        out.append({"field": "okf.navigator_model_digest", "manifest": ident.navigator_model_digest,
                    "runtime": live_digest})
    return out


# ---------------------------------------------------------------------- RQ9 harness (C51)

# Fields added to OKFIdentity by C51, with the value that means "not set". At that value they are
# left out of compute_hash(), so E+OKF manifests frozen before C51 keep their hash.
OKF_HASH_DEFAULTS: Dict[str, Any] = {"arm": None, "navigation": True, "producer_bundle_sha256": None,
                                     "enriched_concept_count": None, "matched_k": None, "matched_k_source": None}
# OKF identity fields the control's navigated run must share with it (everything but the navigation flag).
_SAME_AS_NAVIGATED = ("arm", "bundle", "bundle_sha256", "concept_count", "navigator_model", "seed_search",
                      "max_depth", "max_concepts", "max_open", "seed_k", "max_concept_chars")


def k_unit(task_id: str, trial_index: int) -> str:
    return f"{task_id}|{int(trial_index)}"


def _project_ref(p: Path) -> str:
    from core.config import PROJECT_ROOT

    try:
        return p.resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
    except ValueError:
        return str(p.resolve())


def _resolve_ref(ref: str) -> Path:
    from core.config import PROJECT_ROOT

    p = Path(ref)
    return p if p.is_absolute() else PROJECT_ROOT / p


def matched_k_from_run(run_dir: Path, control: OKFIdentity) -> Tuple[Dict[str, int], Dict[str, Any]]:
    """k per (task, trial) from a finished navigated run of the same arm (job-queue run directory).

    Refuses (ValueError) unless run.json's frozen OKF identity is the control's with navigation on
    (same arm, bundle hash, budget, navigator), and every planned system_e_okf unit finished "ok" with a
    recorded k (``okf_k``; ``okf_navigation_concepts`` in records written before it existed). Returns the
    k map and its source, including the sha256 of results.jsonl so the run can check it is unchanged.
    """
    run_json, results, plan = run_dir / "run.json", run_dir / "results.jsonl", run_dir / "plan.jsonl"
    for f in (run_json, results, plan):
        if not f.is_file():
            raise ValueError(f"navigated run records missing: {f}")
    cfg = json.loads(run_json.read_text(encoding="utf-8")).get("config", {})
    nav = cfg.get("okf")
    if not nav:
        raise ValueError(f"{run_dir.name} is not a System E+OKF run (no okf identity in run.json)")
    if nav.get("navigation", True) is not True:
        raise ValueError(f"{run_dir.name} is itself a navigation-off run; k must come from a navigated run")
    want = control.model_dump()
    diff = [k for k in _SAME_AS_NAVIGATED if nav.get(k) != want.get(k)]
    if diff:
        raise ValueError(f"{run_dir.name} froze another OKF identity (differs in {diff}); "
                         "k must come from the navigated run of the same arm and bundle")
    units = [json.loads(l) for l in plan.read_text(encoding="utf-8").splitlines() if l.strip()]
    units = [u for u in units if u["system_id"] == SystemID.SYSTEM_E_OKF.value]
    latest: Dict[str, Dict[str, Any]] = {}
    for line in results.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            latest[row["unit_id"]] = row
    k_map: Dict[str, int] = {}
    missing: List[str] = []
    for u in units:
        row = latest.get(u["unit_id"])
        res = (row or {}).get("result") or {}
        k = res.get("okf_k", res.get("okf_navigation_concepts"))
        if not row or row.get("status") != "ok" or not isinstance(k, int):
            missing.append(u["unit_id"])
            continue
        k_map[k_unit(u["task_id"], u["trial_index"])] = k
    if not units:
        raise ValueError(f"{run_dir.name} planned no system_e_okf unit")
    if missing:
        raise ValueError(f"navigated run {run_dir.name} has no finished k for {len(missing)} unit(s): {missing[:5]}")
    source = {"run_id": run_dir.name, "run_dir": _project_ref(run_dir), "manifest_hash": cfg.get("manifest_hash"),
              "split": cfg.get("split"), "units": len(k_map),
              "results_sha256": hashlib.sha256(results.read_bytes()).hexdigest()}
    return k_map, source


def matched_k_problems(ident: OKFIdentity) -> List[str]:
    """Why an RQ9 navigation-off control cannot run: k missing, or its source records changed or gone."""
    if ident.navigation or ident.arm is None:
        return []
    if not ident.matched_k or not ident.matched_k_source:
        return ["RQ9 navigation-off control has no matched k (freeze it with --navigated-run from the "
                "navigated run of the same arm; the max_concepts fallback is not used for RQ9)"]
    results = _resolve_ref(ident.matched_k_source["run_dir"]) / "results.jsonl"
    if not results.is_file():
        return [f"navigated trial records missing: {results}"]
    if hashlib.sha256(results.read_bytes()).hexdigest() != ident.matched_k_source["results_sha256"]:
        return [f"navigated trial records changed since the control was frozen: {results}"]
    return []
# What `okf_produce produce --source code-only` writes (C50, ASK_ME Q4 = (b)): wave-1 code only.
CODE_ONLY_TOP_DIRS = ("repositories", "code")
ENRICHMENT_ACTOR_PREFIX = "eih_enrichment/"


def code_only_problems(bundle_root: Path) -> List[str]:
    """Why the bundle at `bundle_root` is not a code-only research bundle ([] if it is)."""
    from knowledge.okf.bundle import OKFBundle

    if not bundle_root.is_dir():
        return [f"bundle not found: {bundle_root}"]
    ids = list(OKFBundle(bundle_root).concepts)
    if not ids:
        return [f"bundle has no concepts: {bundle_root}"]
    bad = sorted(c for c in ids if c.split("/", 1)[0] not in CODE_ONLY_TOP_DIRS)
    if bad:
        return [f"{len(bad)} concept(s) outside {'/, '.join(CODE_ONLY_TOP_DIRS)}/ (not code-only, C50): "
                + ", ".join(bad[:5]) + (" ..." if len(bad) > 5 else "")]
    return []


def enrichment_derivation(producer_root: Path, enriched_root: Path) -> Tuple[List[str], List[str]]:
    """Check that the enriched bundle is the producer-only bundle plus approved enrichment only.

    Returns (problems, enriched concept ids). Same concept ids in both; every concept whose file
    differs must have been written by the enrichment agent (``generated.by: eih_enrichment/...``) and
    approved by a person (``verified`` by ``human:...``). An approval with reviewer edits makes the
    reviewer the author (``generated.by: human:...``), which the research bundle does not allow
    (ASK_ME Q5: approve or reject only), so it is a problem too.
    """
    from knowledge.okf.bundle import OKFBundle
    from knowledge.okf.document import normalize_verified

    p, e = OKFBundle(producer_root), OKFBundle(enriched_root)
    problems: List[str] = []
    missing, extra = sorted(set(p.concepts) - set(e.concepts)), sorted(set(e.concepts) - set(p.concepts))
    if missing:
        problems.append(f"{len(missing)} producer concept(s) missing from the enriched bundle: {missing[:5]}")
    if extra:
        problems.append(f"{len(extra)} concept(s) not in the producer bundle: {extra[:5]}")
    enriched: List[str] = []
    for cid in sorted(set(p.concepts) & set(e.concepts)):
        if p.concepts[cid].path.read_bytes() == e.concepts[cid].path.read_bytes():
            continue
        doc = e.concepts[cid].doc
        by = doc.generated_by or ""
        approvers = [str(v.get("by", "")) for v in normalize_verified(doc.frontmatter)]
        if by.startswith("human:"):
            problems.append(f"{cid}: edited by a reviewer ({by}); research enrichment is approve/reject only (Q5)")
        elif not by.startswith(ENRICHMENT_ACTOR_PREFIX):
            problems.append(f"{cid}: changed, but not by the enrichment agent (generated.by={by or None})")
        elif not any(a.startswith("human:") for a in approvers):
            problems.append(f"{cid}: enrichment not approved by a person (no human verified entry)")
        else:
            enriched.append(cid)
    if not problems and not enriched:
        problems.append("no concept differs from the producer-only bundle: nothing is enriched")
    return problems, enriched


class ExperimentManifest(BaseModel):
    """
    Self-describing experiment manifest for Phase-2 M5.
    """
    manifest_version: str = "1.0"
    # v1.1 (2026-10-05): 16 dev/val tasks corrected against the pinned source, approved by
    # Avaneesh (4 answers/questions, 12 cited-evidence locations); split assignment unchanged.
    benchmark_version: str = "v1.1-phase1-60"
    created_at: str = "2026-08-20T00:00:00Z"
    frozen_variables: FrozenVariables = Field(default_factory=FrozenVariables)
    systems: Dict[str, SystemConfig] = Field(default_factory=dict)
    hardware_specification: Dict[str, str] = Field(
        default={
            "cpu": "Intel Core x86_64",
            "gpu": "NVIDIA GeForce RTX 4050 Laptop GPU (6 GB VRAM)",
            "cuda_version": "12.4",
            "os": "Windows 11",
        }
    )

    # Only set when the manifest includes System E+OKF (create_default(okf_bundle=...)).
    okf: Optional[OKFIdentity] = None

    model_config = ConfigDict(use_enum_values=True)

    @classmethod
    def create_default(cls, live: bool = False, okf_bundle: Optional[str] = None) -> "ExperimentManifest":
        """Factory: build default M5 manifest with the 5 standard systems.

        With `okf_bundle`, System E+OKF is added together with the bundle's frozen identity.
        Without it the manifest (and its hash) is exactly what it was before E+OKF existed.
        """
        systems = {
            SystemID.BASELINE_A.value: SystemConfig(
                system_id=SystemID.BASELINE_A,
                system_name="Baseline A: LLM-Only",
                description="Zero-retrieval baseline. Prompt directly sent to LLM without external evidence.",
                task_classifier_enabled=False,
                retrieval_mode="none",
                graph_context_enabled=False,
                quality_gate_enabled=False,
                escalation_enabled=False,
                max_escalations=0,
            ),
            SystemID.BASELINE_B.value: SystemConfig(
                system_id=SystemID.BASELINE_B,
                system_name="Baseline B: Fixed Hybrid RAG",
                description="Phase-1 Fixed Hybrid RAG. Fixed dense (0.7) + BM25 (0.3) retrieval with top_k=5.",
                task_classifier_enabled=False,
                retrieval_mode="fixed_hybrid",
                graph_context_enabled=False,
                quality_gate_enabled=False,
                escalation_enabled=False,
                max_escalations=0,
                default_top_k=5,
                default_dense_weight=0.70,
                default_sparse_weight=0.30,
            ),
            SystemID.SYSTEM_C.value: SystemConfig(
                system_id=SystemID.SYSTEM_C,
                system_name="System C: Task-Aware Adaptive RAG",
                description="M1 Task Intelligence dynamically selects M3 retrieval policy. No graph or quality gate.",
                task_classifier_enabled=True,
                retrieval_mode="adaptive",
                graph_context_enabled=False,
                quality_gate_enabled=False,
                escalation_enabled=False,
                max_escalations=0,
            ),
            SystemID.SYSTEM_D.value: SystemConfig(
                system_id=SystemID.SYSTEM_D,
                system_name="System D: Task-Aware + Knowledge Graph RAG",
                description="M1 Task Intelligence + M3 Adaptive Retrieval + M2 AST Knowledge Graph. No quality gate.",
                task_classifier_enabled=True,
                retrieval_mode="adaptive",
                graph_context_enabled=True,
                quality_gate_enabled=False,
                escalation_enabled=False,
                max_escalations=0,
            ),
            SystemID.SYSTEM_E.value: SystemConfig(
                system_id=SystemID.SYSTEM_E,
                system_name="System E: Full Proposed System",
                description="M1 Task Intelligence + M2 Graph + M3 Adaptive + M4 Quality Gate & Bounded Escalation.",
                task_classifier_enabled=True,
                retrieval_mode="adaptive",
                graph_context_enabled=True,
                quality_gate_enabled=True,
                escalation_enabled=True,
                max_escalations=3,
            ),
        }
        systems[SystemID.SYSTEM_E_ROUTED.value] = systems[SystemID.SYSTEM_E.value].model_copy(update={
            "system_id": SystemID.SYSTEM_E_ROUTED,
            "system_name": "System E + model routing (RQ4)",
            "description": "System E with task-aware model routing over the local ladder "
                           "(small 1.5B, medium 3B, large 7B; escalation climbs the ladder).",
            "model_routing_enabled": True,
        })
        okf = None
        if okf_bundle:
            okf = okf_identity(okf_bundle, live=live)
            systems[SystemID.SYSTEM_E_OKF.value] = systems[SystemID.SYSTEM_E.value].model_copy(update={
                "system_id": SystemID.SYSTEM_E_OKF,
                "system_name": "System E + OKF navigation",
                "description": "System E with an OKF knowledge brief (navigated index.md -> concept -> link) "
                               "prepended to the retrieved evidence.",
            })
        return cls(systems=systems, frozen_variables=FrozenVariables.from_runtime(live=live), okf=okf)

    @classmethod
    def create_okf_research(cls, arm: str, bundle: Optional[str] = None, *, navigation: bool = True,
                            producer_bundle: Optional[str] = None, live: bool = False,
                            navigated_run: Optional[Path] = None) -> "ExperimentManifest":
        """RQ9 manifest (WORK_PLAN C51, ASK_ME Q2 = (a)): System E+OKF over one code-only research bundle.

        arm="producer_only": `bundle` (default settings.okf.research_bundle, eih_research) as the
        producer wrote it. arm="enriched": `bundle` (required, its own directory) must be the
        producer-only bundle `producer_bundle` (default eih_research) plus approved, unedited
        enrichment only; the producer bundle's hash is recorded with it. Both arms share the system id
        system_e_okf; each manifest stores its own okf.bundle_sha256. navigation=False freezes the
        navigation-off control over the same bundle (docs/okf.md §2f). Systems A-E are the same as
        in create_default(). The control (navigation=False) needs `navigated_run`, the finished job-queue run
        of the same arm with navigation on: it takes k per task and trial from that run's trial records
        (matched concept count) and refuses to freeze without them, so navigated runs come first.
        """
        from core.config import settings

        if arm not in ("producer_only", "enriched"):
            raise ValueError(f"unknown RQ9 arm {arm!r}; use producer_only or enriched")
        research = settings.okf.research_bundle
        if arm == "producer_only":
            bundle = bundle or research
        elif not bundle:
            raise ValueError("the enriched arm needs its own bundle directory (e.g. eih_research_enriched)")
        problems = code_only_problems(okf_bundle_root(bundle))
        extra: Dict[str, Any] = {"arm": arm, "navigation": navigation}
        if arm == "enriched":
            producer_bundle = producer_bundle or research
            if producer_bundle == bundle:
                raise ValueError("the enriched bundle must be a different directory from the producer-only one, "
                                 "so both stay on disk at their frozen hashes")
            problems += [f"producer bundle: {p}" for p in code_only_problems(okf_bundle_root(producer_bundle))]
            if not problems:
                derivation, enriched = enrichment_derivation(okf_bundle_root(producer_bundle), okf_bundle_root(bundle))
                problems += derivation
                extra["producer_bundle_sha256"] = okf_identity(producer_bundle).bundle_sha256
                extra["enriched_concept_count"] = len(enriched)
        if problems:
            raise ValueError(f"cannot freeze RQ9 {arm} manifest over '{bundle}': " + "; ".join(problems))
        if not navigation and navigated_run is None:
            raise ValueError("the navigation-off control needs --navigated-run: the finished navigated run of the "
                             "same arm (k per task and trial comes from its trial records)")
        m = cls.create_default(live=live, okf_bundle=bundle)
        m.okf = m.okf.model_copy(update=extra)
        if not navigation:
            k_map, source = matched_k_from_run(Path(navigated_run), m.okf)
            m.okf = m.okf.model_copy(update={"matched_k": k_map, "matched_k_source": source})
        sid = SystemID.SYSTEM_E_OKF.value
        label = "producer-only" if arm == "producer_only" else "enriched"
        if navigation:
            name = f"System E + OKF navigation ({label} research bundle)"
            desc = m.systems[sid].description
        else:
            name = f"System E + OKF, navigation off (control; {label} research bundle)"
            desc = ("System E with an OKF knowledge brief of the top-k lexical-search concepts of the same bundle, "
                    "k = the navigated run's concept count for the same task and trial (no index.md, no model "
                    "choice, no link following), prepended to the retrieved evidence.")
        m.systems[sid] = m.systems[sid].model_copy(update={"system_name": name, "description": desc})
        return m

    def compute_hash(self) -> str:
        """Compute SHA-256 fingerprint of the manifest configuration.

        `okf` is left out while it is unset, so manifests without System E+OKF keep the hash
        they had before the field existed. The RQ9 fields of `okf` (C51) are left out at their
        unset value for the same reason (OKF_HASH_DEFAULTS).
        """
        data = self.model_dump()
        if data.get("okf") is None:
            data.pop("okf", None)
        else:
            for k, unset in OKF_HASH_DEFAULTS.items():
                if data["okf"].get(k, unset) == unset:
                    data["okf"].pop(k, None)
        serialized = json.dumps(data, sort_keys=True)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]
