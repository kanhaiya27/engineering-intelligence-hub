"""Tests for the benchmark review queue (benchmark/review.py, scripts/review.py)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from benchmark.review import (
    CHECKS, Decision, EvidenceSnippet, ReviewBatch, ReviewError, ReviewItem, ReviewStore,
    calibration_agreement, cohen_kappa, fleiss_kappa, progress_report,
)

T0 = datetime(2026, 10, 6, 9, 0, tzinfo=timezone.utc)


def _item(item_id="t1", split="dev", drafted_by="claude-opus-5.5", requested_by="Avaneesh Kumar Verma", **kw):
    base = dict(item_id=item_id, kind="new_task", split=split, repository="pallets/flask", commit_sha="c" * 40,
                sdlc_stage="testing", task_type="test_generation", query="Q?", proposed_answer="A.",
                evidence=[EvidenceSnippet(file="src/a.py", start_line=1, end_line=2, text="x\ny",
                                          span_sha256="sha256:0")],
                drafted_by=drafted_by, requested_by=requested_by)
    return ReviewItem(**{**base, **kw})


@pytest.fixture
def store(tmp_path):
    (tmp_path / "reviewers.yaml").write_text(
        "reviewers:\n  - Avaneesh Kumar Verma\n  - Sanvi Bhardwaj\n  - Aryan Gupta\n", encoding="utf-8")
    return ReviewStore(tmp_path)


def _batch(store, items, batch_id="b1", purpose="review", assigned=()):
    b = ReviewBatch(batch_id=batch_id, created_at=T0.isoformat(), purpose=purpose, assigned_to=list(assigned),
                    items=items)
    store.save_batch(b)
    return b


# --- decision rules ------------------------------------------------------------------


def test_approve_needs_all_checks_and_fix_needs_note_and_failed_check():
    ok = dict(item_id="t", batch_id="b", item_sha="s", reviewer="Sanvi", minutes_spent=3, decided_at="x")
    Decision(decision="approve", checks={c: True for c in CHECKS}, **ok)
    with pytest.raises(ValidationError, match="all four checks"):
        Decision(decision="approve", checks={**{c: True for c in CHECKS}, "answer_correct": False}, **ok)
    with pytest.raises(ValidationError, match="needs a note"):
        Decision(decision="fix", checks={**{c: True for c in CHECKS}, "answer_correct": False}, **ok)
    with pytest.raises(ValidationError, match="failed check"):
        Decision(decision="reject", checks={c: True for c in CHECKS}, note="bad", **ok)


def test_no_self_approval_for_drafter_or_requester(store):
    _batch(store, [_item()])
    with pytest.raises(ReviewError, match="no self-approval"):
        store.decide("t1", "Avaneesh", "approve", minutes=2, now=T0)  # requested it
    _batch(store, [_item("t2", drafted_by="Sanvi", requested_by=None)], batch_id="b2")
    with pytest.raises(ReviewError, match="no self-approval"):
        store.decide("t2", "sanvi", "approve", minutes=2, now=T0)  # drafted it
    assert store.next_item("Avaneesh") is not None and store.next_item("Avaneesh")[1].item_id == "t2"


def test_unknown_reviewer_refused(store):
    _batch(store, [_item()])
    with pytest.raises(ReviewError, match="not exactly one reviewer"):
        store.decide("t1", "Mallory", "approve", minutes=2, now=T0)


def test_held_out_items_need_two_different_reviewers(store):
    _batch(store, [_item(split="test")])
    store.decide("t1", "Sanvi", "approve", minutes=4, now=T0)
    _, item = store.find("t1")
    assert store.status(item) == "partially_approved"
    store.decide("t1", "Sanvi", "approve", minutes=1, now=T0)  # same person again does not count twice
    assert store.status(item) == "partially_approved"
    store.decide("t1", "Aryan", "approve", minutes=5, now=T0)
    assert store.status(item) == "approved"


def test_dev_item_needs_one_review_and_reject_wins(store):
    _batch(store, [_item(), _item("t2")])
    store.decide("t1", "Sanvi", "approve", minutes=3, now=T0)
    store.decide("t2", "Aryan", "reject", failed=["answer_correct"], note="wrong line", minutes=3, now=T0)
    assert store.status(store.find("t1")[1]) == "approved"
    assert store.status(store.find("t2")[1]) == "rejected"


def test_editing_an_item_voids_old_decisions(store):
    b = _batch(store, [_item()])
    store.decide("t1", "Sanvi", "approve", minutes=3, now=T0)
    b.items[0] = b.items[0].model_copy(update={"proposed_answer": "A different answer."})
    store.save_batch(b, overwrite=True)
    assert store.status(store.find("t1")[1]) == "pending"


def test_assignment_enforced(store):
    _batch(store, [_item()], assigned=["Aryan Gupta"])
    with pytest.raises(ReviewError, match="assigned"):
        store.decide("t1", "Sanvi", "approve", minutes=2, now=T0)
    assert store.next_item("Sanvi") is None


def test_item_queued_once_and_batch_size_limit(store):
    _batch(store, [_item()])
    with pytest.raises(ReviewError, match="already queued"):
        _batch(store, [_item()], batch_id="b2")
    with pytest.raises(ValidationError):
        ReviewBatch(batch_id="x", created_at="t", purpose="review", items=[_item(f"i{n}") for n in range(26)])


def test_timer_records_minutes(store):
    _batch(store, [_item()])
    store.start("Sanvi", "t1", now=T0)
    rec = store.decide("t1", "Sanvi", "approve", now=T0 + timedelta(minutes=7, seconds=30))
    assert rec.minutes_spent == 7.5
    with pytest.raises(ReviewError, match="no timer"):
        store.decide("t1", "Aryan", "approve", now=T0)


# --- agreement -------------------------------------------------------------------------


def test_cohen_kappa_matches_sklearn():
    from sklearn.metrics import cohen_kappa_score

    a = ["approve", "approve", "fix", "reject", "approve", "fix", "approve", "reject", "approve", "approve"]
    b = ["approve", "fix", "fix", "reject", "approve", "approve", "approve", "reject", "fix", "approve"]
    assert cohen_kappa(a, b) == pytest.approx(cohen_kappa_score(a, b))
    assert cohen_kappa(["approve"] * 3, ["approve"] * 3) is None


def test_fleiss_kappa_known_value():
    # Fleiss (1971)-style check: perfect agreement -> 1; computed example vs hand calculation.
    assert fleiss_kappa([["a", "a", "a"], ["b", "b", "b"]]) == pytest.approx(1.0)
    r = [["a", "a", "b"], ["a", "b", "b"], ["a", "a", "a"], ["b", "b", "b"]]
    # P_i = [1/3, 1/3, 1, 1] -> P_bar = 2/3 ; p_a = p_b = 0.5 -> Pe = 0.5 ; kappa = (2/3-0.5)/0.5
    assert fleiss_kappa(r) == pytest.approx(1 / 3)


def test_calibration_agreement_over_all_three(store):
    items = [_item(f"c{n}", requested_by=None) for n in range(3)]
    _batch(store, items, batch_id="cal", purpose="calibration", assigned=store.reviewers())
    for rev in store.reviewers():
        for n in range(3):
            if rev == "Aryan Gupta" and n == 2:
                store.decide(f"c{n}", rev, "fix", failed=["labels_fit"], note="stage", minutes=2, now=T0)
            else:
                store.decide(f"c{n}", rev, "approve", minutes=2, now=T0)
    # calibration items stay visible until every assigned reviewer has decided
    assert store.next_item("Sanvi") is None
    out = calibration_agreement(store, "cal")
    assert out["items_rated_by_all"] == 3 and len(out["pairwise_cohen_kappa"]) == 3
    assert out["fleiss_kappa"] is not None


# --- report ------------------------------------------------------------------------------


def test_progress_report_counts_and_reject_alert(store, tmp_path):
    _batch(store, [_item(f"r{n}", requested_by=None) for n in range(4)])
    store.decide("r0", "Sanvi", "approve", minutes=5, now=T0)
    store.decide("r1", "Sanvi", "reject", failed=["question_clear"], note="vague", minutes=5, now=T0)
    store.decide("r2", "Aryan", "approve", minutes=4, now=T0)
    ask = tmp_path / "ASK_ME.md"
    ask.write_text("- [ ] D4 baseline\n- [x] done\n", encoding="utf-8")
    rep = progress_report(store, "2026-10-06", [], ask)
    assert rep["approved_total"] == 2 and rep["approved_per_stage"] == {"testing": 2}
    assert rep["reject_rate"] == 0.333 and rep["reject_alert"] is True
    assert rep["open_blockers"] == ["D4 baseline"]
    assert rep["minutes_per_reviewer"] == {"Aryan Gupta": 4.0, "Sanvi Bhardwaj": 10.0}


def test_cli_refuses_test_tasks_outside_correctness_pass(tmp_path, monkeypatch):
    import json

    from benchmark import retrieval_labels as rl
    from scripts import review as cli

    (tmp_path / "reviewers.yaml").write_text("reviewers:\n  - Sanvi\n", encoding="utf-8")
    test_id = json.loads(rl.SPLITS_PATH.read_text(encoding="utf-8"))["splits"]["test"][0]
    rc = cli.main(["--root", str(tmp_path), "import-existing", "--batch", "x", "--ids", test_id,
                   "--drafted-by", "unknown"])
    assert rc == 2 and not (tmp_path / "queue").exists()


def test_correctness_pass_queues_tasks_whose_evidence_cannot_be_shown(monkeypatch):
    import benchmark.review as rv
    import experiments.m5.manifest as mf

    def broken(*a, **k):
        raise ReviewError("pallets/flask:x.py has 10 lines; evidence ends at 99")

    monkeypatch.setattr(rv, "snippet", broken)
    monkeypatch.setattr(mf, "wave1_repository_pins", lambda: {"pallets/flask": "c" * 40})
    task = {"task_id": "t9", "repository": "pallets/flask", "sdlc_stage": "testing", "task_type": "test_generation",
            "query": "Q", "ground_truth": "A",
            "source_evidence": [{"file_path": "x.py", "line_start": 90, "line_end": 99}]}
    with pytest.raises(ReviewError):
        rv.item_from_task(task, "test", "lead_researcher")
    item = rv.item_from_task(task, "test", "lead_researcher", allow_evidence_defects=True)
    assert item.evidence == [] and item.status_note.startswith("EVIDENCE DEFECT")
    assert item.required_reviews == 2


# --- three independent reviews (R5 / D12, WORK_PLAN C37, C42) -------------------------------


def _blind(store, items, n=3, purpose="test_correctness_pass", batch_id="blind", assigned=None):
    b = ReviewBatch(batch_id=batch_id, created_at=T0.isoformat(), purpose=purpose,
                    assigned_to=list(assigned if assigned is not None else store.reviewers()),
                    reviews_required=n, items=items)
    store.save_batch(b)
    return b


def test_three_required_reviews_on_a_test_item(store):
    _blind(store, [_item(split="test", requested_by=None)])
    _, item = store.find("t1")
    store.decide("t1", "Sanvi", "approve", minutes=3, now=T0)
    store.decide("t1", "Aryan", "approve", minutes=3, now=T0)
    assert store.required_reviews(item) == 3
    assert store.status(item) == "partially_approved"                   # 2 of 3
    found = store.next_item("Avaneesh")
    assert found is not None and found[1].item_id == "t1"               # still offered to the third reviewer
    store.decide("t1", "Avaneesh", "approve", minutes=3, now=T0)
    assert store.status(item) == "approved"
    assert store.next_item("Sanvi") is None and store.next_item("Avaneesh") is None


def test_blind_batch_serves_everyone_whatever_the_others_decided(store):
    _blind(store, [_item(split="test", requested_by=None)])
    store.decide("t1", "Sanvi", "reject", failed=["answer_correct"], note="wrong", minutes=3, now=T0)
    assert store.next_item("Aryan")[1].item_id == "t1"                  # a reject does not hide it from others
    rep = progress_report(store)
    assert rep["status_counts"] == {"in_blind_review": 1}               # outcome hidden until all 3 are in
    with pytest.raises(ReviewError, match="blind batch"):
        calibration_agreement(store, "blind")


def test_repeat_and_fourth_decisions_refused(tmp_path):
    (tmp_path / "reviewers.yaml").write_text(
        "reviewers:\n  - Avaneesh Kumar Verma\n  - Sanvi Bhardwaj\n  - Aryan Gupta\n  - Extra Fixture\n",
        encoding="utf-8")
    store = ReviewStore(tmp_path)
    _blind(store, [_item(split="test", requested_by=None)])
    store.decide("t1", "Sanvi", "approve", minutes=3, now=T0)
    with pytest.raises(ReviewError, match="decides once"):
        store.decide("t1", "Sanvi", "approve", minutes=3, now=T0)
    store.decide("t1", "Aryan", "approve", minutes=3, now=T0)
    store.decide("t1", "Extra", "approve", minutes=3, now=T0)
    assert store.next_item("Avaneesh") is None
    with pytest.raises(ReviewError, match="already has its 3"):
        store.decide("t1", "Avaneesh", "approve", minutes=3, now=T0)


def test_self_approval_still_refused_in_a_blind_batch(store):
    _blind(store, [_item(split="test")])                                  # requested by Avaneesh
    with pytest.raises(ReviewError, match="no self-approval"):
        store.decide("t1", "Avaneesh", "approve", minutes=2, now=T0)
    assert store.next_item("Avaneesh") is None


def test_batch_without_the_field_behaves_as_before(store):
    _batch(store, [_item(split="test", requested_by=None)])
    _, item = store.find("t1")
    store.decide("t1", "Sanvi", "approve", minutes=3, now=T0)
    store.decide("t1", "Sanvi", "approve", minutes=3, now=T0)            # repeat allowed, counts once
    store.decide("t1", "Aryan", "approve", minutes=3, now=T0)
    assert store.required_reviews(item) == 2 and store.status(item) == "approved"
    assert store.next_item("Avaneesh") is None                           # approved: no longer offered


def test_reviews_required_never_lowers_the_held_out_default(store):
    _blind(store, [_item(split="test", requested_by=None)], n=1)
    assert store.required_reviews(store.find("t1")[1]) == 2
    with pytest.raises(ValidationError):
        ReviewBatch(batch_id="x", created_at="t", purpose="review", reviews_required=0, items=[_item("z")])


def test_three_rater_fleiss_on_a_blind_batch_hand_computed(store):
    # decisions (Avaneesh, Sanvi, Aryan): c0 A A A, c1 A A F, c2 F F F, c3 A F F
    # P_i = [1, 1/3, 1, 1/3] -> P_bar = 2/3; p_approve = 6/12, p_fix = 6/12 -> Pe = 0.5; kappa = 1/3
    items = [_item(f"c{n}", requested_by=None) for n in range(4)]
    _blind(store, items, purpose="calibration", batch_id="cal3")
    votes = {"c0": "AAA", "c1": "AAF", "c2": "FFF", "c3": "AFF"}
    for n, rev in enumerate(("Avaneesh", "Sanvi", "Aryan")):
        for cid, v in votes.items():
            if v[n] == "A":
                store.decide(cid, rev, "approve", minutes=2, now=T0)
            else:
                store.decide(cid, rev, "fix", failed=["labels_fit"], note="stage", minutes=2, now=T0)
    out = calibration_agreement(store, "cal3")
    assert out["items_rated_by_all"] == 4 and len(out["raters"]) == 3
    assert out["fleiss_kappa"] == pytest.approx(1 / 3, abs=1e-3)
    assert len(out["pairwise_cohen_kappa"]) == 3                          # 2-rater statistic still reported


def test_cli_hides_status_in_a_blind_batch(store, capsys):
    from scripts import review as cli

    _blind(store, [_item(split="test", requested_by=None)])
    assert cli.main(["--root", str(store.root), "reject", "t1", "--reviewer", "Sanvi", "--failed", "answer_correct",
                     "--note", "wrong", "--minutes", "2"]) == 0
    out = capsys.readouterr().out
    assert "in blind review" in out and "rejected" not in out
    assert cli.main(["--root", str(store.root), "next", "--reviewer", "Aryan"]) == 0
    assert "BLIND" in capsys.readouterr().out


# --- C54: team change (Aryan Gupta stops reviewing, Aayan Mehrotra re-added with id `mehrotra`) ------------

C54_ROSTER = """reviewers:
  - Avaneesh Kumar Verma
  - Sanvi Bhardwaj
  - Aayan Mehrotra
