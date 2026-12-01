"""
Navigation labels for RQ9 (WORK_PLAN C52; ASK_ME Q3, with the 2026-12-02 clarification).

For every dev/val task, a person marks which concepts of the frozen **producer-only** research
bundle (`settings.okf.research_bundle`, eih_research) are needed to answer it. These labels are the
reference for navigation precision / recall (EXPERIMENT_PLAN.md, OKF metrics).

  benchmark/data/review/nav_labels/queue.json           the queue: bundle name + sha256, seed,
                                                        every dev/val task with its two reviewers
  benchmark/data/review/nav_labels/labels/<who>.jsonl   append-only, one file per reviewer

Rules enforced here, not by convention:
  * ALL dev/val tasks are in the queue (no subset) and each gets exactly two labels, from two
    different reviewers of the three (seed 42, load-balanced over reviewer pairs). The agreement
    set is the whole queue: kappa is computed over all tasks, never a separate subset (Q3, strict
    reading of "two reviewers per task, all tasks");
  * reviewers see the task and the bundle's concepts (ids, titles, descriptions, files), never
    navigation output: nothing here imports or calls the navigator;
  * a label is tied to the bundle hash the queue was built against. A label made against another
    hash is refused, and so is any label while the bundle on disk no longer has the queue's hash;
  * the queue is built only from a code-only, producer-only bundle (no enrichment, no human edits);
  * one label per reviewer per task (blind, like the R5 batches): no second label, no third labeller,
    and agreement is shown only when every task has both labels;
  * the label files live with the benchmark labels: they never enter the bundle, and enrichment
    never reads `benchmark/` (C46 guard).
"""

from __future__ import annotations

import itertools
import json
import random
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from pydantic import BaseModel, Field, field_validator, model_validator

from benchmark.review import REVIEW_DIR, ReviewError, ReviewStore, _norm, cohen_kappa, fleiss_kappa

SEED = 42
REVIEWERS_PER_TASK = 2
LABEL_SPLITS = ("dev", "val")
NEEDED, NOT_NEEDED = "needed", "not_needed"
PRODUCER_PREFIX = "eih_okf_producer/"


class NavLabelError(ReviewError):
    """A navigation-label operation that breaks a labelling rule."""


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class NavTask(BaseModel):
    task_id: str
    split: str
    repository: str
    sdlc_stage: str
    task_type: str
    query: str
    reference_answer: str
    cited_evidence: List[str] = Field(default_factory=list, description="file Lx-Ly as the task cites it")
    candidates: List[str] = Field(description="concept ids of the task's repository in the bundle (shown list)")
    assigned_to: List[str]

    @field_validator("split")
    @classmethod
    def _dev_val(cls, v: str) -> str:
        if v not in LABEL_SPLITS:
            raise ValueError(f"navigation labels are for dev/val tasks only, not '{v}'")
        return v

    @field_validator("assigned_to")
    @classmethod
    def _two(cls, v: List[str]) -> List[str]:
        if len(v) != REVIEWERS_PER_TASK or len(set(v)) != REVIEWERS_PER_TASK:
            raise ValueError(f"each task needs exactly {REVIEWERS_PER_TASK} different reviewers, got {v}")
        return v


class NavQueue(BaseModel):
    queue_id: str = "nav-labels-01"
    created_at: str
    bundle: str
    bundle_sha256: str
    concept_count: int
    seed: int = SEED
    reviewers: List[str]
    reviewers_per_task: int = REVIEWERS_PER_TASK
    agreement_scope: str = Field(default="all_tasks",
                                 description="kappa over every task in the queue; no separate agreement subset")
    tasks: List[NavTask]

    @model_validator(mode="after")
    def _consistent(self) -> "NavQueue":
        if not self.tasks:
            raise ValueError("an empty navigation-label queue")
        ids = [t.task_id for t in self.tasks]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate task_id in the navigation-label queue")
        stray = {r for t in self.tasks for r in t.assigned_to} - set(self.reviewers)
        if stray:
            raise ValueError(f"tasks assigned to people not in the roster: {sorted(stray)}")
        if self.agreement_scope != "all_tasks":
            raise ValueError("agreement is computed over all tasks (ASK_ME Q3 clarification, C52)")
        return self

    def task(self, task_id: str) -> NavTask:
        for t in self.tasks:
            if t.task_id == task_id:
                return t
        raise NavLabelError(f"'{task_id}' is not in the navigation-label queue")


