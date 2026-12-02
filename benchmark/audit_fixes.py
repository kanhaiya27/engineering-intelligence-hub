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
               sdlc_stage=item.sdlc_stage, task_type=item.task_type, version=FIXED_TASK_VERSION)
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