reviewer_ids:
  Aayan Mehrotra: mehrotra
former_reviewers:
  - name: Aryan Gupta
    until: '2026-12-02'
    note: no more review work
raters:
  - Avaneesh Kumar Verma
  - Sanvi Bhardwaj
  - Aryan Gupta
"""


@pytest.fixture
def c54(tmp_path):
    (tmp_path / "reviewers.yaml").write_text(C54_ROSTER, encoding="utf-8")
    return ReviewStore(tmp_path)


def test_ids_keep_aayan_and_aryan_apart_and_former_reviewers_are_refused(c54):
    assert c54.reviewers() == ["Avaneesh Kumar Verma", "Sanvi Bhardwaj", "Aayan Mehrotra"]
    assert c54.resolve_reviewer("mehrotra") == c54.resolve_reviewer("Aayan Mehrotra") == "Aayan Mehrotra"
    assert c54.resolve_reviewer("Sanvi") == "Sanvi Bhardwaj"
    with pytest.raises(ReviewError, match="'mehrotra'"):
        c54.resolve_reviewer("Aayan")                       # first name not accepted for a person with an id
    with pytest.raises(ReviewError, match="no longer reviews"):
        c54.resolve_reviewer("Aryan")
    with pytest.raises(ReviewError, match="no longer reviews"):
        c54.resolve_reviewer("Aryan Gupta")
    # blind rating keeps its own roster until a decision is made
    assert c54.raters() == ["Avaneesh Kumar Verma", "Sanvi Bhardwaj", "Aryan Gupta"]
    assert c54.resolve_rater("Aryan") == "Aryan Gupta"
    with pytest.raises(ReviewError, match="rater"):
        c54.resolve_rater("mehrotra")


def test_former_reviewer_cannot_decide_but_his_recorded_decisions_stay(store, tmp_path):
    _batch(store, [_item("h1", requested_by=None)], assigned=())
    store.decide("h1", "Aryan", "approve", minutes=1, now=T0)           # recorded while he was a reviewer
    (tmp_path / "reviewers.yaml").write_text(C54_ROSTER, encoding="utf-8")
    later = ReviewStore(tmp_path)
    assert later.status(later.find("h1")[1]) == "approved"              # history still counts
    assert [d.reviewer for d in later.decisions()] == ["Aryan Gupta"]
    _batch(later, [_item("h2", requested_by=None)], batch_id="b2")
    with pytest.raises(ReviewError, match="no longer reviews"):
        later.decide("h2", "Aryan", "approve", minutes=1)


def test_reassign_batch_keeps_history_and_refuses_after_blind_decisions(c54):
    b = ReviewBatch(batch_id="r5", created_at=T0.isoformat(), purpose="calibration", reviews_required=3,
                    assigned_to=["Avaneesh Kumar Verma", "Sanvi Bhardwaj"],
                    items=[_item("p1", requested_by=None, drafted_by="lead_researcher")])
    c54.save_batch(b)
    sha = c54.find("p1")[1].content_sha()
    with pytest.raises(ReviewError, match="needs 3"):
        c54.reassign_batch("r5", ["Avaneesh", "Sanvi"], "Avaneesh Kumar Verma", "x")
    dry = c54.reassign_batch("r5", ["Avaneesh", "Sanvi", "mehrotra"], "Avaneesh Kumar Verma", "team", dry_run=True)
    assert dry.assigned_to[-1] == "Aayan Mehrotra" and c54.batches()[0].assigned_to == b.assigned_to
    new = c54.reassign_batch("r5", ["Avaneesh", "Sanvi", "mehrotra"], "Avaneesh Kumar Verma", "team", now=T0)
    saved = c54.batches()[0]
    assert saved.assigned_to == ["Avaneesh Kumar Verma", "Sanvi Bhardwaj", "Aayan Mehrotra"] == new.assigned_to
    assert saved.assignment_history == [{"at": T0.isoformat(), "decided_by": "Avaneesh Kumar Verma", "reason": "team",
                                         "from": b.assigned_to, "to": saved.assigned_to}]
    assert c54.find("p1")[1].content_sha() == sha                       # items untouched
    c54.decide("p1", "mehrotra", "approve", minutes=1)
    with pytest.raises(ReviewError, match="only before any decision"):
        c54.reassign_batch("r5", ["Avaneesh", "Sanvi", "mehrotra"], "Avaneesh Kumar Verma", "again")
    with pytest.raises(ReviewError, match="no longer reviews"):
        c54.reassign_batch("r5", ["Aryan"], "Avaneesh Kumar Verma", "x")


def test_reassign_non_blind_batch_cannot_drop_someone_who_decided(c54):
    _batch(c54, [_item("d1", requested_by=None), _item("d2", requested_by=None)], batch_id="nb",
           assigned=["Avaneesh Kumar Verma", "Sanvi Bhardwaj"])
    c54.decide("d1", "Sanvi", "approve", minutes=1)
    with pytest.raises(ReviewError, match="cannot be removed"):
        c54.reassign_batch("nb", ["Avaneesh", "mehrotra"], "Avaneesh Kumar Verma", "x")
    out = c54.reassign_batch("nb", ["Sanvi", "mehrotra"], "Avaneesh Kumar Verma", "x")
    assert out.assigned_to == ["Sanvi Bhardwaj", "Aayan Mehrotra"] and c54.status(c54.find("d1")[1]) == "approved"


def test_requester_never_decides_and_test_drafts_need_a_second_different_approver(c54, tmp_path):
    from benchmark.drafting import assign_split

    # Aayan requested draft-r1-03 as "Aayan": the same person, so he is refused on those items
    _batch(c54, [_item("a1", requested_by="Aayan")], batch_id="r103",
           assigned=["Avaneesh Kumar Verma", "Sanvi Bhardwaj", "Aayan Mehrotra"])
    with pytest.raises(ReviewError, match="no self-approval"):
        c54.decide("a1", "mehrotra", "approve", minutes=1)
    assert c54.next_item("mehrotra") is None
    # a draft that lands in the test split: two approvals, never the requester, never the same person twice
    _batch(c54, [_item("s1", split="unassigned", requested_by="Sanvi Bhardwaj")], batch_id="r102",
           assigned=["Avaneesh Kumar Verma", "Aayan Mehrotra"])
    item = c54.find("s1")[1]
    c54.assignments_path.write_text(json.dumps({"s1": {"split": "test", "stratum": "x", "slot": 0,
                                                       "assigned_at": T0.isoformat(), "set": "eih-swe-v2"}}),
                                    encoding="utf-8")
    with pytest.raises(ReviewError, match="no self-approval"):
        c54.decide("s1", "Sanvi", "approve", minutes=1)
    c54.decide("s1", "mehrotra", "approve", minutes=1)
    assert c54.required_reviews(item) == 2 and c54.status(item) == "partially_approved"
    assert c54.next_item("mehrotra") is None                             # he cannot give the second approval
    assert c54.next_item("Avaneesh")[1].item_id == "s1"
    c54.decide("s1", "Avaneesh", "approve", minutes=1)
    assert c54.status(item) == "approved"


# --- C57: per-reviewer seeded item order --------------------------------------------------------------


def test_order_seed_gives_each_reviewer_their_own_stable_order_and_serves_every_item(store):
    items = [_item(f"t{i:02d}", requested_by=None) for i in range(12)]
    b = ReviewBatch(batch_id="ord", created_at=T0.isoformat(), purpose="fix_proposal", reviews_required=2,
                    order_seed=42, assigned_to=["Sanvi Bhardwaj", "Aryan Gupta"], items=items)
    store.save_batch(b)
    b = next(x for x in store.batches() if x.batch_id == "ord")
    s, a = [i.item_id for i in b.items_for("Sanvi Bhardwaj")], [i.item_id for i in b.items_for("Aryan Gupta")]
    assert sorted(s) == sorted(a) == [i.item_id for i in items]
    assert s != a and s != [i.item_id for i in items]                      # own order, not file order
    assert s == [i.item_id for i in b.items_for("sanvi bhardwaj")]         # stable (name case-insensitive)
    served = []
    for _ in items:                                                         # `next` follows the reviewer's order
        _, it = store.next_item("Sanvi")
        served.append(it.item_id)
        store.decide(it.item_id, "Sanvi", "approve", minutes=1, now=T0)
    assert served == s and store.next_item("Sanvi") is None
    assert store.next_item("Aryan")[1].item_id == a[0]                     # still served everything, blind


def test_batch_without_order_seed_is_written_as_before_and_keeps_file_order(store):
    b = _batch(store, [_item("t1"), _item("t2")])
    raw = json.loads((store.queue_dir / "b1.json").read_text(encoding="utf-8"))
    assert "order_seed" not in raw
    assert [i.item_id for i in b.items_for("Sanvi Bhardwaj")] == ["t1", "t2"]
