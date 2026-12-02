"""
Navigation labels for RQ9 (WORK_PLAN C52; ASK_ME Q3, with the 2026-12-02 clarification).

For every dev/val task, a person marks which concepts of the frozen **producer-only** research
bundle (`settings.okf.research_bundle`, eih_research) are needed to answer it. These labels are the
reference for navigation precision / recall (EXPERIMENT_PLAN.md, OKF metrics).

  benchmark/data/review/nav_labels/queue.json           the queue: bundle name + sha256, seed,
                                                        every dev/val task with its two reviewers
  benchmark/data/review/nav_labels/labels/<who>.jsonl   append-only, one file per reviewer

Rules enforced here, not by convention:
  * the queue is EXTENDABLE: dev/val = the pilot tasks of `splits_v1.0.json` plus every new task
    approved into dev/val (split assigned at first approval, WORK_PLAN C30). `nav-extend` adds tasks
    that became dev/val after the build, against the same bundle hash, without touching queued tasks;
    `nav-report` lists dev/val tasks still missing and queued tasks whose question/answer changed;
  * a queued task with an open audit fix is HELD (C53, C54): `nav-next` skips it and `nav-label` refuses
    it while the governing fix (highest `<task_id>-fix-v<n>`; a later corrected fix supersedes an earlier
    `fix` decision) is not yet decided, and after approval until the queue carries the fixed question,
    answer AND citations (`review.py audit-apply`, then refreshed; refresh is allowed only while the task
    has no label). A rejected fix releases the hold;
  * a queued task whose question, answer or citations differ from the task file is HELD until
    `nav-refresh` (C54; every queued task stores `evidence_sha256`), so stale citations are never served;
  * ALL dev/val tasks are in the queue (no subset) and each gets exactly two labels from two
    different reviewers. Built (C52/C53) with two of three reviewers per task (seed 42, load-balanced
    over pairs); reassigned before any label (C53a, `nav-reassign`) so that the SAME two reviewers
    label every task (Sanvi Bhardwaj and Avaneesh Kumar Verma). The agreement set is the whole
    queue: kappa is computed over all tasks, never a separate subset (Q3, strict reading of "two
    reviewers per task, all tasks"); with one fixed pair the headline is Cohen's kappa;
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
AGREEMENT_STATISTICS = ("fleiss_kappa", "cohen_kappa")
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
    source: str = Field(default="v1.0", description="v1.0 (splits_v1.0.json) | eih-swe-v2 (approved new task)")
    evidence_sha256: Optional[str] = Field(default=None, description="sha256 of `cited_evidence` as shown (C54); "
                                                                     "None in queues built before C54: the "
                                                                     "citations themselves are compared then")
    task_sha256: Optional[str] = Field(default=None, description="sha256 of repository, question and reference "
                                                                 "answer as labelled (a changed task is reported)")
    added_in: int = Field(default=0, ge=0, description="0 = initial build, n = n-th `nav-extend`")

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
    agreement_statistic: str = Field(default="fleiss_kappa",
                                     description="headline kappa: fleiss_kappa (pairs vary by task) | cohen_kappa "
                                                 "(the same two reviewers label every task, C53a)")
    reassignments: List[dict] = Field(default_factory=list,
                                      description="changes of who labels, made before any label: when, by whom, "
                                                  "why, and the previous assignment of every task")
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
        if self.agreement_statistic not in AGREEMENT_STATISTICS:
            raise ValueError(f"agreement_statistic must be one of {AGREEMENT_STATISTICS}")
        if self.agreement_statistic == "cohen_kappa":
            pair = sorted(self.reviewers)
            if len(pair) != REVIEWERS_PER_TASK or any(sorted(t.assigned_to) != pair for t in self.tasks):
                raise ValueError("cohen_kappa needs the same two reviewers on every task")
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


def task_sha(t: dict) -> str:
    """What a label depends on: repository, question, reference answer."""
    import hashlib

    shown = json.dumps({"repository": t["repository"], "query": t["query"], "reference_answer": t["ground_truth"]},
                       sort_keys=True)
    return "sha256:" + hashlib.sha256(shown.encode("utf-8")).hexdigest()


def evidence_sha(cited_evidence: Sequence[str]) -> str:
    """sha256 of the citations a labeller is shown (C54)."""
    import hashlib

    return "sha256:" + hashlib.sha256(json.dumps(list(cited_evidence)).encode("utf-8")).hexdigest()


def queued_evidence_sha(t: "NavTask") -> str:
    return t.evidence_sha256 or evidence_sha(t.cited_evidence)


def _nav_task(t: dict, split: str, concept_ids: Sequence[str], pair: List[str], added_in: int) -> NavTask:
    cand = candidates_for(concept_ids, t["repository"])
    if not cand:
        raise NavLabelError(f"{t['task_id']}: the bundle has no concepts for {t['repository']}")
    from benchmark.audit_fixes import cited as _cited

    cited = _cited(t.get("source_evidence", []))
    return NavTask(task_id=t["task_id"], split=split, repository=t["repository"], sdlc_stage=t["sdlc_stage"],
                   task_type=t["task_type"], query=t["query"], reference_answer=t["ground_truth"],
                   cited_evidence=cited, candidates=cand, assigned_to=pair,
                   source=t.get("set") or ("eih-swe-v2" if t.get("version") == "2.0" else "v1.0"),
                   task_sha256=task_sha(t), evidence_sha256=evidence_sha(cited), added_in=added_in)


def _dev_val_records(tasks: Sequence[dict], split_of: Dict[str, str]) -> Dict[str, dict]:
    dev_val = sorted(t for t, s in split_of.items() if s in LABEL_SPLITS)
    by_id = {t["task_id"]: t for t in tasks if t["task_id"] in set(dev_val)}  # test tasks are never kept
    missing = sorted(set(dev_val) - set(by_id))
    if missing:
        raise NavLabelError(f"dev/val task ids without a task record: {missing}")
    return {tid: by_id[tid] for tid in dev_val}


def build_queue(bundle: str, bundle_root: Path, tasks: Sequence[dict], split_of: Dict[str, str],
                reviewers: Sequence[str], seed: int = SEED, now: Optional[datetime] = None) -> NavQueue:
    """Queue of ALL dev/val tasks against the bundle as it is on disk now (its hash is recorded)."""
    from knowledge.okf.bundle import OKFBundle

    problems = producer_only_problems(bundle_root)
    if problems:
        raise NavLabelError(f"cannot label against '{bundle}': " + "; ".join(problems))
    b = OKFBundle(bundle_root)
    ids = list(b.concepts)
    recs = _dev_val_records(tasks, split_of)
    pairs = assign_pairs(list(recs), reviewers, seed)
    out = [_nav_task(t, split_of[tid], ids, pairs[tid], 0) for tid, t in recs.items()]
    return NavQueue(created_at=(now or datetime.now(timezone.utc)).isoformat(), bundle=bundle,
                    bundle_sha256=b.content_hash(), concept_count=len(ids), seed=seed,
                    reviewers=sorted(set(reviewers)), tasks=out)


def assign_extension(queued: Sequence[NavTask], new_ids: Sequence[str], reviewers: Sequence[str], seed: int,
                     round_no: int) -> Dict[str, List[str]]:
    """Pairs for tasks added later, keeping every reviewer and every pair as evenly loaded as possible.

    Each new task (sorted, shuffled with seed `<seed>:<round>`) goes to the pair whose two reviewers carry
    the least total load so far (then the least-used pair; ties in a seeded pair order). Deterministic.
    """
    people = sorted(set(reviewers))
    rng = random.Random(f"{seed}:{round_no}")
    ids = sorted(set(new_ids))
    rng.shuffle(ids)
    pairs = [tuple(p) for p in itertools.combinations(people, REVIEWERS_PER_TASK)]
    rng.shuffle(pairs)
    load = Counter(r for t in queued for r in t.assigned_to)
    pair_load = Counter(tuple(sorted(t.assigned_to)) for t in queued)
    out: Dict[str, List[str]] = {}
    for tid in ids:
        best = min(pairs, key=lambda p: (max(load[r] for r in p), sum(load[r] for r in p), pair_load[p]))
        out[tid] = list(best)
        load.update(best)
        pair_load[best] += 1
    return out


def extend_queue(q: NavQueue, bundle_root: Path, tasks: Sequence[dict], split_of: Dict[str, str],
                 reviewers: Sequence[str]) -> Tuple[NavQueue, List[str]]:
    """Add every dev/val task not yet in the queue (e.g. a new task approved into dev/val, WORK_PLAN C30).

    Queued tasks, their reviewers and the bundle hash stay exactly as they are; the bundle must still
    have the queue's hash. Returns the extended queue and the added task ids ([] = nothing to add).
    """
    from knowledge.okf.bundle import OKFBundle

    b = OKFBundle(bundle_root)
    if b.content_hash() != q.bundle_sha256:
        raise NavLabelError(f"bundle '{q.bundle}' changed since the queue was built ({q.bundle_sha256}); "
                            "a queue is extended only against the same frozen bundle")
    recs = _dev_val_records(tasks, split_of)
    queued = {t.task_id for t in q.tasks}
    new_ids = sorted(set(recs) - queued)
    if not new_ids:
        return q, []
    round_no = max(t.added_in for t in q.tasks) + 1
    pairs = assign_extension(q.tasks, new_ids, reviewers, q.seed, round_no)
    ids = list(b.concepts)
    added = [_nav_task(recs[tid], split_of[tid], ids, pairs[tid], round_no) for tid in new_ids]
    return q.model_copy(update={"tasks": list(q.tasks) + added}), new_ids


def reassign_all(q: NavQueue, reviewers: Sequence[str], decided_by: str, reason: str,
                 now: Optional[datetime] = None) -> NavQueue:
    """The same two reviewers on every task (C53a). Tasks, their text, candidates and the bundle hash stay.

    Only the roster, each task's `assigned_to` and the headline statistic (Cohen's kappa, one fixed pair)
    change; the previous assignment is kept in `reassignments`. The caller checks that no label exists.
    """
    pair = sorted(set(reviewers))
    if len(pair) != REVIEWERS_PER_TASK:
        raise NavLabelError(f"name exactly {REVIEWERS_PER_TASK} different reviewers, got {pair}")
    if not reason.strip() or not decided_by.strip():
        raise NavLabelError("a reassignment needs --decided-by and --reason")
    record = {"at": (now or datetime.now(timezone.utc)).isoformat(), "decided_by": decided_by, "reason": reason,
              "from_reviewers": list(q.reviewers), "to_reviewers": pair,
              "from_agreement_statistic": q.agreement_statistic, "to_agreement_statistic": "cohen_kappa",
              "previous_assignment": {t.task_id: list(t.assigned_to) for t in q.tasks}}
    data = q.model_dump()
    data.update(reviewers=pair, agreement_statistic="cohen_kappa", reassignments=list(q.reassignments) + [record])
    for t in data["tasks"]:
        t["assigned_to"] = list(pair)
    return NavQueue.model_validate(data)


def coverage(q: NavQueue, tasks: Sequence[dict], split_of: Dict[str, str]) -> Dict[str, List[str]]:
    """Dev/val tasks missing from the queue, queued tasks no longer dev/val, queued tasks whose text changed."""
    recs = _dev_val_records(tasks, split_of)
    queued = {t.task_id: t for t in q.tasks}
    return {
        "not_in_queue": sorted(set(recs) - set(queued)),
        "no_longer_dev_val": sorted(set(queued) - set(recs)),
        "changed_since_queued": sorted(tid for tid, t in queued.items()
                                       if tid in recs and t.task_sha256 and t.task_sha256 != task_sha(recs[tid])),
        "citations_changed_since_queued": sorted(tid for tid, t in queued.items()
                                                 if tid in recs and queued_evidence_sha(t) != _file_evidence_sha(recs[tid])),
    }


def _file_evidence_sha(rec: dict) -> str:
    from benchmark.audit_fixes import cited as _cited

    return evidence_sha(_cited(rec.get("source_evidence", [])))


def drift(t: "NavTask", rec: dict) -> List[str]:
    """What of a queued task differs from the task file now: 'text' and/or 'citations'."""
    out = []
    if t.task_sha256 and t.task_sha256 != task_sha(rec):
        out.append("text")
    if queued_evidence_sha(t) != _file_evidence_sha(rec):
        out.append("citations")
    return out


def load_dev_val(tasks_path: Path, splits_path: Path,
                 review_store: Optional[ReviewStore] = None) -> Tuple[List[dict], Dict[str, str]]:
    """dev/val task records and their split, from both sources E+OKF runs on:

    * the frozen pilot benchmark (`splits_v1.0.json` + `meib_phase1_tasks.json`, 36 dev/val tasks);
    * new tasks approved into dev/val (`benchmark.drafting.approved_tasks`, split from
      `split_assignments.json`, set eih-swe-v2; WORK_PLAN C30). A drafted task has no split until
      its first approval, so unapproved drafts are never included.

    Test task records are dropped as soon as they are read.
    """
    splits = json.loads(Path(splits_path).read_text(encoding="utf-8"))["splits"]
    split_of = {t: s for s in LABEL_SPLITS for t in splits.get(s, [])}
    tasks = [t for t in json.loads(Path(tasks_path).read_text(encoding="utf-8"))["tasks"] if t["task_id"] in split_of]
    if review_store is not None:
        from benchmark.drafting import approved_tasks

        for t in approved_tasks(review_store):
            if t["split"] in LABEL_SPLITS:
                if t["task_id"] in split_of:
                    raise NavLabelError(f"{t['task_id']} is both a pilot task and an approved new task")
                split_of[t["task_id"]] = t["split"]
                tasks.append(t)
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

    def save_extension(self, extended: NavQueue) -> Path:
        """Write an extended queue: every queued task, its reviewers and the bundle hash must be unchanged."""
        old = self.queue()
        keep = {k: getattr(old, k) for k in ("queue_id", "created_at", "bundle", "bundle_sha256", "concept_count",
                                              "seed", "reviewers", "reviewers_per_task", "agreement_scope",
                                              "agreement_statistic", "reassignments")}
        if any(getattr(extended, k) != v for k, v in keep.items()):
            raise NavLabelError("an extension may only add tasks; the queue header changed")
        if [t.model_dump() for t in extended.tasks[:len(old.tasks)]] != [t.model_dump() for t in old.tasks]:
            raise NavLabelError("an extension may only add tasks; a queued task or its reviewers changed")
        self.queue_path.write_text(extended.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return self.queue_path

    def reassign(self, reviewers: Sequence[str], decided_by: str, reason: str, dry_run: bool = False,
                 now: Optional[datetime] = None) -> NavQueue:
        """Give every task to the same two reviewers (C53a). Refused once any label exists (against any
        hash), or if the bundle on disk no longer has the queue's hash. Holds are not touched: they come
        from the review batches, not from the assignment."""
        q = self.check_bundle()
        existing = self.labels()
        if existing:
            raise NavLabelError(f"{len(existing)} label(s) already recorded; reassignment is allowed only "
                                "before any label")
        names = [self.review.resolve_reviewer(r) for r in reviewers]
        q2 = reassign_all(q, names, decided_by, reason, now=now)
        if not dry_run:
            self.queue_path.write_text(q2.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return q2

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

    def _task_records(self) -> Dict[str, dict]:
        """dev/val task records as in the task file now (pilot + approved new tasks)."""
        from benchmark import retrieval_labels as rl

        try:
            tasks, _ = load_dev_val(rl.TASKS_PATH, rl.SPLITS_PATH, review_store=self.review)
        except (OSError, KeyError, ValueError):
            return {}
        return {t["task_id"]: t for t in tasks}

    def holds(self, q: Optional[NavQueue] = None) -> Dict[str, str]:
        """task_id -> why it may not be labelled yet (C53, C54). A task not listed may be labelled.

        Audit fix (`fix_proposal` item `<task_id>-fix-v<n>`): the highest version governs, so a later
        corrected fix supersedes an earlier one that got a `fix` decision (history kept). Pending /
        partially approved / needs_fix: held until reviewed. Approved: held until the queue shows the fixed
        question, answer AND citations (`review.py audit-apply <task>` writes the fix and refreshes).
        Rejected: no hold from the fix.
        Task file drift (C54): a queued task whose question, answer or citations differ from the task file is
        held until `nav-refresh`, so `nav-next` never serves stale citations.
        """
        from benchmark.audit_fixes import FIX_KIND, fixed_view, governing_fix, task_of

        q = q or self.queue()
        queued = {t.task_id: t for t in q.tasks}
        out: Dict[str, str] = {}
        with_fix = sorted({task_of(i.item_id) for b in self.review.batches() for i in b.items
                           if i.kind == FIX_KIND} & set(queued))
        for tid in with_fix:
            b, i, st, superseded = governing_fix(self.review, tid)
            t = queued[tid]
            note = ("; supersedes " + ", ".join(f"{x['item_id']} ({x['status']})" for x in superseded)
                    if superseded else "")
            if st == "rejected":
                continue
            if st != "approved":
                out[tid] = f"audit fix {i.item_id} is {st} in {b.batch_id}: review it before labelling{note}"
            elif (t.query, t.reference_answer, list(t.cited_evidence)) != fixed_view(i):
                out[tid] = (f"audit fix {i.item_id} is approved but not applied: run `review.py audit-apply {tid}` "
                            f"(writes it into the task file and refreshes the queue){note}")
        recs = self._task_records()
        for tid, t in queued.items():
            if tid in out or tid not in recs:
                continue
            d = drift(t, recs[tid])
            if d:
                out[tid] = (f"the task file's {' and '.join(d)} differ from the queue: run `review.py nav-refresh` "
                            "(refused once the task has a label)")
        return out

    def next_task(self, reviewer: str) -> Optional[NavTask]:
        reviewer = self.review.resolve_reviewer(reviewer)
        q = self.check_bundle()
        done = self.current_labels(q)
        held = self.holds(q)
        return next((t for t in q.tasks if reviewer in t.assigned_to and reviewer not in done.get(t.task_id, {})
                     and t.task_id not in held), None)

    def refresh(self, tasks: Sequence[dict], split_of: Dict[str, str], dry_run: bool = False,
                only: Optional[Sequence[str]] = None) -> List[str]:
        """Update queued tasks whose question, answer or citations changed in the task file (e.g. an applied
        audit fix), if still unlabelled (C54: citations too). Returns the refreshed task ids.

        Reviewers, split, candidates and the bundle hash stay as they are. A changed task that already has a
        label is refused: its labels were made on the old text and need a decision (WORK_PLAN entry). Queued
        tasks from before C54 get their evidence hash stored (`backfilled`), citations unchanged.
        """
        q = self.check_bundle()
        recs = _dev_val_records(tasks, split_of)
        cur = self.current_labels(q)
        scope = [t for t in q.tasks if t.task_id in recs and (only is None or t.task_id in set(only))]
        changed = [t for t in scope if drift(t, recs[t.task_id])]
        labelled = [t.task_id for t in changed if cur.get(t.task_id)]
        if labelled:
            raise NavLabelError(f"{labelled} changed after being labelled; refresh refused (needs a decision)")
        backfill = {t.task_id for t in scope if t not in changed and t.evidence_sha256 is None}
        self.backfilled = sorted(backfill)
        if dry_run or not (changed or backfill):
            return [t.task_id for t in changed]
        from knowledge.okf.bundle import OKFBundle

        ids = list(OKFBundle(self.bundle_root(q.bundle)).concepts)
        new = {t.task_id: _nav_task(recs[t.task_id], t.split, ids, t.assigned_to, t.added_in) for t in changed}
        for t in changed:
            if new[t.task_id].candidates != t.candidates:
                raise NavLabelError(f"{t.task_id}: refreshing would change its concept list; refused")
        for t in q.tasks:
            if t.task_id in backfill:
                new[t.task_id] = t.model_copy(update={"evidence_sha256": evidence_sha(t.cited_evidence)})
        q2 = q.model_copy(update={"tasks": [new.get(t.task_id, t) for t in q.tasks]})
        self.queue_path.write_text(q2.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return sorted(t.task_id for t in changed)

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
        held = self.holds(q).get(task_id)
        if held:
            raise NavLabelError(f"{task_id} is on hold: {held}")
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
            "held": self.holds(q),
            "labellable_now": sorted(t.task_id for t in q.tasks if t.task_id not in self.holds(q)
                                     and len(cur.get(t.task_id, {})) < q.reviewers_per_task),
        }


    def my_progress(self, reviewer: str) -> Dict[str, object]:
        """One reviewer's own progress (counts only), never anyone else's labels."""
        reviewer = self.review.resolve_reviewer(reviewer)
        q = self.queue()
        cur = self.current_labels(q)
        held = self.holds(q)
        mine = [t.task_id for t in q.tasks if reviewer in t.assigned_to]
        done = [tid for tid in mine if reviewer in cur.get(tid, {})]
        todo = [tid for tid in mine if tid not in done]
        return {"reviewer": reviewer, "assigned": len(mine), "done": len(done),
                "open_now": sum(1 for t in todo if t not in held), "on_hold": sum(1 for t in todo if t in held),
                "minutes": round(sum(cur[tid][reviewer].minutes_spent for tid in done), 1)}


def agreement(store: NavLabelStore) -> Dict[str, object]:
    """Agreement over ALL tasks of the queue (no subset). Shown only once every task has both labels.

    Unit: one (task, concept) decision, needed / not needed, over the task's shown candidates plus any
    other concept either reviewer marked. Headline (`q.agreement_statistic`): Cohen's kappa over all
    units of all tasks when the same two reviewers label every task (C53a); otherwise Fleiss' kappa
    with 2 ratings per unit, pooled over all tasks (pairs may differ; Fleiss allows that). Also Cohen's kappa per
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
    ck = cohen_kappa([u[0] for u in units], [u[1] for u in units]) if q.agreement_statistic == "cohen_kappa" else None
    pairs = {}
    for (r1, r2), (xs, ys) in sorted(per_pair.items()):
        k = cohen_kappa(xs, ys)
        pairs[f"{r1} vs {r2}"] = {"tasks": sum(1 for t in q.tasks if sorted(cur[t.task_id]) == [r1, r2]),
                                  "units": len(xs), "kappa": None if k is None else round(k, 3)}
    return {
        "bundle": q.bundle, "bundle_sha256": q.bundle_sha256, "scope": "all tasks", "tasks": len(q.tasks),
        "units": len(units), "headline": q.agreement_statistic,
        "cohen_kappa": None if ck is None else round(ck, 3),
        "fleiss_kappa": None if fk is None else round(fk, 3),
        "pairwise_cohen_kappa": pairs,
        "mean_jaccard": round(sum(jaccard) / len(jaccard), 3),
        "none_needed_agreement": f"{none_agree}/{len(q.tasks)}",
        "categories": [NEEDED, NOT_NEEDED],
    }


