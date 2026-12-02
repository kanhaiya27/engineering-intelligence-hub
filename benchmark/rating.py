"""
Blind human rating of answers (M1, Step 3c): the ground truth used to CHOOSE the correctness measure.

  benchmark/data/review/rating/<batch>.json      units shown to raters: blind id, question, reference
                                                 answer, the answer to rate, the evidence lines. No
                                                 system, trial or score is stored here.
  C:/EIH_keys/<batch>_key.json (outside git)     blind id -> task, system, trial. Only its sha256 is
                                                 committed, so the mapping is fixed in advance. Held by
                                                 the key holder, never on a rater's machine. (Until
                                                 2026-11-25 keys went to C:/EIH_backups, lost with the
                                                 SSD; WORK_PLAN C42.)
  benchmark/data/review/ratings/<rater>.jsonl    append-only ratings

Each unit is rated by two different reviewers (rotating pairs), so inter-rater agreement is
measurable. Rating is refused until the key holder has checked the key against `key_sha256`
(`review.py verify-key`), which stamps `key_verified_at` in the batch file (C42). Raters judge:
  correctness 1-5     does the answer state the reference's key facts without contradicting the code?
  completeness 1-5    does it cover everything the reference needs?
  accept yes/no       would you accept this answer as correct? Extra correct detail is fine.
"""

from __future__ import annotations

import hashlib
import json
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from pydantic import BaseModel, Field

from benchmark.review import REVIEW_DIR, ReviewError, ReviewStore

RATING_DIR = REVIEW_DIR / "rating"
RATINGS_DIR = REVIEW_DIR / "ratings"
KEY_DIR = Path("C:/EIH_keys")
# Every pair of the three raters once (`raters` in reviewers.yaml; ASK_ME R3, K3 / WORK_PLAN C36, C42, C55).
# Since C55 (ASK_ME K3 b, 2026-12-02) Aayan Mehrotra rates in place of Aryan Gupta, who does no more review work.
# Batches built earlier keep the raters they record. tests/test_benchmark/test_rating.py checks this.
PAIRS = (("Avaneesh Kumar Verma", "Sanvi Bhardwaj"), ("Avaneesh Kumar Verma", "Aayan Mehrotra"),
         ("Sanvi Bhardwaj", "Aayan Mehrotra"))


class RatingUnit(BaseModel):
    blind_id: str
    query: str
    reference_answer: str
    answer: str
    evidence: List[Dict[str, object]]          # [{"file", "start_line", "end_line", "text"}]
    raters: List[str]


class RatingBatch(BaseModel):
    batch_id: str
    created_at: str
    purpose: str = "M1 correctness-measure selection (dev/val answers; blind)"
    key_sha256: str
    key_verified_at: Optional[str] = Field(
        default=None, description="Set by `review.py verify-key` once the key holder's key matches key_sha256; "
                                  "rating is refused until then")
    excluded_tasks: List[str] = Field(default_factory=list)
    exclusion_reason: str = ""
    units: List[RatingUnit]
    rater_history: List[dict] = Field(default_factory=list)   # rater changes before any rating (ASK_ME K3)


class Rating(BaseModel):
    batch_id: str
    blind_id: str
    rater: str
    correctness: int = Field(ge=1, le=5)
    completeness: int = Field(ge=1, le=5)
    accept: bool
    note: Optional[str] = None
    rated_at: str


