"""Capture the exact prompts Systems A-E and E_routed send for one dev task (WORK_PLAN C45).

Hermetic: retrieval is replaced by a fixed stub, the model by a recording fake (unit-test
harness only; its output is never a result). Pipelines, classifier, gate, escalation and
prompt building are the real code. Used by test_system_e_okf.py, and run as a script on the
commit *before* System E+OKF to produce the committed fixture:

    python tests/test_experiments/prompt_capture.py --out tests/test_experiments/fixtures/prompts_before_c45.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SYSTEMS = ["baseline_a", "baseline_b", "system_c", "system_d", "system_e", "system_e_routed"]
STUB_CHUNKS = [
    ("stub-1", "def dispatch_request(self):\n    rule = request.url_rule\n    return self.view_functions[rule.endpoint]()",
     "src/flask/app.py", 1400, 1420),
    ("stub-2", "class Map:\n    def bind(self, server_name):\n        return MapAdapter(self, server_name)",
     "src/werkzeug/routing/map.py", 80, 95),
]


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def first_dev_task():
    """The first dev task by id (dev split only; the held-out test split is never read for tasks)."""
    from benchmark.dataset import BenchmarkDataset
    from experiments.m5.splits import BENCHMARK_TASKS_PATH, load_or_create_splits

    dev = sorted(load_or_create_splits()["splits"]["dev"])
    tasks = {t.task_id: t for t in BenchmarkDataset.load_from_json(BENCHMARK_TASKS_PATH).tasks}
    return tasks[dev[0]]


def install_stubs(monkeypatch=None):
    """Replace the network-touching retrieval calls with a fixed result.

    With pytest's `monkeypatch` they are restored after the test; otherwise call the returned
    function to restore them (capture() does). They must never leak into other tests.
    """
    from knowledge.schemas.tasks import RetrievalResult, RetrievedChunk
    from retrieval.adaptive import AdaptiveRetrievalPipeline
    from retrieval.hybrid import HybridRetriever

    def result(task_id: str, strategy: str) -> RetrievalResult:
        chunks = [RetrievedChunk(chunk_id=cid, content=text, score=0.9 - i * 0.1, repository="pallets/flask",
                                 source_path=path, metadata={"start_line": a, "end_line": b})
                  for i, (cid, text, path, a, b) in enumerate(STUB_CHUNKS)]
        return RetrievalResult(task_id=task_id, strategy_used=strategy, chunks=chunks, total_retrieved=len(chunks),
                               retrieval_latency_ms=1.0, metadata={"executed_strategy": strategy})

    def adaptive_retrieve(self, query, classification, experiment_mode=None, override_strategy_name=None,
                          task_id="adhoc", override_strategy=None):
        name = (override_strategy.strategy_name if override_strategy is not None
                else override_strategy_name or "hybrid")
        return result(task_id, name)

    def hybrid_retrieve(self, query, strategy, classification=None, task_id="adhoc"):
        return result(task_id, strategy.strategy_name)

    if monkeypatch is not None:
        monkeypatch.setattr(AdaptiveRetrievalPipeline, "retrieve", adaptive_retrieve)
        monkeypatch.setattr(HybridRetriever, "retrieve", hybrid_retrieve)
        return lambda: None
    originals = (AdaptiveRetrievalPipeline.retrieve, HybridRetriever.retrieve)
    AdaptiveRetrievalPipeline.retrieve, HybridRetriever.retrieve = adaptive_retrieve, hybrid_retrieve

    def restore():
        AdaptiveRetrievalPipeline.retrieve, HybridRetriever.retrieve = originals
    return restore


def recording_llm():
    from generation.base import BaseLLMProvider, GenerationRequest, GenerationResponse

    class RecordingLLM(BaseLLMProvider):
        def __init__(self):
            self.requests: List[GenerationRequest] = []

        @property
        def provider_name(self) -> str:
            return "recording_fake"

        def is_available(self) -> bool:
            return True

        def generate(self, request: GenerationRequest) -> GenerationResponse:
            self.requests.append(request)
            if (request.system_prompt or "").startswith("You navigate"):
                text = '{"open": [], "enough": true}'
            else:
                text = "SUPPORTED BY EVIDENCE: dispatch_request looks up the view function `src/flask/app.py:L1400-L1420`."
            return GenerationResponse(text=text, model_id=request.model_id, input_tokens=100, output_tokens=20,
                                      latency_ms=1.0, finish_reason="stop")

    return RecordingLLM()


def request_record(r) -> Dict[str, Any]:
    return {"model_id": r.model_id, "system_prompt_sha256": _sha(r.system_prompt or ""),
            "prompt_sha256": _sha(r.prompt or ""), "prompt_chars": len(r.prompt or ""),
            "messages_sha256": _sha(json.dumps(r.messages, sort_keys=True)) if r.messages is not None else None,
            "max_tokens": r.max_tokens, "temperature": r.temperature}


def capture(systems=SYSTEMS, monkeypatch=None) -> Dict[str, Any]:
    """{system: [request records]} for the first dev task, plus the default manifest hash."""
    from experiments.m5.manifest import ExperimentManifest
    from experiments.m5.runner import M5BenchmarkRunner
    from knowledge.schemas.tasks import EngTaskRequest

    restore = install_stubs(monkeypatch)
    try:
        return _capture(systems)
    finally:
        restore()


def _capture(systems) -> Dict[str, Any]:
    from experiments.m5.manifest import ExperimentManifest
    from experiments.m5.runner import M5BenchmarkRunner
    from knowledge.schemas.tasks import EngTaskRequest

    task = first_dev_task()
    out: Dict[str, Any] = {"task_id": task.task_id, "systems": {}}
    for sid in systems:
        llm = recording_llm()
        r = M5BenchmarkRunner(llm_provider=llm, raw_output_dir=Path(_tmp()) / "raw",
                                        processed_output_dir=Path(_tmp()) / "processed")
        r._graph_store = object()  # never contacted: retrieval is stubbed
        req = EngTaskRequest(task_id=task.task_id, query=task.query, repository=task.repository)
        clf = None if sid in ("baseline_a", "baseline_b") else r._classifier.classify(req)
        r._dispatch(sid, req, clf, llm)
        out["systems"][sid] = [request_record(q) for q in llm.requests]
    out["default_manifest_hash"] = ExperimentManifest.create_default().compute_hash()
    return out


def _tmp() -> str:
    import tempfile

    return tempfile.mkdtemp(prefix="eih-prompt-capture-")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    import subprocess

    data = capture()
    data["captured_at_commit"] = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                                                text=True).stdout.strip()
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {args.out}: {sum(len(v) for v in data['systems'].values())} requests, task {data['task_id']}")
