"""Thermally gated 5-concept enrichment dry run (C50 before/after). Run from the repo root.

    python -m scripts.okf_dryrun_thermal <label> <out_dir> [--bundle eih] [--concepts-file F]
        (from the repo root; C50, C50a). Default: the 5 concepts of run 54d2c1ab2c4b on the `eih` bundle.
        --concepts-file: a JSON file with a "concept_ids" list (e.g. one written by scripts.okf_dryrun_sample).

* nvidia-smi logs temperature/utilisation/thermal-slowdown every 5 s to <out_dir>/gpu_temp_<label>.csv.
* Concepts run one at a time (OKFEnricher.run(concept_ids=[cid], dry_run=True)), in the order of run
  54d2c1ab2c4b. Before each concept, and after any concept whose peak exceeded 85 C, pause until the GPU is <= 65 C (logged).
  If a concept's peak exceeded 90 C, cool to 65 C and repeat it once (CLAUDE.md rule; both kept).
* No NVML energy meter: temperature polling runs alongside, so energy would be observer-affected.
* The provider is wrapped to keep each call's raw text (draft / cite) for citation-width analysis.
"""
import csv
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

CONCEPTS = [
    "code/fastapi/_.github/actions/comment-docs-preview-in-pr/app/main.py",
    "code/fastapi/_.github/actions/notify-translations/app/main.py",
    "code/fastapi/_.github/actions/people/app/main.py",
    "code/fastapi/fastapi/_compat.py",
    "code/fastapi/fastapi/applications.py",
]
PAUSE_ABOVE, RESUME_AT, REPEAT_ABOVE = 85.0, 65.0, 90.0
FIELDS = ("timestamp,temperature.gpu,utilization.gpu,clocks_event_reasons.hw_thermal_slowdown,"
          "clocks_event_reasons.sw_thermal_slowdown")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def temp_now() -> float:
    out = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, check=True).stdout.strip()
    return float(out.splitlines()[0])


def csv_rows(path: Path):
    rows = []
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        for r in csv.reader(f):
            if len(r) < 5 or r[0].startswith("timestamp"):
                continue
            try:
                rows.append({"ts": datetime.strptime(r[0].strip(), "%Y/%m/%d %H:%M:%S.%f"),
                             "temp": float(r[1]), "util": r[2].strip(), "hw": r[3].strip(), "sw": r[4].strip()})
            except ValueError:
                continue
    return rows


class Recorder:
    def __init__(self, llm):
        self.llm, self.calls = llm, []

    def __getattr__(self, k):
        return getattr(self.llm, k)

    def generate(self, req):
        try:
            resp = self.llm.generate(req)
        except Exception as exc:  # noqa: BLE001
            self.calls.append({"system": req.system_prompt[:40], "error": str(exc)})
            raise
        self.calls.append({"system": req.system_prompt[:40], "text": resp.text,
                           "input_tokens": resp.input_tokens, "output_tokens": resp.output_tokens,
                           "context_check": (resp.extra or {}).get("context_check")})
        return resp


def _code_state():
    head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "knowledge/okf", "generation", "configs"],
                           capture_output=True, text=True).stdout.strip().splitlines()
    return {"git_head": head, "uncommitted_in_okf_generation_configs": dirty}


