"""
Produce, validate and sync OKF bundles (WORK_PLAN step 24a, change C33).

    python -m scripts.okf_produce produce            # build/refresh okf_bundles/eih from wave-1 + contract + docs
    python -m scripts.okf_produce produce --source code-only --no-sync
        # RQ9 research bundle (okf_bundles/eih_research): wave-1 code only, no EIH documents or API contract (C50)
    python -m scripts.okf_produce validate PATH      # conformance report for any bundle (external ones too)
    python -m scripts.okf_produce sync [--bundle eih]   # full re-projection into Qdrant (eih_okf) and Neo4j
    python -m scripts.okf_produce import PATH [--name NAME]  # copy an external bundle in, validate, sync
    python -m scripts.okf_produce enrich --bundle eih [--types "Python Module"] [--limit N] [--dry-run]
                                         [--max-citation-lines N]
        # two-pass LLM enrichment of thin producer concepts -> proposals only (knowledge/okf/enrichment.py)
    python -m scripts.okf_produce visualize --bundle eih --out okf_eih.html   # one self-contained HTML graph
    python -m scripts.okf_produce snapshot --bundle eih   # content hash -> experiments/results/okf/<date>/
    python -m scripts.okf_produce stale --bundle eih      # concepts past stale_after or with changed sources

The research collection and the engineering graph are never written (see knowledge/okf/sync.py).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from core.config import PROJECT_ROOT, settings
from knowledge.okf.bundle import OKFBundle

# Project documents mirrored into the bundle (the agent can then answer about EIH itself).
DOCS = ["README.md", "docs/PROJECT_REPORT.md", "docs/API_CONTRACT.md", "docs/retrieval.md",
        "docs/knowledge_graph.md", "docs/quality_verification.md", "docs/sustainability_measurement.md",
        "docs/task_intelligence.md", "docs/ingestion.md", "docs/evaluation.md", "docs/okf.md"]


def _sync(bundle: OKFBundle, name: str) -> dict:
    from knowledge.okf.sync import OKFGraphProjection, OKFVectorIndex

    out = {"qdrant": OKFVectorIndex().sync_bundle(bundle, name)}
    out["neo4j"] = OKFGraphProjection().sync_bundle(bundle, name)
    return out


def _enrich(args) -> int:
    from generation.providers.factory import build_provider
    from knowledge.okf.collaboration import KnowledgeWorkspace
    from knowledge.okf.enrichment import OKFEnricher, pinned_sources
    from sustainability.energy.nvml_meter import NvmlEnergyMeter

    root = settings.okf.root / args.bundle
    if not root.is_dir():
        print(f"no bundle '{args.bundle}' at {root}", file=sys.stderr)
        return 2
    ws = KnowledgeWorkspace(OKFBundle(root), settings.okf.state_dir, args.bundle)
    sources = pinned_sources(PROJECT_ROOT / "datasets" / "registry.yaml", PROJECT_ROOT / ".corpus_cache",
                             args.wave, PROJECT_ROOT)
    enricher = OKFEnricher(ws, build_provider(), sources, project_root=PROJECT_ROOT,
                           meter_factory=NvmlEnergyMeter, machine_id=settings.machine_id,
                           max_citation_lines=args.max_citation_lines)
    types = [t.strip() for t in args.types.split(",") if t.strip()]
    run = enricher.run(types=types, limit=args.limit, dry_run=args.dry_run, batch_size=args.batch_size,
                       concept_ids=args.concept)
    d = run.to_dict()
    print(json.dumps({k: d[k] for k in ("run_id", "bundle", "model", "model_digest", "machine_id", "dry_run",
                                        "prompt_budget_tokens", "max_citation_lines", "summary")}
                     | {"batches": len(run.batches), "citation_width_rejections": len(d["width_rejections"])},
                     indent=2))
    return 0


def _bundle(name: str) -> OKFBundle:
    root = settings.okf.root / name
    if not root.is_dir():
        raise SystemExit(f"no bundle '{name}' at {root}")
    return OKFBundle(root)


def _visualize(args) -> int:
    from knowledge.okf.visualize import render_html

    bundle = _bundle(args.bundle)
    out = Path(args.out)
    out.write_text(render_html(bundle, args.bundle), encoding="utf-8", newline="\n")
    print(json.dumps({"out": str(out.resolve()), "concepts": len(bundle.concepts),
                      "links": len(bundle.concept_edges()), "bytes": out.stat().st_size}, indent=2))
    return 0


def _snapshot(args) -> int:
    from knowledge.okf.snapshot import SnapshotExists, write_snapshot

    try:
        snap = write_snapshot(_bundle(args.bundle), args.bundle, root=Path(args.out) if args.out else None,
                              machine_id=settings.machine_id, code_root=PROJECT_ROOT)
    except SnapshotExists as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(snap, indent=2))
    return 0


def _stale(args) -> int:
    from knowledge.okf.staleness import repo_checkouts, stale_report

    items = stale_report(_bundle(args.bundle), PROJECT_ROOT,
                         repo_checkouts(PROJECT_ROOT / "datasets" / "registry.yaml", PROJECT_ROOT / ".corpus_cache"))
    print(json.dumps({"bundle": args.bundle, "stale": len(items), "items": [i.to_dict() for i in items]}, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("produce")
    p.add_argument("--bundle", default=None,
                   help=f"default: {settings.okf.default_bundle} (full) or {settings.okf.research_bundle} (code-only)")
    p.add_argument("--source", choices=("full", "code-only"), default="full",
                   help="full: code + API contract + EIH docs (app); code-only: wave code only (RQ9 research bundle)")
    p.add_argument("--wave", type=int, default=1)
    p.add_argument("--no-sync", action="store_true")
    v = sub.add_parser("validate")
    v.add_argument("path")
    s = sub.add_parser("sync")
    s.add_argument("--bundle", default=settings.okf.default_bundle)
    i = sub.add_parser("import")
    i.add_argument("path")
    i.add_argument("--name")
    i.add_argument("--no-sync", action="store_true")
    e = sub.add_parser("enrich", help="draft + cite thin producer concepts; files proposals only")
    e.add_argument("--bundle", default=settings.okf.default_bundle)
    e.add_argument("--types", default="Python Module", help="comma-separated concept types")
    e.add_argument("--limit", type=int, default=None)
    e.add_argument("--batch-size", type=int, default=1, help="concepts per NVML energy window")
    e.add_argument("--wave", type=int, default=1)
    e.add_argument("--concept", action="append", default=None, help="only this concept id (repeatable)")
    e.add_argument("--dry-run", action="store_true", help="run both passes and the checker, file nothing")
    e.add_argument("--max-citation-lines", type=int, default=settings.okf.enrichment_max_citation_lines,
                   help="widest cited range (lines) the checker accepts; wider citations are rejected and logged")
    vz = sub.add_parser("visualize", help="write one self-contained HTML graph of the bundle (no backend)")
    vz.add_argument("--bundle", default=settings.okf.default_bundle)
    vz.add_argument("--out", default="okf_eih.html")
    sn = sub.add_parser("snapshot", help="record the bundle's content hash in experiments/results/okf/<date>/")
    sn.add_argument("--bundle", default=settings.okf.default_bundle)
    sn.add_argument("--out", default=None, help="directory instead of experiments/results/okf")
    st = sub.add_parser("stale", help="concepts past stale_after or whose source changed since generated.at")
    st.add_argument("--bundle", default=settings.okf.default_bundle)
    args = ap.parse_args()

    if args.cmd == "enrich":
        return _enrich(args)
    if args.cmd == "visualize":
        return _visualize(args)
    if args.cmd == "snapshot":
        return _snapshot(args)
    if args.cmd == "stale":
        return _stale(args)

    if args.cmd == "validate":
        rep = OKFBundle(args.path).conformance().to_dict()
        print(json.dumps(rep, indent=2))
        return 0 if rep["conformant"] else 1

    if args.cmd == "produce":
        from knowledge.okf.producer import produce_eih_bundle

        code_only = args.source == "code-only"
        name = args.bundle or (settings.okf.research_bundle if code_only else settings.okf.default_bundle)
        docs = [] if code_only else [PROJECT_ROOT / d for d in DOCS if (PROJECT_ROOT / d).exists()]
        bundle, rep = produce_eih_bundle(settings.okf.root / name, PROJECT_ROOT,
                                         PROJECT_ROOT / "datasets" / "registry.yaml",
                                         PROJECT_ROOT / ".corpus_cache", args.wave, docs, source=args.source)
        conf = bundle.conformance()
        print(json.dumps({"bundle": name, "source": args.source, "produce": rep.to_dict(), "concepts": conf.concepts,
                          "conformant": conf.conformant,
                          "errors": len(conf.errors), "broken_links": len(conf.broken_links),
                          "edges": len(bundle.concept_edges()), "types": bundle.types()}, indent=2))
        if not conf.conformant:
            return 1
        if not args.no_sync:
            print(json.dumps(_sync(bundle, name), indent=2))
        return 0

    if args.cmd == "sync":
        bundle = OKFBundle(settings.okf.root / args.bundle)
        print(json.dumps(_sync(bundle, args.bundle), indent=2))
        return 0

    if args.cmd == "import":
        src = Path(args.path).resolve()
        name = args.name or src.name
        dest = settings.okf.root / name
        if dest.exists():
            print(f"refusing to overwrite existing bundle '{name}' at {dest}", file=sys.stderr)
            return 2
        rep = OKFBundle(src).conformance()
        shutil.copytree(src, dest, ignore=shutil.ignore_patterns(".git"))
        bundle = OKFBundle(dest)
        print(json.dumps(rep.to_dict() | {"imported_as": name}, indent=2))
        if not args.no_sync:
            print(json.dumps(_sync(bundle, name), indent=2))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
