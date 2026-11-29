"""
Bundle as code (WORK_PLAN C47): a small, committed record of exactly which bundle a run used.

The bundle itself stays gitignored (it is data). ``write_snapshot`` records its content hash
(``OKFBundle.content_hash``: concept files only, sorted) and concept count in
``experiments/results/okf/<date>/bundle_snapshot.json``. A research run that uses OKF (System
E+OKF) refuses to start unless a snapshot with the manifest's bundle hash exists
(``find_snapshot``, called from ``M5BenchmarkRunner.okf_preflight``), so every such run cites one.
"""

from __future__ import annotations

import json
import subprocess
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Dict, Optional

from knowledge.okf.bundle import OKFBundle
from knowledge.okf.document import OKF_VERSION, utc_now_iso


class SnapshotExists(RuntimeError):
    """A snapshot file for that day already records a different bundle state."""


def default_snapshot_root() -> Path:
    from core.config import PROJECT_ROOT

    return PROJECT_ROOT / "experiments" / "results" / "okf"


def snapshot_filename(bundle_name: str) -> str:
    return "bundle_snapshot.json" if bundle_name == "eih" else f"bundle_snapshot_{bundle_name}.json"


def bundle_snapshot(bundle: OKFBundle, name: str, machine_id: Optional[str] = None,
                    code_root: Optional[Path] = None) -> Dict[str, Any]:
    gens = Counter((c.doc.generated_by or "(none)").split("/", 1)[0] for c in bundle.concepts.values())
    tiers = Counter(c.doc.trust_tier for c in bundle.concepts.values())
    eih_commit = None
    if code_root is not None:
        r = subprocess.run(["git", "-C", str(code_root), "rev-parse", "HEAD"], capture_output=True, text=True)
        eih_commit = r.stdout.strip() or None
    return {
        "bundle": name,
        "content_hash": bundle.content_hash(),
        "hash_method": "sha256 over concept files sorted by id: id NUL bytes NUL (index.md/log.md excluded)",
        "concept_count": len(bundle.concepts),
        "declared_okf_version": bundle.declared_version,
        "okf_version_written": OKF_VERSION,
        "types": dict(sorted(bundle.types().items())),
        "generated_by": dict(sorted(gens.items())),
        "trust_tiers": dict(sorted(tiers.items())),
        "created_at": utc_now_iso(),
        "machine_id": machine_id,
        "eih_commit": eih_commit,
    }


def write_snapshot(bundle: OKFBundle, name: str, root: Optional[Path] = None, day: Optional[date] = None,
                   machine_id: Optional[str] = None, code_root: Optional[Path] = None) -> Dict[str, Any]:
    """Write the snapshot; idempotent for the same hash, refuses to overwrite a different one."""
    snap = bundle_snapshot(bundle, name, machine_id, code_root)
    out = (root or default_snapshot_root()) / (day or date.today()).isoformat() / snapshot_filename(name)
    if out.exists():
        old = json.loads(out.read_text(encoding="utf-8"))
        if old.get("content_hash") == snap["content_hash"]:
            return {**old, "path": str(out), "written": False}
        raise SnapshotExists(f"{out} already records {old.get('content_hash')}; the bundle is now "
                             f"{snap['content_hash']}. Keep both: pass another --out directory.")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snap, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {**snap, "path": str(out), "written": True}


def find_snapshot(content_hash: str, root: Optional[Path] = None) -> Optional[Path]:
    """The newest snapshot file recording `content_hash`, or None."""
    base = root or default_snapshot_root()
    if not base.is_dir():
        return None
    for p in sorted(base.glob("*/bundle_snapshot*.json"), reverse=True):
        try:
            if json.loads(p.read_text(encoding="utf-8")).get("content_hash") == content_hash:
                return p
        except (OSError, ValueError):
            continue
    return None