def main():
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("label")
    ap.add_argument("out")
    ap.add_argument("--bundle", default="eih")
    ap.add_argument("--concepts-file", default=None)
    a = ap.parse_args()
    label, out = a.label, Path(a.out)
    concepts = CONCEPTS
    if a.concepts_file:
        concepts = json.loads(Path(a.concepts_file).read_text(encoding="utf-8"))["concept_ids"]
    out.mkdir(parents=True, exist_ok=True)
    code = _code_state()
    from core.config import PROJECT_ROOT, settings
    from generation.providers.factory import build_provider
    from knowledge.okf.bundle import OKFBundle
    from knowledge.okf.collaboration import KnowledgeWorkspace
    from knowledge.okf.enrichment import OKFEnricher, pinned_sources

    temp_csv = out / f"gpu_temp_{label}.csv"
    logger = subprocess.Popen(["nvidia-smi", f"--query-gpu={FIELDS}", "--format=csv", "-l", "5"],
                              stdout=open(temp_csv, "w", encoding="utf-8"), stderr=subprocess.DEVNULL)
    events, results = [], []
    try:
        time.sleep(6)
        ws = KnowledgeWorkspace(OKFBundle(settings.okf.root / a.bundle), settings.okf.state_dir, a.bundle)
        sources = pinned_sources(PROJECT_ROOT / "datasets" / "registry.yaml", PROJECT_ROOT / ".corpus_cache", 1,
                                 PROJECT_ROOT)
        rec = Recorder(build_provider())
        enricher = OKFEnricher(ws, rec, sources, project_root=PROJECT_ROOT, meter_factory=None,
                               machine_id=settings.machine_id)
        queue = [(c, 0) for c in concepts]
        while queue:
            cid, attempt = queue.pop(0)
            t = temp_now()
            if t > PAUSE_ABOVE:
                p0 = time.time()
                events.append({"event": "pause", "at": now(), "before": cid, "temp_c": t})
                while temp_now() > RESUME_AT:
                    time.sleep(10)
                events.append({"event": "resume", "at": now(), "temp_c": temp_now(),
                               "paused_s": round(time.time() - p0, 1)})
            start_local = datetime.now()
            n_calls = len(rec.calls)
            run = enricher.run(concept_ids=[cid], dry_run=True)
            time.sleep(5.5)  # let the logger record the end of the concept
            end_local = datetime.now()
            win = [r for r in csv_rows(temp_csv) if start_local <= r["ts"] <= end_local]
            peak = max((r["temp"] for r in win), default=None)
            slow = sorted({k for r in win for k in ("hw", "sw") if r[k] == "Active"})
            d = run.to_dict()
            results.append({"concept_id": cid, "attempt": attempt, "run_id": run.run_id,
                            "started": start_local.isoformat(timespec="seconds"),
                            "ended": end_local.isoformat(timespec="seconds"),
                            "peak_temp_c": peak, "thermal_slowdown": slow, "samples": len(win),
                            "run": d, "calls": rec.calls[n_calls:]})
            print(json.dumps({"concept": cid, "attempt": attempt, "summary": d["summary"], "peak_c": peak,
                              "slowdown": slow, "model_digest": d["model_digest"]}), flush=True)
            if peak is not None and peak > PAUSE_ABOVE and queue:
                p0 = time.time()
                events.append({"event": "pause", "at": now(), "after": cid, "peak_c": peak, "temp_c": temp_now()})
                while temp_now() > RESUME_AT:
                    time.sleep(10)
                events.append({"event": "resume", "at": now(), "temp_c": temp_now(),
                               "paused_s": round(time.time() - p0, 1)})
            if peak is not None and peak > REPEAT_ABOVE and attempt == 0:
                events.append({"event": "repeat_scheduled", "at": now(), "concept": cid, "peak_c": peak})
                queue.insert(0, (cid, 1))
                p0 = time.time()
                while temp_now() > RESUME_AT:
                    time.sleep(10)
                events.append({"event": "cooled_for_repeat", "at": now(), "paused_s": round(time.time() - p0, 1)})
    finally:
        time.sleep(6)
        logger.terminate()
    allrows = csv_rows(temp_csv)
    summary = {"label": label, "bundle": a.bundle, "concepts_file": a.concepts_file, "code": code,
               "finished": now(), "concepts": results, "events": events,
               "gpu_log": temp_csv.name, "gpu_samples": len(allrows),
               "gpu_peak_c": max((r["temp"] for r in allrows), default=None),
               "gpu_samples_above_85c": sum(r["temp"] > 85 for r in allrows),
               "thermal_slowdown_samples": sum(r["hw"] == "Active" or r["sw"] == "Active" for r in allrows),
               "pause_above_c": PAUSE_ABOVE, "resume_at_c": RESUME_AT, "repeat_above_c": REPEAT_ABOVE}
    (out / f"dryrun_{label}.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False, default=str),
                                             encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("gpu_samples", "gpu_peak_c", "gpu_samples_above_85c",
                                              "thermal_slowdown_samples", "events")}, indent=2))


if __name__ == "__main__":
    main()