# ---------------------------------------------------------------------------
# Reference sets for navigation precision / recall (ASK_ME N1, decided 2026-12-02)
# ---------------------------------------------------------------------------

PRIMARY_REFERENCE, SENSITIVITY_REFERENCE = "union", "intersection"


def reference_sets(store: NavLabelStore) -> Dict[str, Dict[str, List[str]]]:
    """Per task, the needed concepts under both references; both are always reported.

    union (primary): needed by at least one of the two reviewers. intersection (sensitivity): needed
    by both. Only once every task has both labels (same rule as agreement).
    """
    q = store.check_bundle()
    cur = store.current_labels(q)
    open_tasks = [t.task_id for t in q.tasks if len(cur.get(t.task_id, {})) < q.reviewers_per_task]
    if open_tasks:
        raise NavLabelError(f"{len(open_tasks)} task(s) still lack their labels; reference sets need all labels")
    out: Dict[str, Dict[str, List[str]]] = {}
    for t in q.tasks:
        sets = [set(lab.needed) for lab in cur[t.task_id].values()]
        out[t.task_id] = {PRIMARY_REFERENCE: sorted(set.union(*sets)),
                          SENSITIVITY_REFERENCE: sorted(set.intersection(*sets))}
    return out


def precision_recall(chosen: Sequence[str], needed: Sequence[str]) -> Dict[str, Optional[float]]:
    """Navigation precision = |chosen ∩ needed| / |chosen|, recall = |chosen ∩ needed| / |needed|.

    None where undefined (nothing chosen, or no concept needed: those tasks are reported on their own).
    """
    c, n = set(chosen), set(needed)
    hit = len(c & n)
    return {"precision": hit / len(c) if c else None, "recall": hit / len(n) if n else None}
