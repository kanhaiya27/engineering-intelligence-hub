"""Pick the enrichment dry-run sample before any run (C50a): seeded, stratified by module size.

    python -m scripts.okf_dryrun_sample --bundle eih_research --n 20 --strata 4 --seed 42 --out FILE

* Eligible: the concepts enrichment would select in the bundle (``OKFEnricher.select``: producer-owned,
  unreviewed, thin ``Python Module`` concepts with no pending proposal), minus ``--exclude`` (default: the
  5 concepts of run 54d2c1ab2c4b, already used for the before/after comparison).
* Size: the module's line count at the registry's pinned commit (``git show``; read-only).
* Strata: eligible concepts sorted by (lines, concept id) and cut into ``--strata`` equal-count groups
  (quartiles for 4). ``--n / --strata`` concepts are drawn from each group with ``random.Random(seed)``,
  one generator, groups in ascending size order.
* No model is called. The file records the seed, strata bounds, every eligible size and the picks, and is
  committed before any run uses it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

from core.config import PROJECT_ROOT, settings
from knowledge.okf.bundle import OKFBundle
from knowledge.okf.collaboration import KnowledgeWorkspace
from knowledge.okf.document import utc_now_iso
from knowledge.okf.enrichment import OKFEnricher, pinned_sources

FIRST_FIVE = [
    "code/fastapi/_.github/actions/comment-docs-preview-in-pr/app/main.py",
    "code/fastapi/_.github/actions/notify-translations/app/main.py",
    "code/fastapi/_.github/actions/people/app/main.py",
    "code/fastapi/fastapi/_compat.py",
    "code/fastapi/fastapi/applications.py",
]


class _NoCounter:
    def count(self, model_id, messages):  # selection never counts tokens
        return None


def stratified_sample(sizes: dict, n: int, strata: int, seed: int):
    """sizes: {concept_id: lines}. Returns (picks, strata description)."""
    if n % strata:
        raise ValueError("n must be a multiple of strata")
    ordered = sorted(sizes, key=lambda c: (sizes[c], c))
    k = len(ordered)
    if k < n:
        raise ValueError(f"only {k} eligible concepts for a sample of {n}")
    rng = random.Random(seed)
    picks, desc = [], []
    for i in range(strata):
        group = ordered[i * k // strata:(i + 1) * k // strata]
        chosen = sorted(rng.sample(group, n // strata), key=lambda c: (sizes[c], c))
        picks += chosen
        desc.append({"stratum": i + 1, "eligible": len(group), "min_lines": sizes[group[0]],
                     "max_lines": sizes[group[-1]], "picked": chosen})
    return picks, desc


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--bundle", default=settings.okf.research_bundle)
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--strata", type=int, default=4)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--exclude", action="append", default=None)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    if out.exists():
        print(f"refusing to overwrite {out}: a sample is fixed once chosen", file=sys.stderr)
        return 1
    exclude = FIRST_FIVE if a.exclude is None else a.exclude
    bundle = OKFBundle(settings.okf.root / a.bundle)
    ws = KnowledgeWorkspace(bundle, settings.okf.state_dir, a.bundle)
    sources = pinned_sources(PROJECT_ROOT / "datasets" / "registry.yaml", PROJECT_ROOT / ".corpus_cache", 1,
                             PROJECT_ROOT)
    picked, _ = OKFEnricher(ws, None, sources, token_counter=_NoCounter()).select(limit=None)
    sizes, unsized = {}, []
    for cid, _why in picked:
        if cid in exclude:
            continue
        c = bundle.get(cid)
        eih = c.doc.frontmatter.get("eih") or {}
        repo = next((t for t in c.doc.tags if t in sources), None)
        lines = sources[repo].lines(eih.get("path", "")) if repo else None
        if lines is None:
            unsized.append(cid)
            continue
        sizes[cid] = len(lines)
    picks, desc = stratified_sample(sizes, a.n, a.strata, a.seed)
    files = sorted(p.relative_to(bundle.root).as_posix() for p in bundle.root.rglob("*.md"))
    h = hashlib.sha256()
    for f in files:
        h.update(f.encode() + b"\0" + (bundle.root / f).read_bytes() + b"\0")
    rec = {"created_at": utc_now_iso(), "bundle": a.bundle, "bundle_md_sha256": h.hexdigest(),
           "seed": a.seed, "n": a.n, "strata": a.strata, "size_measure": "module lines at the pinned commit",
           "excluded": exclude, "eligible": len(sizes), "unsized": unsized, "strata_detail": desc,
           "concept_ids": picks, "lines": {c: sizes[c] for c in picks}, "eligible_sizes": sizes}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: rec[k] for k in ("bundle", "eligible", "unsized", "seed")}
                     | {"strata": [{k: d[k] for k in ("stratum", "eligible", "min_lines", "max_lines")} for d in desc]},
                     indent=2))
    for c in picks:
        print(f"{sizes[c]:>6}  {c}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
