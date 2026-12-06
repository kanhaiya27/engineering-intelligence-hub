"""
Project mode: top retrieval scores of hand-written on-topic and off-topic messages (no model call), used to
choose ``app.projects.scope_min_score``. No benchmark or test-split question is used.

  python -m scripts.project_scope_probe [--project-path PATH ...]

Runs in-process on the embedded store (stop the API first). Indexes a temp copy of the fixture project.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")

from core.config import PROJECT_ROOT  # noqa: E402
from project_mode import chat as pchat  # noqa: E402
from project_mode.manager import ProjectManager  # noqa: E402

ON = {
    "eih": ["How does Project mode decide which files to index?", "How does the chat gate detect small talk?",
            "How is the module map built?", "How are answers streamed to the browser?",
            "How does the indexer avoid re-embedding unchanged files?"],
    "fixture": ["How does login work?", "How are passwords hashed?", "How does registration work?",
                "What does the web client do?", "How long does a session last?"],
}
OFF = ["how to make gajar ka halwa", "who won the cricket world cup in 2011", "what is the weather in Dehradun today",
       "write a poem about the sea", "how can I lose weight quickly", "recommend a good movie for tonight"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(PROJECT_ROOT / "docs" / "app_measurements" / "2026-12-07_project_chat" / "scope_probe.json"))
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="eih_probe_"))
    fixture = tmp / "sample_project"
    shutil.copytree(PROJECT_ROOT / "tests" / "fixtures" / "project_mode" / "sample_project", fixture)
    mgr = ProjectManager(watch=False)
    out = {"tier": "MEASURED", "model_free": True, "projects": {}}
    try:
        projects = {"eih": mgr.open(str(PROJECT_ROOT), index=False)["id"], "fixture": mgr.open(str(fixture), index=False)["id"]}
        for name, pid in projects.items():
            mgr.reindex(pid, wait=True)
            db = mgr.db(pid)
            rows = []
            for kind, qs in (("on", ON[name]), ("off", OFF)):
                for q in qs:
                    r = pchat.retrieve(pid, db, mgr.vectors(), mgr.embedder(), q, k=8)
                    rows.append({"kind": kind, "question": q, "top_score": r.top_score,
                                 "symbols": [d["qualname"] for d in r.symbols], "paths": r.matched_paths})
            on = [r["top_score"] for r in rows if r["kind"] == "on"]
            off = [r["top_score"] for r in rows if r["kind"] == "off"]
            out["projects"][name] = {"rows": rows, "on_min": min(on), "on_max": max(on), "off_min": min(off),
                                     "off_max": max(off)}
            print(name, f"on {min(on):.3f}-{max(on):.3f}  off {min(off):.3f}-{max(off):.3f}")
            for r in rows:
                print(f"  {r['kind']:3} {r['top_score']:.3f} {r['question']}  sym={r['symbols'][:2]} paths={r['paths']}")
        mgr.delete(projects["fixture"])
    finally:
        mgr.close()
        shutil.rmtree(tmp, ignore_errors=True)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
