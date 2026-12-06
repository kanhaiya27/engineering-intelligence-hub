"""
Project mode, Phase 1 real check: index a real folder (default: this EIH repository) with the real
BGE embedder, the real chunker and the embedded local Qdrant, and record MEASURED numbers.

Runs, in order:
  1. full index (empty collection)
  2. a second pass with no changes (incremental: mtime/size check only)
  3. a single-file re-index: one file's stored hash is invalidated in the index DB (the project file is
     NOT modified), then only that path is re-indexed (what the watcher does after a save)

GPU (CLAUDE.md): temperature read once before and once after; during embedding the indexer's guard
reads it at most every 15 s and pauses above app.projects.max_gpu_temp_c. No power reads.

  python -m scripts.project_index_check [--path C:\\code\\proj] [--data-dir DIR] [--out DIR]

The embedded Qdrant folder can be open in one process only: stop the API first.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")

from core.config import PROJECT_ROOT, settings  # noqa: E402
from project_mode.gpu import gpu_temperature  # noqa: E402
from project_mode.manager import ProjectManager  # noqa: E402
from project_mode.modules import build_module_map  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default=str(PROJECT_ROOT))
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--out", default=str(PROJECT_ROOT / "docs" / "app_measurements" / "2026-12-06_project_index"))
    ap.add_argument("--single-file", default="project_mode/indexer.py")
    args = ap.parse_args()

    out: dict = {"machine_id": settings.machine_id, "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "python": platform.python_version(), "tier": "MEASURED"}
    out["gpu_temp_before_c"] = gpu_temperature()
    mgr = ProjectManager(Path(args.data_dir) if args.data_dir else None, watch=False)
    try:
        t0 = time.perf_counter()
        emb = mgr.embedder()
        emb.embed_batch(["warm up"])  # model load is reported separately, not charged to indexing
        out["embedder"] = {"model": emb.model_name, "device": emb.active_device,
                           "load_s": round(time.perf_counter() - t0, 2)}
        t0 = time.perf_counter()
        out["tree_sitter"] = mgr.syntax() is not None
        out["tree_sitter_start_s"] = round(time.perf_counter() - t0, 2)
        out["qdrant_mode"] = mgr.cfg.get("qdrant_mode")
        rec = mgr.open(args.path, index=False)
        pid = rec["id"]
        out["project"] = {"id": pid, "path": rec["path"], "collection": f"eih_project_{pid}"}

        runs = {}
        t0 = time.perf_counter()
        mgr.reindex(pid, full=True, wait=True)
        wall = time.perf_counter() - t0
        info = mgr.get(pid)
        if info["status"] != "ready":
            raise SystemExit(f"indexing failed: {info.get('error')}")
        runs["full"] = {"wall_s": round(wall, 2), "report": info["last_report"]}

        t0 = time.perf_counter()
        mgr.reindex(pid, wait=True)
        runs["no_change"] = {"wall_s": round(time.perf_counter() - t0, 2), "report": mgr.get(pid)["last_report"]}

        db = mgr.db(pid)
        state = db.file_state(args.single_file)
        if state:
            with db._conn() as c:  # invalidate the stored hash only; the project file is not touched
                c.execute("UPDATE files SET sha256 = 'invalidated', mtime_ns = 0 WHERE path = ?", (args.single_file,))
            t0 = time.perf_counter()
            mgr.update_paths(pid, [args.single_file])
            runs["single_file"] = {"path": args.single_file, "wall_s": round(time.perf_counter() - t0, 2),
                                   "chunks": db.file_state(args.single_file)["chunks"],
                                   "last_run": mgr.get(pid)["progress"].get("last_run")}
        out["runs"] = runs

        counts = db.counts()
        mm = build_module_map(db)
        files = db.all_rows("files")
        syms = db.all_rows("symbols")
        out["index"] = {
            "files": counts["files"], "chunks": mgr.vectors().count(pid), "chunks_in_db": counts["chunks"],
            "symbols": counts["symbols"], "references": counts["refs"], "imports": counts["imports"],
            "modules": mm["stats"]["modules"], "module_edges": mm["stats"]["edges"], "file_edges": mm["file_edges"],
            "files_by_kind": dict(Counter(f["kind"] for f in files)),
            "files_by_language": dict(Counter(f["language"] for f in files).most_common()),
            "symbols_by_method": dict(Counter(s["method"] for s in syms)),
            "files_with_parse_errors": sum(1 for f in files if f["parse_error"]),
            "lines": sum(f["lines"] or 0 for f in files),
        }
        top = sorted(mm["modules"], key=lambda m: -m["file_count"])[:10]
        out["largest_modules"] = [{"id": m["id"], "files": m["file_count"], "lines": m["lines"],
                                   "imports": len(m["imports"]), "imported_by": len(m["imported_by"])} for m in top]
        sample = db.references("build_module_map", kinds=("call",))
        out["sample_lookup"] = {"name": "build_module_map", "definitions": db.definitions("build_module_map"),
                                "calls": sample}
    finally:
        mgr.close()
    out["gpu_temp_after_c"] = gpu_temperature()
    out["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    od = Path(args.out)
    od.mkdir(parents=True, exist_ok=True)
    (od / "project_index_check.json").write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("embedder", "tree_sitter", "qdrant_mode", "index", "gpu_temp_before_c",
                                          "gpu_temp_after_c")}, indent=2))
    for name, r in out["runs"].items():
        rep = r.get("report") or {}
        print(name, r["wall_s"], "s", {k: rep.get(k) for k in ("files_indexed", "files_unchanged", "chunks_written",
                                                              "timings_s", "skipped", "errors")} if rep else r)


if __name__ == "__main__":
    main()
