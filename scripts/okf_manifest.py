"""Freeze an RQ9 experiment manifest for System E+OKF (WORK_PLAN C51, ASK_ME Q2 = (a)).

Three configurations, all with the system id system_e_okf and Systems A-E unchanged:

    # producer-only research bundle (okf_bundles/eih_research), navigation on
    python -m scripts.okf_manifest freeze --arm producer_only --out <path>.json
    # enriched bundle: its own directory, = eih_research + approved, unedited enrichment only
    python -m scripts.okf_manifest freeze --arm enriched --bundle eih_research_enriched --out <path>.json
    # navigation-off control over the same bundle (either arm); k per task and trial is read from the
    # finished navigated run of the same arm, so that run comes first
    python -m scripts.okf_manifest freeze --arm producer_only --navigation off
        --navigated-run experiments/results/queue/machine_A/<navigated-run-id> --out <path>.json

Each manifest records its own okf.bundle_sha256; `job_queue run --manifest <path>` refuses to start
when the bundle on disk no longer has that hash, or when no committed snapshot records it.
`--live` (default) records the live corpus/graph identity and the navigator's Ollama digest, so
Docker and Ollama must be up. An existing file is never overwritten.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Iterable, Optional


def freeze(arm: str, out: Path, bundle: Optional[str] = None, producer_bundle: Optional[str] = None,
           navigation: bool = True, live: bool = True, navigated_run: Optional[Path] = None) -> dict:
    from experiments.m5.manifest import ExperimentManifest

    if out.exists():
        raise SystemExit(f"{out} exists; a frozen manifest is never overwritten")
    m = ExperimentManifest.create_okf_research(arm, bundle, navigation=navigation,
                                               producer_bundle=producer_bundle, live=live,
                                               navigated_run=navigated_run)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(m.model_dump_json(indent=2) + "\n", encoding="utf-8")
    info = m.okf.model_dump()
    k = info.pop("matched_k") or {}
    info["matched_k_units"] = len(k)  # the full map is in the file
    return {"manifest": str(out), "manifest_hash": m.compute_hash(), **info}


def main(argv: Optional[Iterable[str]] = None) -> None:
    ap = argparse.ArgumentParser(description="Freeze an RQ9 System E+OKF manifest")
    sub = ap.add_subparsers(dest="cmd", required=True)
    fr = sub.add_parser("freeze")
    fr.add_argument("--arm", required=True, choices=["producer_only", "enriched"])
    fr.add_argument("--bundle", default=None,
                    help="producer_only: default settings.okf.research_bundle; enriched: required")
    fr.add_argument("--producer-bundle", default=None, help="enriched arm: the producer-only bundle (default eih_research)")
    fr.add_argument("--navigation", choices=["on", "off"], default="on", help="off = navigation-off control")
    fr.add_argument("--navigated-run", default=None,
                    help="--navigation off: run directory of the finished navigated run of the same arm")
    fr.add_argument("--out", required=True)
    fr.add_argument("--no-live", action="store_true", help="static freeze without live identities (tests only)")
    args = ap.parse_args(list(argv) if argv is not None else None)
    try:
        info = freeze(args.arm, Path(args.out), args.bundle, args.producer_bundle,
                      navigation=args.navigation == "on", live=not args.no_live,
                      navigated_run=Path(args.navigated_run) if args.navigated_run else None)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