class NavLabel(BaseModel):
    task_id: str
    reviewer: str
    bundle: str
    bundle_sha256: str
    needed: List[str] = Field(description="concept ids needed to answer, sorted, unique")
    none_needed: bool = False
    note: Optional[str] = None
    minutes_spent: float = Field(gt=0)
    labelled_at: str

    @model_validator(mode="after")
    def _consistent(self) -> "NavLabel":
        if self.needed != sorted(set(self.needed)):
            raise ValueError("needed concept ids must be sorted and unique")
        if self.none_needed and self.needed:
            raise ValueError("none_needed with concepts marked as needed")
        if not self.none_needed and not self.needed:
            raise ValueError("mark at least one needed concept, or say none is needed (--none)")
        return self


# ---------------------------------------------------------------------------
# Assignment (seed 42, load-balanced)
# ---------------------------------------------------------------------------


def assign_pairs(task_ids: Sequence[str], reviewers: Sequence[str], seed: int = SEED) -> Dict[str, List[str]]:
    """Two different reviewers per task, every pair and every reviewer as evenly loaded as possible.

    Tasks (sorted, then shuffled with `seed`) go round-robin over the reviewer pairs (sorted, then
    shuffled with the same generator). With 3 reviewers each person is in 2 of the 3 pairs, so pair
    loads differ by at most 1 and reviewer loads by at most 1; 36 tasks give 12 per pair, 24 per
    reviewer. Deterministic for the same ids, roster and seed.
    """
    people = sorted(set(reviewers))
    if len(people) < REVIEWERS_PER_TASK:
        raise NavLabelError(f"need at least {REVIEWERS_PER_TASK} reviewers, got {people}")
    rng = random.Random(seed)
    ids = sorted(set(task_ids))
    rng.shuffle(ids)
    pairs = [list(p) for p in itertools.combinations(people, REVIEWERS_PER_TASK)]
    rng.shuffle(pairs)
    return {tid: pairs[i % len(pairs)] for i, tid in enumerate(ids)}


# ---------------------------------------------------------------------------
# Building the queue from the frozen producer-only bundle
# ---------------------------------------------------------------------------


def producer_only_problems(bundle_root: Path) -> List[str]:
    """Why the bundle is not a code-only, producer-only research bundle ([] if it is)."""
    from experiments.m5.manifest import code_only_problems
    from knowledge.okf.bundle import OKFBundle

    problems = code_only_problems(bundle_root)
    if problems:
        return problems
    b = OKFBundle(bundle_root)
    not_producer = sorted(cid for cid, c in b.concepts.items()
                          if not str(c.doc.generated_by or "").startswith(PRODUCER_PREFIX))
    verified = sorted(cid for cid, c in b.concepts.items() if c.doc.frontmatter.get("verified"))
    if not_producer:
        problems.append(f"{len(not_producer)} concept(s) not written by the producer (enriched or edited), "
                        f"e.g. {not_producer[0]}: labels are made against the producer-only bundle")
    if verified:
        problems.append(f"{len(verified)} concept(s) carry `verified` (reviewed enrichment), e.g. {verified[0]}")
    return problems


def candidates_for(bundle_ids: Sequence[str], repository: str) -> List[str]:
    """The task's repository concepts: `repositories/<repo_id>` and everything under `code/<repo_id>/`."""
    from benchmark.retrieval_labels import _registry_repo_id

    repo_id = _registry_repo_id(repository) or repository.rsplit("/", 1)[-1]
    return sorted(c for c in bundle_ids if c == f"repositories/{repo_id}" or c.startswith(f"code/{repo_id}/"))


