"""
Audit fixes for benchmark tasks (`fix_proposal` review items `<task_id>-fix-v<version>`; WORK_PLAN C54).

  * Which fix governs a task: the one with the highest version. A later corrected fix therefore
    supersedes an earlier one that got a `fix` decision (needs_fix); the earlier item and its decisions
    stay in the queue and the decision files as history.
  * `apply_fix` writes an APPROVED governing fix into the task file exactly as approved (question,
    answer, alternatives, labels, evidence spans), records who approved it, who applied it and when,
    keeps the previous values, then refreshes the navigation-label queue for that task. It refuses an
    unapproved fix, a held-out test task, a task already carrying the fixed text, and a task that already
    has a navigation label (its labels were made on the old text).

`human_approved_by` is left as it is: for the pilot tasks it changes only after the R5 re-review
(docs/benchmark.md §2). The fix approval is recorded in `audit_fix_history`.

Corrected proposals (WORK_PLAN C57): `queue_corrections` turns a proposals file
(`benchmark/data/review/proposals/<name>.json`) into one blind batch of `<task_id>-fix-v<next>` items. Each
correction starts from the latest proposal it corrects (`base`, bound to that item's content hash) and
changes only the fields it names; every evidence span is re-read from the pinned checkout. Held-out test
tasks are refused: corrections to them are drafted by a person, never by the tool's AI drafter
(docs/REVIEW_GUIDE_BENCHMARK.md, "Test-task fixes"). The task file takes the version of the applied fix.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from benchmark.review import ReviewBatch, ReviewError, ReviewItem, ReviewStore

FIX_KIND = "fix_proposal"
FIXED_TASK_VERSION = "1.2"
DOC_SUFFIXES = (".md", ".rst", ".txt")


def task_of(item_id: str) -> str:
    return item_id.split("-fix-", 1)[0]


def _version(item_id: str) -> Tuple[int, ...]:
    m = re.search(r"-fix-v(\d+(?:\.\d+)*)$", item_id)
    return tuple(int(x) for x in m.group(1).split(".")) if m else (0,)


def fix_version(item_id: str) -> str:
    """'1.3' for `<task>-fix-v1.3`: the task version once that fix is applied (1.2 for the first audit fixes)."""
    v = _version(item_id)
    return ".".join(map(str, v)) if v != (0,) else FIXED_TASK_VERSION


def fixes_for(store: ReviewStore, task_id: str) -> List[Tuple[ReviewBatch, ReviewItem]]:
    """Every fix proposal for the task, oldest version first (ties: batch creation time)."""
    found = [(b, i) for b in store.batches() for i in b.items if i.kind == FIX_KIND and task_of(i.item_id) == task_id]
    return sorted(found, key=lambda bi: (_version(bi[1].item_id), bi[0].created_at))


def governing_fix(store: ReviewStore, task_id: str) -> Optional[Tuple[ReviewBatch, ReviewItem, str, List[dict]]]:
    """(batch, item, status, superseded) of the fix that decides the task's hold, or None.

    The highest version governs; every earlier proposal is listed in `superseded` with its status.
    """
    found = fixes_for(store, task_id)
    if not found:
        return None
    b, i = found[-1]
    superseded = [{"item_id": x.item_id, "status": store.status(x, y)} for y, x in found[:-1]]
    return b, i, store.status(i, b), superseded


def cited(source_evidence: Sequence[dict]) -> List[str]:
    """Citations as shown to labellers: `file Lx-Ly` (or the bare file when it has no lines)."""
    return [f"{e.get('file_path')}" + (f" L{e['line_start']}-L{e.get('line_end') or e['line_start']}"
                                       if e.get("line_start") else "")
            for e in source_evidence if e.get("file_path")]


def fix_evidence(item: ReviewItem) -> List[dict]:
    """The fix's evidence spans in the task file's `source_evidence` format."""
    out = []
    for e in item.evidence:
        out.append({"evidence_type": "documentation" if e.file.lower().endswith(DOC_SUFFIXES) else "source_file",
                    "repository": item.repository, "file_path": e.file, "line_start": e.start_line,
                    "line_end": e.end_line, "excerpt": " ".join(e.text.split())[:300]})
    return out


def fixed_view(item: ReviewItem) -> Tuple[str, str, List[str]]:
    """(question, answer, citations) the task shows once the fix is applied."""
    return item.query, item.proposed_answer, cited(fix_evidence(item))


def _read(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write(path: Path, data: dict) -> None:
    # the task file's own format: 2-space indent, UTF-8 kept as is, LF, trailing newline
    Path(path).write_bytes((json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def apply_fix(task_id: str, applied_by: str, store: ReviewStore, tasks_path: Path, splits_path: Path,
              nav_store=None, dry_run: bool = False, now: Optional[datetime] = None) -> Dict[str, object]:
    """Write the approved governing fix of `task_id` into the task file, then refresh the label queue."""
    applied_by = store.resolve_reviewer(applied_by)
    gov = governing_fix(store, task_id)
    if gov is None:
        raise ReviewError(f"{task_id} has no audit fix")
    batch, item, status, superseded = gov
    if status != "approved":
        raise ReviewError(f"{item.item_id} is {status}, not approved; only an approved fix is applied")
    splits = _read(splits_path)["splits"]
    if task_id in splits.get("test", []):
        raise ReviewError(f"{task_id} is a held-out test task; audit-apply never touches the test split")
    data = _read(tasks_path)
    rec = next((t for t in data["tasks"] if t["task_id"] == task_id), None)
    if rec is None:
        raise ReviewError(f"{task_id} is not in {tasks_path}")
    new_ev = fix_evidence(item)
    if (rec["query"], rec["ground_truth"], cited(rec.get("source_evidence", []))) == fixed_view(item):
        raise ReviewError(f"{task_id} already carries {item.item_id}")
    if nav_store is not None:
        try:
            labelled = nav_store.current_labels().get(task_id)
        except ReviewError:
            labelled = None          # no navigation-label queue
        if labelled:
            raise ReviewError(f"{task_id} already has navigation label(s); applying would change the text they "
                              "were made on (needs a decision, not audit-apply)")
    decisions = store.current_decisions(item)
    approvers = sorted(r for r, d in decisions.items() if d.decision == "approve")
    approved_at = max(d.decided_at for d in decisions.values() if d.decision == "approve")
    now = now or datetime.now(timezone.utc)
    previous = {k: rec.get(k) for k in ("query", "ground_truth", "acceptable_alternatives", "source_evidence",
                                        "sdlc_stage", "task_type", "complexity", "criticality", "version")}
    rec.update(query=item.query, ground_truth=item.proposed_answer,
               acceptable_alternatives=list(item.acceptable_alternatives), source_evidence=new_ev,
               sdlc_stage=item.sdlc_stage, task_type=item.task_type, version=fix_version(item.item_id))
    for k in ("complexity", "criticality"):
        if getattr(item, k):
            rec[k] = getattr(item, k)
    rec.setdefault("audit_fix_history", []).append({
        "item_id": item.item_id, "batch_id": batch.batch_id, "item_sha": item.content_sha(),
        "drafted_by": item.drafted_by, "requested_by": item.requested_by,
        "approved_by": approvers, "approved_at": approved_at,
        "applied_by": applied_by, "applied_at": now.isoformat(),
        "superseded": superseded, "previous": previous})
    out: Dict[str, object] = {"task_id": task_id, "item_id": item.item_id, "approved_by": approvers,
                              "applied_by": applied_by, "superseded": superseded, "refreshed": []}
    if dry_run:
        return out
    _write(tasks_path, data)
    if nav_store is not None:
        try:
            nav_store.queue()
        except ReviewError:
            return out
        from benchmark.nav_labels import load_dev_val

        tasks, split_of = load_dev_val(tasks_path, splits_path, review_store=store)
        out["refreshed"] = nav_store.refresh(tasks, split_of, only=[task_id])
    return out


# ---------------------------------------------------------------------------
# Corrected proposals (C57): the next version of a fix, from the reviewers' own notes
# ---------------------------------------------------------------------------

_TEXT_FIELDS = {"query": "query", "ground_truth": "proposed_answer", "acceptable_alternatives": "acceptable_alternatives"}


def item_from_correction(base: ReviewItem, proposal: dict, version: str, drafted_by: str, requested_by: str,
                         split: str, snip=None) -> ReviewItem:
    """The corrected proposal `<task>-fix-v<version>`: `base` with only the fields the proposal names changed.

    `proposal`: `base_sha` (content hash of `base`, so the correction answers what the reviewers saw), `flagged`
    and `why` (shown to reviewers), optional `query` / `ground_truth` / `acceptable_alternatives` (each must differ
    from `base`), optional `add_evidence` ([[file, start, end], ...], appended to base's spans), or
    `no_change: true` for a re-review of the base text as it stands. Every span is re-read from the pinned checkout.
    """
    from benchmark.review import snippet

    snip = snip or snippet
    task_id = task_of(base.item_id)
    item_id = f"{task_id}-fix-v{version}"
    if _version(item_id) <= _version(base.item_id):
        raise ReviewError(f"{item_id} is not newer than its base {base.item_id}")
    if proposal.get("base_sha") != base.content_sha():
        raise ReviewError(f"{task_id}: base {base.item_id} changed since the correction was written "
                          f"({proposal.get('base_sha')} != {base.content_sha()})")
    for key in ("flagged", "why"):
        if not str(proposal.get(key, "")).strip():
            raise ReviewError(f"{task_id}: a correction must say what the reviewers flagged and what changed ('{key}')")
    changed = []
    for key, attr in _TEXT_FIELDS.items():
        if key in proposal:
            if proposal[key] == getattr(base, attr):
                raise ReviewError(f"{task_id}: '{key}' is the same as in {base.item_id}; name only changed fields")
            changed.append(key)
    spans = [(e.file, e.start_line, e.end_line) for e in base.evidence]
    add = [tuple(e) for e in proposal.get("add_evidence", [])]
    dup = [s for s in add if s in spans]
    if dup:
        raise ReviewError(f"{task_id}: evidence {dup} is already shown in {base.item_id}")
    if add:
        changed.append("evidence")
    if proposal.get("no_change") and changed:
        raise ReviewError(f"{task_id}: no_change is set but {changed} change")
    if not proposal.get("no_change") and not changed:
        raise ReviewError(f"{task_id}: the correction changes nothing; set no_change for a re-review")
    ev = [snip(base.repository, f, s, e) for f, s, e in spans + add]
    if changed:
        head = f"CORRECTED FIX v{version} of {base.item_id} ({', '.join(changed)})"
    else:
        head = f"RE-REVIEW v{version} of {base.item_id}: NO TEXT CHANGE"
    note = (f"{head}. Drafted by {drafted_by} from the human reviewers' notes only; only people approve or reject it. "
            f"Reviewers flagged: {proposal['flagged']} What changed: {proposal['why']} "
            "Approve only if the corrected task is right against the shown lines.")
    return base.model_copy(update={
        "item_id": item_id, "kind": FIX_KIND, "split": split,
        "query": proposal.get("query", base.query),
        "proposed_answer": proposal.get("ground_truth", base.proposed_answer),
        "acceptable_alternatives": list(proposal.get("acceptable_alternatives", base.acceptable_alternatives)),
        "evidence": ev, "drafted_by": drafted_by, "requested_by": requested_by, "status_note": note})


def queue_corrections(store: ReviewStore, proposals_path: Path, batch_id: str, assign: Sequence[str],
                      reviews_required: int, splits_path: Path, order_seed: Optional[int] = None, priority: int = 25,
                      dry_run: bool = False, now: Optional[datetime] = None, snip=None) -> ReviewBatch:
    """One blind batch of corrected proposals from a proposals file (see `item_from_correction`).

    Refused: a held-out test task, a base that is not the task's latest proposal, an assigned reviewer who drafted
    or requested the corrections (they could never decide), fewer reviewers than `reviews_required`.
    """
    from benchmark.review import HELD_OUT_SPLITS, ReviewBatch, is_author

    data = _read(proposals_path)
    version = str(data["version"])
    split_of = {t: s for s, ids in _read(splits_path)["splits"].items() for t in ids}
    to = list(dict.fromkeys(store.resolve_reviewer(r) for r in assign))
    if len(to) < reviews_required:
        raise ReviewError(f"{reviews_required} independent reviews need at least {reviews_required} reviewers, got {to}")
    items = []
    for task_id, prop in data["proposals"].items():
        split = split_of.get(task_id, "unassigned")
        if split in HELD_OUT_SPLITS:
            raise ReviewError(f"{task_id} is a held-out {split} task: its correction is drafted by a person, "
                              "not queued from an AI-drafted proposals file")
        _, base = store.find(prop["base"])
        if task_of(base.item_id) != task_id:
            raise ReviewError(f"{task_id}: base {base.item_id} belongs to another task")
        gov = governing_fix(store, task_id)
        if gov is None or gov[1].item_id != base.item_id:
            raise ReviewError(f"{task_id}: base {base.item_id} is not the task's latest proposal "
                              f"({gov[1].item_id if gov else 'none'})")
        items.append(item_from_correction(base, prop, version, data["drafted_by"], data["requested_by"], split, snip))
    authors = sorted({r for r in to for i in items if is_author(r, i)})
    if authors:
        raise ReviewError(f"{authors} drafted or requested these corrections and may not decide on them")
    batch = ReviewBatch(batch_id=batch_id, created_at=(now or datetime.now(timezone.utc)).isoformat(),
                        purpose=FIX_KIND, assigned_to=to, priority=priority, reviews_required=reviews_required,
                        order_seed=order_seed, items=items)
    if not dry_run:
        store.save_batch(batch)
    return batch