def build_batch(trials: Sequence[dict], tasks: Dict[str, dict], evidence: Dict[str, List[dict]], batch_id: str,
                n: int = 40, seed: int = 42, key_dir: Path = KEY_DIR, out_dir: Path = RATING_DIR,
                exclude_tasks: Sequence[str] = (), exclusion_reason: str = "") -> RatingBatch:
    """Blind batch of n non-refusal trial-0 answers, spread over SDLC stage x system (seeded)."""
    from experiments.m5.human_eval import sample_rating_units

    pool = [{"task_id": t["task_id"], "system_id": t["system_id"], "trial_index": t["trial_index"],
             "sdlc_stage": t["metadata"]["sdlc_stage"], "generated_answer": t["generated_answer"]}
            for t in trials if t["trial_index"] == 0 and not t["is_grounded_refusal"]
            and t["task_id"] not in set(exclude_tasks)]
    units = sample_rating_units(pool, n=n, seed=seed)
    key = {u["blind_id"]: {"task_id": u["task_id"], "system_id": u["system_id"], "trial_index": u["trial_index"]}
           for u in units}
    key_bytes = json.dumps(key, indent=2, sort_keys=True).encode("utf-8")
    key_dir.mkdir(parents=True, exist_ok=True)
    key_path = key_dir / f"{batch_id}_key.json"
    if key_path.exists():
        raise ReviewError(f"{key_path} exists; a rating key is never rewritten")
    key_path.write_bytes(key_bytes)
    rated = []
    for k, u in enumerate(units):
        t = tasks[u["task_id"]]
        rated.append(RatingUnit(blind_id=u["blind_id"], query=t["query"], reference_answer=t["ground_truth"],
                                answer=u["generated_answer"], evidence=evidence.get(u["task_id"], []),
                                raters=list(PAIRS[(k // max(1, n // len(PAIRS))) % len(PAIRS)])))
    batch = RatingBatch(batch_id=batch_id, created_at=datetime.now(timezone.utc).isoformat(),
                        key_sha256="sha256:" + hashlib.sha256(key_bytes).hexdigest(),
                        excluded_tasks=sorted(exclude_tasks), exclusion_reason=exclusion_reason, units=rated)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{batch_id}.json").write_text(batch.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return batch


class RatingStore:
    def __init__(self, review_dir: Path = REVIEW_DIR) -> None:
        self.rating_dir = review_dir / "rating"
        self.ratings_dir = review_dir / "ratings"
        self.review = ReviewStore(review_dir)

    def batches(self) -> List[RatingBatch]:
        if not self.rating_dir.exists():
            return []
        return [RatingBatch.model_validate_json(p.read_text(encoding="utf-8")) for p in sorted(self.rating_dir.glob("*.json"))]

    def ratings(self) -> List[Rating]:
        if not self.ratings_dir.exists():
            return []
        return [Rating.model_validate_json(l) for p in sorted(self.ratings_dir.glob("*.jsonl"))
                for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]

    def batch_path(self, batch_id: str) -> Path:
        return self.rating_dir / f"{batch_id}.json"

    def verify_key(self, batch_id: str, key_path: Path, now: Optional[datetime] = None) -> RatingBatch:
        """Key holder: check the key file against key_sha256 and stamp key_verified_at (nothing else is stored)."""
        path = self.batch_path(batch_id)
        if not path.exists():
            raise ReviewError(f"no rating batch '{batch_id}'")
        batch = RatingBatch.model_validate_json(path.read_text(encoding="utf-8"))
        got = "sha256:" + hashlib.sha256(Path(key_path).read_bytes()).hexdigest()
        if got != batch.key_sha256:
            raise ReviewError(f"key does not match {batch_id}'s key_sha256; rating stays blocked")
        batch.key_verified_at = (now or datetime.now(timezone.utc)).isoformat()
        path.write_text(batch.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return batch

    def reassign_rater(self, batch_id: str, old: str, new: str, decided_by: str, reason: str,
                       dry_run: bool = False, now: Optional[datetime] = None) -> RatingBatch:
        """Give every unit `old` rates in a batch to `new` (ASK_ME K3). Allowed only while `old` has no rating
        in the batch. The units, the key and key_sha256 stay; each unit keeps its other rater and the
        slot's position; the change is recorded in `rater_history`."""
        path = self.batch_path(batch_id)
        if not path.exists():
            raise ReviewError(f"no rating batch '{batch_id}'")
        if not reason.strip() or not decided_by.strip():
            raise ReviewError("a rater change needs --decided-by and --reason")
        batch = RatingBatch.model_validate_json(path.read_text(encoding="utf-8"))
        names = {r for u in batch.units for r in u.raters}
        if old not in names:
            raise ReviewError(f"{old!r} rates nothing in {batch_id} (raters there: {sorted(names)})")
        new = self.review.resolve_rater(new)
        if new == old:
            raise ReviewError("old and new rater are the same person")
        rated = [r for r in self.ratings() if r.batch_id == batch_id and r.rater == old]
        if rated:
            raise ReviewError(f"{old} already rated {len(rated)} unit(s) in {batch_id}; slots are not moved")
        moved = [u.blind_id for u in batch.units if old in u.raters]
        clash = [u.blind_id for u in batch.units if old in u.raters and new in u.raters]
        if clash:
            raise ReviewError(f"{new} already rates {clash}; a unit needs two different raters")
        units = [u.model_copy(update={"raters": [new if r == old else r for r in u.raters]}) for u in batch.units]
        record = {"at": (now or datetime.now(timezone.utc)).isoformat(), "decided_by": decided_by, "reason": reason,
                  "from": old, "to": new, "units": moved}
        out = batch.model_copy(update={"units": units, "rater_history": list(batch.rater_history) + [record]})
        if not dry_run:
            path.write_bytes((out.model_dump_json(indent=2) + "\n").encode("utf-8"))   # LF, as committed
        return out

    def unverified(self) -> List[str]:
        return [b.batch_id for b in self.batches() if not b.key_verified_at]

    def next_unit(self, rater: str) -> Optional[tuple]:
        rater = self.review.resolve_rater(rater)
        done = {(r.batch_id, r.blind_id) for r in self.ratings() if r.rater == rater}
        for b in self.batches():
            if not b.key_verified_at:
                continue      # key not checked against key_sha256: no ratings yet
            for u in b.units:
                if rater in u.raters and (b.batch_id, u.blind_id) not in done:
                    return b, u
        return None

    def rate(self, blind_id: str, rater: str, correctness: int, completeness: int, accept: bool,
             note: Optional[str] = None, now: Optional[datetime] = None) -> Rating:
        rater = self.review.resolve_rater(rater)
        for b in self.batches():
            for u in b.units:
                if u.blind_id == blind_id:
                    if not b.key_verified_at:
                        raise ReviewError(f"batch {b.batch_id}'s key is not verified (review.py verify-key); "
                                          "no ratings until it is")
                    if rater not in u.raters:
                        raise ReviewError(f"{blind_id} is assigned to {u.raters}, not {rater}")
                    if any(r.rater == rater and r.blind_id == blind_id and r.batch_id == b.batch_id
                           for r in self.ratings()):
                        raise ReviewError(f"{rater} already rated {blind_id}")
                    rec = Rating(batch_id=b.batch_id, blind_id=blind_id, rater=rater, correctness=correctness,
                                 completeness=completeness, accept=accept, note=note,
                                 rated_at=(now or datetime.now(timezone.utc)).isoformat())
                    self.ratings_dir.mkdir(parents=True, exist_ok=True)
                    # file stem: the person's id if they have one (Aayan Mehrotra -> mehrotra), else first name
                    stem = self.review.reviewer_ids().get(rater) or rater.split()[0].lower()
                    with (self.ratings_dir / f"{stem}.jsonl").open("a", encoding="utf-8") as fh:
                        fh.write(rec.model_dump_json() + "\n")
                    return rec
        raise ReviewError(f"no rating unit '{blind_id}'")