def build_queue(bundle: str, bundle_root: Path, tasks: Sequence[dict], split_of: Dict[str, str],
                reviewers: Sequence[str], seed: int = SEED, now: Optional[datetime] = None) -> NavQueue:
    """Queue of ALL dev/val tasks against the bundle as it is on disk now (its hash is recorded)."""
    from knowledge.okf.bundle import OKFBundle

    problems = producer_only_problems(bundle_root)
    if problems:
        raise NavLabelError(f"cannot label against '{bundle}': " + "; ".join(problems))
    b = OKFBundle(bundle_root)
    ids = list(b.concepts)
    dev_val = sorted(t for t, s in split_of.items() if s in LABEL_SPLITS)
    by_id = {t["task_id"]: t for t in tasks if t["task_id"] in set(dev_val)}  # test tasks are never kept
    missing = sorted(set(dev_val) - set(by_id))
    if missing:
        raise NavLabelError(f"dev/val task ids without a task record: {missing}")
    pairs = assign_pairs(dev_val, reviewers, seed)
    out = []
    for tid in dev_val:
        t = by_id[tid]
        cand = candidates_for(ids, t["repository"])
        if not cand:
            raise NavLabelError(f"{tid}: the bundle has no concepts for {t['repository']}")
        cited = [f"{e.get('file_path')}" + (f" L{e['line_start']}-L{e.get('line_end') or e['line_start']}"
                                             if e.get("line_start") else "")
                 for e in t.get("source_evidence", []) if e.get("file_path")]
        out.append(NavTask(task_id=tid, split=split_of[tid], repository=t["repository"], sdlc_stage=t["sdlc_stage"],
                           task_type=t["task_type"], query=t["query"], reference_answer=t["ground_truth"],
                           cited_evidence=cited, candidates=cand, assigned_to=pairs[tid]))
    return NavQueue(created_at=(now or datetime.now(timezone.utc)).isoformat(), bundle=bundle,
                    bundle_sha256=b.content_hash(), concept_count=len(ids), seed=seed,
                    reviewers=sorted(set(reviewers)), tasks=out)


def load_dev_val(tasks_path: Path, splits_path: Path) -> Tuple[List[dict], Dict[str, str]]:
    """dev/val task records and their split. Test task records are dropped as soon as they are read."""
    splits = json.loads(Path(splits_path).read_text(encoding="utf-8"))["splits"]
    split_of = {t: s for s in LABEL_SPLITS for t in splits.get(s, [])}
    tasks = [t for t in json.loads(Path(tasks_path).read_text(encoding="utf-8"))["tasks"] if t["task_id"] in split_of]
    return tasks, split_of


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------


def _slug(name: str) -> str:
    return _norm(name).replace(" ", "_")


class NavLabelStore:
    def __init__(self, root: Path = REVIEW_DIR, bundles_root: Optional[Path] = None) -> None:
        self.root = Path(root)
        self._bundles_root = Path(bundles_root) if bundles_root else None
        self.review = ReviewStore(self.root)   # the roster and name resolution

    @property
    def dir(self) -> Path:
        return self.root / "nav_labels"

    @property
    def queue_path(self) -> Path:
        return self.dir / "queue.json"

    @property
    def labels_dir(self) -> Path:
        return self.dir / "labels"

    @property
    def sessions_dir(self) -> Path:
        return self.root / ".sessions"

    def bundle_root(self, bundle: str) -> Path:
        if self._bundles_root is not None:
            return self._bundles_root / bundle
        from experiments.m5.manifest import okf_bundle_root

        return okf_bundle_root(bundle)

    # --- queue
    def queue(self) -> NavQueue:
        if not self.queue_path.exists():
            raise NavLabelError("no navigation-label queue yet: build it with `review.py nav-build` after the "
                                "producer-only research bundle is frozen")
        return NavQueue.model_validate_json(self.queue_path.read_text(encoding="utf-8"))

    def save_queue(self, q: NavQueue) -> Path:
        if self.queue_path.exists():
            raise NavLabelError(f"{self.queue_path} exists; a queue is built once (labels are tied to its hash)")
        roster = set(self.review.reviewers())
        if set(q.reviewers) - roster:
            raise NavLabelError(f"queue reviewers {sorted(set(q.reviewers) - roster)} are not in reviewers.yaml")
        self.dir.mkdir(parents=True, exist_ok=True)
        self.queue_path.write_text(q.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return self.queue_path

    def current_bundle_sha(self, q: NavQueue) -> str:
        from knowledge.okf.bundle import OKFBundle

        root = self.bundle_root(q.bundle)
        if not root.is_dir():
            raise NavLabelError(f"bundle '{q.bundle}' not found at {root}")
        return OKFBundle(root).content_hash()

    def check_bundle(self, q: Optional[NavQueue] = None) -> NavQueue:
        """The queue, if the bundle on disk still has the hash the queue was built against."""
        q = q or self.queue()
        now = self.current_bundle_sha(q)
        if now != q.bundle_sha256:
            raise NavLabelError(f"bundle '{q.bundle}' changed: it is {now}, the labels are tied to "
                                f"{q.bundle_sha256}. Restore the frozen bundle; never relabel against a new hash "
                                "without a new queue and a WORK_PLAN entry")
        return q

    # --- labels
    def labels(self) -> List[NavLabel]:
        if not self.labels_dir.exists():
            return []
        out: List[NavLabel] = []
        for p in sorted(self.labels_dir.glob("*.jsonl")):
            out += [NavLabel.model_validate_json(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
        return out

    def current_labels(self, q: Optional[NavQueue] = None) -> Dict[str, Dict[str, NavLabel]]:
        """task_id -> reviewer -> label, counting only labels made against the queue's bundle hash."""
        q = q or self.queue()
        out: Dict[str, Dict[str, NavLabel]] = defaultdict(dict)
        for lab in self.labels():
            if lab.bundle_sha256 == q.bundle_sha256 and lab.bundle == q.bundle:
                out[lab.task_id][lab.reviewer] = lab
        return out

    def next_task(self, reviewer: str) -> Optional[NavTask]:
        reviewer = self.review.resolve_reviewer(reviewer)
        q = self.check_bundle()
        done = self.current_labels(q)
        return next((t for t in q.tasks if reviewer in t.assigned_to and reviewer not in done.get(t.task_id, {})), None)

    def start(self, reviewer: str, task_id: str, bundle_sha256: str, now: Optional[datetime] = None) -> None:
        reviewer = self.review.resolve_reviewer(reviewer)
        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        (self.sessions_dir / f"nav_{_slug(reviewer)}.json").write_text(json.dumps(
            {"task_id": task_id, "bundle_sha256": bundle_sha256,
             "started_at": (now or datetime.now(timezone.utc)).isoformat()}), encoding="utf-8")

    def session(self, reviewer: str) -> Optional[dict]:
        path = self.sessions_dir / f"nav_{_slug(self.review.resolve_reviewer(reviewer))}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def label(self, task_id: str, reviewer: str, needed: Sequence[str], bundle_sha256: str, none_needed: bool = False,
              note: Optional[str] = None, minutes: Optional[float] = None, now: Optional[datetime] = None) -> NavLabel:
        """Record one reviewer's label. `bundle_sha256` = the hash of the bundle the reviewer looked at."""
        reviewer = self.review.resolve_reviewer(reviewer)
        q = self.queue()
        if bundle_sha256 != q.bundle_sha256:
            raise NavLabelError(f"label made against bundle {bundle_sha256}, but the queue is tied to "
                                f"{q.bundle_sha256}; refused")
        self.check_bundle(q)
        t = q.task(task_id)
        if reviewer not in t.assigned_to:
            raise NavLabelError(f"{task_id} is assigned to {t.assigned_to}, not {reviewer}")
        if reviewer in self.current_labels(q).get(task_id, {}):
            raise NavLabelError(f"{reviewer} already labelled {task_id}; one label per reviewer per task (blind)")
        from knowledge.okf.bundle import OKFBundle

        known = set(OKFBundle(self.bundle_root(q.bundle)).concepts)
        ids = sorted({c.strip().removesuffix(".md") for c in needed if c.strip()})
        unknown = [c for c in ids if c not in known]
        if unknown:
            raise NavLabelError(f"not concepts of '{q.bundle}': {unknown}")
        now = now or datetime.now(timezone.utc)
        if minutes is None:
            s = self.session(reviewer)
            if not s or s.get("task_id") != task_id:
                raise NavLabelError("no timer for this task: open it with `review.py nav-next` first, or pass --minutes")
            minutes = max(0.1, (now - datetime.fromisoformat(s["started_at"])).total_seconds() / 60.0)
        try:
            rec = NavLabel(task_id=task_id, reviewer=reviewer, bundle=q.bundle, bundle_sha256=q.bundle_sha256,
                           needed=ids, none_needed=none_needed, note=note, minutes_spent=round(minutes, 2),
                           labelled_at=now.isoformat())
        except ValueError as exc:
            raise NavLabelError(str(exc)) from exc
        self.labels_dir.mkdir(parents=True, exist_ok=True)
        with (self.labels_dir / f"{_slug(reviewer)}.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(rec.model_dump_json() + "\n")
        path = self.sessions_dir / f"nav_{_slug(reviewer)}.json"
        if path.exists():
            path.unlink()
        return rec

    # --- progress and agreement
    def progress(self) -> Dict[str, object]:
        q = self.queue()
        cur = self.current_labels(q)
        per_rev = Counter(r for labs in cur.values() for r in labs)
        assigned = Counter(r for t in q.tasks for r in t.assigned_to)
        return {
            "bundle": q.bundle, "bundle_sha256": q.bundle_sha256, "tasks": len(q.tasks),
            "labels_required": len(q.tasks) * q.reviewers_per_task,
            "labels_done": sum(per_rev.values()),
            "tasks_complete": sum(1 for t in q.tasks if len(cur.get(t.task_id, {})) >= q.reviewers_per_task),
            "per_reviewer": {r: f"{per_rev.get(r, 0)}/{assigned[r]}" for r in q.reviewers},
            "minutes": round(sum(l.minutes_spent for labs in cur.values() for l in labs.values()), 1),
        }


def agreement(store: NavLabelStore) -> Dict[str, object]:
    """Agreement over ALL tasks of the queue (no subset). Shown only once every task has both labels.

    Unit: one (task, concept) decision, needed / not needed, over the task's shown candidates plus any
    other concept either reviewer marked. Headline: Fleiss' kappa with 2 ratings per unit, pooled over
    all tasks (each task's pair of reviewers may differ; Fleiss allows that). Also Cohen's kappa per
    reviewer pair (over the tasks that pair labelled), mean per-task Jaccard of the two needed sets
    (both empty = 1), and agreement on "no concept needed".
    """
    q = store.check_bundle()
    cur = store.current_labels(q)
    open_tasks = [t.task_id for t in q.tasks if len(cur.get(t.task_id, {})) < q.reviewers_per_task]
    if open_tasks:
        raise NavLabelError(f"{len(open_tasks)} of {len(q.tasks)} task(s) still lack their {q.reviewers_per_task} "
                            "labels; agreement is shown only when all tasks are labelled (blind)")
    units: List[List[str]] = []
    per_pair: Dict[Tuple[str, str], Tuple[List[str], List[str]]] = defaultdict(lambda: ([], []))
    jaccard, none_agree = [], 0
    for t in q.tasks:
        r1, r2 = sorted(cur[t.task_id])
        a, b = set(cur[t.task_id][r1].needed), set(cur[t.task_id][r2].needed)
        for c in sorted(set(t.candidates) | a | b):
            x, y = (NEEDED if c in a else NOT_NEEDED), (NEEDED if c in b else NOT_NEEDED)
            units.append([x, y])
            per_pair[(r1, r2)][0].append(x)
            per_pair[(r1, r2)][1].append(y)
        jaccard.append(1.0 if not (a | b) else len(a & b) / len(a | b))
        none_agree += cur[t.task_id][r1].none_needed == cur[t.task_id][r2].none_needed
    fk = fleiss_kappa(units)
    pairs = {}
    for (r1, r2), (xs, ys) in sorted(per_pair.items()):
        k = cohen_kappa(xs, ys)
        pairs[f"{r1} vs {r2}"] = {"tasks": sum(1 for t in q.tasks if sorted(cur[t.task_id]) == [r1, r2]),
                                  "units": len(xs), "kappa": None if k is None else round(k, 3)}
    return {
        "bundle": q.bundle, "bundle_sha256": q.bundle_sha256, "scope": "all tasks", "tasks": len(q.tasks),
        "units": len(units), "fleiss_kappa": None if fk is None else round(fk, 3),
        "pairwise_cohen_kappa": pairs,
        "mean_jaccard": round(sum(jaccard) / len(jaccard), 3),
        "none_needed_agreement": f"{none_agree}/{len(q.tasks)}",
        "categories": [NEEDED, NOT_NEEDED],
    }
