"""Navigation-label queue for RQ9 (benchmark/nav_labels.py, `review.py nav-*`; WORK_PLAN C52, ASK_ME Q3).

All dev/val tasks, two of the three reviewers each (seed 42, load-balanced), kappa over all tasks,
labels tied to the frozen producer-only bundle hash, never any navigation output.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

import pytest

from benchmark.nav_labels import (
    NavLabelError, NavLabelStore, NavQueue, agreement, assign_pairs, build_queue, load_dev_val,
    producer_only_problems,
)
from core.config import settings

T0 = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)
ROSTER = ["Avaneesh Kumar Verma", "Sanvi Bhardwaj", "Aryan Gupta"]
PRODUCED = "generated:\n  by: eih_okf_producer/0.1\n  at: '2026-12-01T00:00:00Z'\n"
CONCEPTS = {
    "repositories/flask": "Repository",
    "code/flask/src/flask/app": "Python Module",
    "code/flask/src/flask/ctx": "Python Module",
    "repositories/fastapi": "Repository",
    "code/fastapi/fastapi/routing": "Python Module",
}


def _write_bundle(root: Path, extra: str = "") -> None:
    for cid, typ in CONCEPTS.items():
        p = root / f"{cid}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"---\ntype: {typ}\ntitle: {cid.rsplit('/', 1)[-1]}\ndescription: about {cid}\n{PRODUCED}{extra}"
                     f"---\n\nBody of {cid}.\n", encoding="utf-8")


def _tasks():
    tasks, splits = [], {"dev": [], "val": [], "test": []}
    for i in range(6):
        repo = "pallets/flask" if i % 2 == 0 else "fastapi/fastapi"
        tid = f"t{i}"
        tasks.append({"task_id": tid, "repository": repo, "sdlc_stage": "development", "task_type": "explanation",
                      "query": f"Q{i}?", "ground_truth": f"A{i}.",
                      "source_evidence": [{"file_path": "src/flask/ctx.py", "line_start": 3, "line_end": 9}]})
        splits["dev" if i < 4 else "val"].append(tid)
    tasks.append({"task_id": "held", "repository": "pallets/flask", "sdlc_stage": "testing", "task_type": "x",
                  "query": "SECRET TEST QUESTION", "ground_truth": "SECRET", "source_evidence": []})
    splits["test"].append("held")
    return tasks, splits


@pytest.fixture
def env(tmp_path: Path, monkeypatch):
    review = tmp_path / "review"
    review.mkdir()
    (review / "reviewers.yaml").write_text("reviewers:\n" + "".join(f"  - {r}\n" for r in ROSTER), encoding="utf-8")
    bundles = tmp_path / "bundles"
    _write_bundle(bundles / "eih_research")
    monkeypatch.setattr(settings.okf, "root", bundles)
    monkeypatch.setattr(settings.okf, "research_bundle", "eih_research")
    tasks, splits = _tasks()
    (tmp_path / "tasks.json").write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
    (tmp_path / "splits.json").write_text(json.dumps({"splits": splits}), encoding="utf-8")
    from benchmark import retrieval_labels as rl

    monkeypatch.setattr(rl, "TASKS_PATH", tmp_path / "tasks.json")
    monkeypatch.setattr(rl, "SPLITS_PATH", tmp_path / "splits.json")
    store = NavLabelStore(review, bundles_root=bundles)
    return store, bundles, tmp_path


def _queue(env) -> NavQueue:
    store, bundles, tmp = env
    tasks, split_of = load_dev_val(tmp / "tasks.json", tmp / "splits.json")
    q = build_queue("eih_research", bundles / "eih_research", tasks, split_of, ROSTER, now=T0)
    store.save_queue(q)
    return q


# --- assignment ----------------------------------------------------------------------


def test_assignment_is_two_reviewers_per_task_seeded_and_load_balanced():
    ids = [f"t{i:02d}" for i in range(36)]
    a = assign_pairs(ids, ROSTER, seed=42)
    assert set(a) == set(ids)
    assert all(len(set(p)) == 2 and set(p) <= set(ROSTER) for p in a.values())
    assert Counter(r for p in a.values() for r in p) == {r: 24 for r in ROSTER}
    assert Counter(tuple(p) for p in a.values()) == {tuple(sorted(p)): 12 for p in combinations(ROSTER, 2)}
    assert assign_pairs(list(reversed(ids)), ROSTER, seed=42) == a      # input order does not matter
    assert assign_pairs(ids, ROSTER, seed=7) != a                       # the seed does
    uneven = assign_pairs(ids[:37 - 2], ROSTER)                         # 35 tasks: loads differ by <= 1
    loads = Counter(r for p in uneven.values() for r in p).values()
    assert max(loads) - min(loads) <= 1


# --- queue ---------------------------------------------------------------------------


def test_queue_holds_all_dev_val_tasks_never_test_and_agreement_is_all_tasks(env):
    q = _queue(env)
    assert [t.task_id for t in q.tasks] == ["t0", "t1", "t2", "t3", "t4", "t5"]      # all dev/val, no subset
    assert q.agreement_scope == "all_tasks" and q.reviewers_per_task == 2 and q.seed == 42
    raw = env[0].queue_path.read_text(encoding="utf-8")
    assert "held" not in raw and "SECRET" not in raw                                # test split never enters
    assert q.bundle == "eih_research" and q.bundle_sha256.startswith("sha256:") and q.concept_count == 5
    flask = q.task("t0")
    assert flask.candidates == ["code/flask/src/flask/app", "code/flask/src/flask/ctx", "repositories/flask"]
    assert q.task("t1").candidates == ["code/fastapi/fastapi/routing", "repositories/fastapi"]
    with pytest.raises(NavLabelError, match="built once"):
        env[0].save_queue(q)
    with pytest.raises(ValueError, match="all tasks"):
        NavQueue.model_validate({**q.model_dump(), "agreement_scope": "subset"})


@pytest.mark.parametrize("extra, reason", [
    ("verified:\n- by: human:ava\n  at: '2026-12-01T00:00:00Z'\n", "verified"),
])
def test_queue_refuses_a_bundle_that_is_not_producer_only(tmp_path: Path, extra, reason):
    _write_bundle(tmp_path / "b", extra=extra)
    assert any(reason in p for p in producer_only_problems(tmp_path / "b"))


def test_queue_refuses_enriched_and_non_code_bundles(tmp_path: Path):
    _write_bundle(tmp_path / "b")
    p = tmp_path / "b" / "code" / "flask" / "src" / "flask" / "app.md"
    p.write_text(p.read_text(encoding="utf-8").replace("eih_okf_producer/0.1", "eih_enrichment/qwen2.5-coder-7b"),
                 encoding="utf-8")
    assert any("not written by the producer" in x for x in producer_only_problems(tmp_path / "b"))
    _write_bundle(tmp_path / "c")
    (tmp_path / "c" / "docs").mkdir()
    (tmp_path / "c" / "docs" / "plan.md").write_text(f"---\ntype: Project Document\n{PRODUCED}---\n\nx\n", encoding="utf-8")
    tasks, splits = _tasks()
    with pytest.raises(NavLabelError, match="cannot label"):
        build_queue("c", tmp_path / "c", tasks, {t: s for s, ids in splits.items() if s != "test" for t in ids}, ROSTER)


# --- labels tied to the bundle hash ----------------------------------------------------


def test_label_against_another_hash_is_refused(env):
    q = _queue(env)
    store = env[0]
    t = q.tasks[0]
    who = t.assigned_to[0]
    with pytest.raises(NavLabelError, match="refused"):
        store.label(t.task_id, who, ["repositories/flask"], "sha256:" + "0" * 64, minutes=2, now=T0)
    rec = store.label(t.task_id, who, ["code/flask/src/flask/ctx.md", "repositories/flask"], q.bundle_sha256,
                      minutes=2, now=T0)
    assert rec.bundle_sha256 == q.bundle_sha256 and rec.needed == ["code/flask/src/flask/ctx", "repositories/flask"]


def test_labels_refused_once_the_bundle_on_disk_changes(env):
    q = _queue(env)
    store, bundles, _ = env
    p = bundles / "eih_research" / "code" / "flask" / "src" / "flask" / "ctx.md"
    p.write_text(p.read_text(encoding="utf-8") + "changed\n", encoding="utf-8")
    t = q.tasks[0]
    with pytest.raises(NavLabelError, match="changed"):
        store.label(t.task_id, t.assigned_to[0], ["repositories/flask"], q.bundle_sha256, minutes=1, now=T0)
    with pytest.raises(NavLabelError, match="changed"):
        store.next_task(t.assigned_to[0])


def test_label_rules_assignment_once_known_concepts_and_none(env):
    q = _queue(env)
    store = env[0]
    t = q.tasks[0]
    outsider = next(r for r in ROSTER if r not in t.assigned_to)
    with pytest.raises(NavLabelError, match="assigned to"):
        store.label(t.task_id, outsider, ["repositories/flask"], q.bundle_sha256, minutes=1)
    with pytest.raises(NavLabelError, match="not concepts"):
        store.label(t.task_id, t.assigned_to[0], ["code/flask/nope"], q.bundle_sha256, minutes=1)
    with pytest.raises(NavLabelError, match="at least one"):
        store.label(t.task_id, t.assigned_to[0], [], q.bundle_sha256, minutes=1)
    with pytest.raises(NavLabelError, match="no timer"):
        store.label(t.task_id, t.assigned_to[0], ["repositories/flask"], q.bundle_sha256)
    store.label(t.task_id, t.assigned_to[0], [""], q.bundle_sha256, none_needed=True, note="general", minutes=1)
    with pytest.raises(NavLabelError, match="already labelled"):
        store.label(t.task_id, t.assigned_to[0], ["repositories/flask"], q.bundle_sha256, minutes=1)
    with pytest.raises(NavLabelError, match="not in the navigation-label queue"):
        store.label("held", t.assigned_to[0], ["repositories/flask"], q.bundle_sha256, minutes=1)


# --- agreement over all tasks ---------------------------------------------------------


def _label_all(store, q, pick):
    for t in q.tasks:
        for r in t.assigned_to:
            store.label(t.task_id, r, pick(t, r), q.bundle_sha256, minutes=1.5, now=T0)


def test_agreement_waits_for_every_task_then_covers_all_tasks(env):
    q = _queue(env)
    store = env[0]
    t = q.tasks[0]
    store.label(t.task_id, t.assigned_to[0], [t.candidates[0]], q.bundle_sha256, minutes=1)
    with pytest.raises(NavLabelError, match="still lack"):
        agreement(store)
    store.label(t.task_id, t.assigned_to[1], [t.candidates[0]], q.bundle_sha256, minutes=1)
    for t in q.tasks[1:]:
        for r in t.assigned_to:
            store.label(t.task_id, r, [t.candidates[0]], q.bundle_sha256, minutes=1)
    rep = agreement(store)
    assert rep["scope"] == "all tasks" and rep["tasks"] == 6
    assert rep["units"] == sum(len(t.candidates) for t in q.tasks)       # every candidate of every task
    assert rep["fleiss_kappa"] == 1.0 and rep["mean_jaccard"] == 1.0
    assert sum(p["tasks"] for p in rep["pairwise_cohen_kappa"].values()) == 6
    assert store.progress()["labels_done"] == 12 == store.progress()["labels_required"]


def test_agreement_counts_disagreement_and_extra_concepts(env):
    q = _queue(env)
    store = env[0]
    _label_all(store, q, lambda t, r: [t.candidates[0]] if r == t.assigned_to[0]
               else [t.candidates[-1], "code/fastapi/fastapi/routing" if "flask" in t.repository else "repositories/flask"])
    rep = agreement(store)
    assert rep["fleiss_kappa"] < 0.5 and rep["mean_jaccard"] < 0.5
    # flask tasks add one off-repository concept to their units
    assert rep["units"] == sum(len(t.candidates) + 1 for t in q.tasks)


# --- never any navigation output -------------------------------------------------------


def test_reviewers_never_see_navigation_output(env, monkeypatch, capsys):
    from knowledge.okf import navigator
    from scripts import review as cli

    def boom(*a, **k):
        raise AssertionError("navigation must never run for labelling")

    monkeypatch.setattr(navigator.OKFNavigator, "navigate", boom)
    monkeypatch.setattr(navigator.OKFNavigator, "search_only", boom)
    monkeypatch.setattr(navigator.OKFNavigator, "brief", boom)
    store, _, _ = env
    root = str(store.root)
    assert cli.main(["--root", root, "nav-build"]) == 0
    q = store.queue()
    who = q.tasks[0].assigned_to[0].split()[0]
    assert cli.main(["--root", root, "nav-next", "--reviewer", who]) == 0
    out = capsys.readouterr().out
    first = next(t for t in q.tasks if q.tasks[0].assigned_to[0] in t.assigned_to)
    assert first.query in out and q.bundle_sha256 in out and first.candidates[0] in out
    assert "navigation" not in out.lower().replace("navigation label", "")
    # the label takes the hash shown by nav-next
    assert cli.main(["--root", root, "nav-label", first.task_id, "--reviewer", who, "--concepts",
                     first.candidates[0]]) == 0
    assert store.current_labels()[first.task_id][q.tasks[0].assigned_to[0]].bundle_sha256 == q.bundle_sha256
    assert cli.main(["--root", root, "nav-kappa"]) == 2          # refused until all tasks are labelled
    assert cli.main(["--root", root, "nav-report"]) == 0


def test_nav_build_dry_run_writes_nothing(env, capsys):
    from scripts import review as cli

    store, _, _ = env
    assert cli.main(["--root", str(store.root), "nav-build", "--dry-run"]) == 0
    assert "6 dev/val tasks, 12 labels" in capsys.readouterr().out
    assert not store.queue_path.exists()


# --- extendable queue: new tasks approved into dev/val later (WORK_PLAN C30) ----------------


def _draft(store, ids_splits, approve):
    """Queue new drafted tasks; approve some (their split is pre-assigned, as assign_split would)."""
    from benchmark.review import EvidenceSnippet, ReviewBatch, ReviewItem

    items = [ReviewItem(item_id=tid, kind="new_task", split="unassigned", repository="pytest-dev/pytest",
                        commit_sha="c" * 40, sdlc_stage="testing", task_type="test_generation", query=f"New {tid}?",
                        proposed_answer=f"Answer {tid}.", evidence=[EvidenceSnippet(
                            file="src/_pytest/python.py", start_line=1, end_line=2, text="x\ny", span_sha256="sha256:0")],
                        drafted_by="claude-opus-5.5", requested_by=None) for tid in ids_splits]
    rs = store.review
    rs.save_batch(ReviewBatch(batch_id="draft-x", created_at=T0.isoformat(), purpose="review", items=items))
    rs.assignments_path.write_text(json.dumps({tid: {"split": s, "stratum": "pytest-dev/pytest|testing", "slot": i,
                                                     "assigned_at": T0.isoformat(), "set": "eih-swe-v2"}
                                               for i, (tid, s) in enumerate(ids_splits.items())}), encoding="utf-8")
    for tid in approve:
        rs.decide(tid, "Sanvi", "approve", minutes=3, now=T0)


def _bundle_with_pytest(bundles: Path):
    p = bundles / "eih_research" / "repositories" / "pytest.md"
    p.write_text(f"---\ntype: Repository\ntitle: pytest\ndescription: pytest repo\n{PRODUCED}---\n\nx\n",
                 encoding="utf-8")
    m = bundles / "eih_research" / "code" / "pytest" / "src" / "_pytest" / "python.py.md"
    m.parent.mkdir(parents=True)
    m.write_text(f"---\ntype: Python Module\ntitle: python\n{PRODUCED}---\n\nx\n", encoding="utf-8")


def test_approved_new_dev_val_tasks_are_included_unapproved_and_test_ones_are_not(env):
    store, bundles, tmp = env
    _draft(store, {"n-dev": "dev", "n-val": "val", "n-test": "test", "n-pending": "dev"}, approve=["n-dev", "n-val", "n-test"])
    tasks, split_of = load_dev_val(tmp / "tasks.json", tmp / "splits.json", review_store=store.review)
    assert {t for t in split_of if t.startswith("n-")} == {"n-dev", "n-val"}     # pending draft: no split yet
    assert sorted(split_of) == ["n-dev", "n-val", "t0", "t1", "t2", "t3", "t4", "t5"]
    _bundle_with_pytest(bundles)
    q = build_queue("eih_research", bundles / "eih_research", tasks, split_of, ROSTER, now=T0)
    new = q.task("n-dev")
    assert new.source == "eih-swe-v2" and new.candidates == ["code/pytest/src/_pytest/python.py", "repositories/pytest"]


def test_queue_extends_with_tasks_approved_later_and_keeps_queued_tasks(env, capsys):
    from scripts import review as cli

    store, bundles, tmp = env
    _bundle_with_pytest(bundles)
    assert cli.main(["--root", str(store.root), "nav-build"]) == 0
    before = store.queue()
    t = before.tasks[0]
    store.label(t.task_id, t.assigned_to[0], [t.candidates[0]], before.bundle_sha256, minutes=1, now=T0)
    assert cli.main(["--root", str(store.root), "nav-extend"]) == 0
    assert "Nothing to add: all 6" in capsys.readouterr().out
    # three new tasks are approved into dev/val after the build
    _draft(store, {"n1": "dev", "n2": "val", "n3": "dev", "n4": "test"}, approve=["n1", "n2", "n3", "n4"])
    assert cli.main(["--root", str(store.root), "nav-report"]) == 0
    out = capsys.readouterr().out
    assert '"n1"' in out and "nav-extend" in out
    assert cli.main(["--root", str(store.root), "nav-extend", "--dry-run"]) == 0
    assert len(store.queue().tasks) == 6
    assert cli.main(["--root", str(store.root), "nav-extend"]) == 0
    after = store.queue()
    assert [x.task_id for x in after.tasks] == [x.task_id for x in before.tasks] + ["n1", "n2", "n3"]
    assert [x.model_dump() for x in after.tasks[:6]] == [x.model_dump() for x in before.tasks]   # untouched
    assert all(x.added_in == 1 and len(set(x.assigned_to)) == 2 for x in after.tasks[6:])
    loads = Counter(r for x in after.tasks for r in x.assigned_to).values()
    assert max(loads) - min(loads) <= 1 and sum(loads) == 18
    assert after.bundle_sha256 == before.bundle_sha256
    assert t.task_id in store.current_labels()                  # the label made before the extension still counts
    with pytest.raises(NavLabelError, match="only add tasks"):
        changed = after.model_copy(update={"tasks": [after.tasks[1], after.tasks[0]] + list(after.tasks[2:])})
        store.save_extension(changed)


def test_extension_refused_after_the_bundle_changed_and_changed_tasks_are_reported(env):
    from benchmark.nav_labels import coverage, extend_queue

    store, bundles, tmp = env
    q = _queue(env)
    tasks, split_of = load_dev_val(tmp / "tasks.json", tmp / "splits.json")
    tasks[0] = {**tasks[0], "query": "Reworded by an audit fix?"}
    cov = coverage(q, tasks, split_of)
    assert cov == {"not_in_queue": [], "no_longer_dev_val": [], "changed_since_queued": [tasks[0]["task_id"]],
                   "citations_changed_since_queued": []}
    p = bundles / "eih_research" / "repositories" / "flask.md"
    p.write_text(p.read_text(encoding="utf-8") + "x\n", encoding="utf-8")
    with pytest.raises(NavLabelError, match="changed since the queue was built"):
        extend_queue(q, bundles / "eih_research", tasks, split_of, ROSTER)


# --- N1 (decided): union primary, intersection sensitivity --------------------------------


def test_reference_sets_report_union_and_intersection(env):
    from benchmark.nav_labels import precision_recall, reference_sets

    store = env[0]
    q = _queue(env)
    _label_all(store, q, lambda t, r: t.candidates[:2] if r == t.assigned_to[0] else t.candidates[1:2] + t.candidates[-1:])
    ref = reference_sets(store)
    t = q.tasks[0]
    assert ref[t.task_id]["union"] == sorted(set(t.candidates[:2]) | {t.candidates[-1]})
    assert ref[t.task_id]["intersection"] == [t.candidates[1]]
    assert precision_recall(["a", "b"], ["b", "c", "d"]) == {"precision": 0.5, "recall": 1 / 3}
    assert precision_recall([], ["a"]) == {"precision": None, "recall": 0.0}
    assert precision_recall(["a"], []) == {"precision": 0.0, "recall": None}


# --- C53: tasks with an open audit fix are held until the fix is resolved ------------------


def _fix(store, task, query="Fixed question?", answer="Fixed answer."):
    from benchmark.review import EvidenceSnippet, ReviewBatch, ReviewItem

    item = ReviewItem(item_id=f"{task.task_id}-fix-v1.2", kind="fix_proposal", split=task.split,
                      repository=task.repository, commit_sha="c" * 40, sdlc_stage=task.sdlc_stage,
                      task_type=task.task_type, query=query, proposed_answer=answer,
                      evidence=[EvidenceSnippet(file="src/flask/ctx.py", start_line=3, end_line=9, text="x",
                                                span_sha256="sha256:0")],
                      drafted_by="Claude Opus 5.5 (benchmark audit 2026-10-06)", requested_by="Avaneesh Kumar Verma")
    store.review.save_batch(ReviewBatch(batch_id="audit-x", created_at=T0.isoformat(), purpose="fix_proposal",
                                        items=[item]))
    return item


def test_task_with_pending_audit_fix_is_held_then_refreshed_after_the_fix(env):
    store, _, tmp = env
    q = _queue(env)
    t = q.tasks[0]
    who = t.assigned_to[0]
    _fix(store, t)
    assert "pending" in store.holds()[t.task_id]
    assert t.task_id not in store.progress()["labellable_now"]
    assert all(x.task_id != t.task_id for x in [store.next_task(who)] if x)
    with pytest.raises(NavLabelError, match="on hold"):
        store.label(t.task_id, who, [t.candidates[0]], q.bundle_sha256, minutes=1)
    # the fix is approved by someone who did not request it: still held while the queue has the old text
    store.review.decide(f"{t.task_id}-fix-v1.2", "Sanvi", "approve", minutes=2, now=T0)
    assert "not applied" in store.holds()[t.task_id]
    # a person applies the fix to the task file; nav-refresh takes it into the queue
    tasks, split_of = load_dev_val(tmp / "tasks.json", tmp / "splits.json")
    tasks = [{**x, "query": "Fixed question?", "ground_truth": "Fixed answer."} if x["task_id"] == t.task_id else x
             for x in tasks]
    raw = json.loads((tmp / "tasks.json").read_text(encoding="utf-8"))     # the task file holds the fix (C54)
    raw["tasks"] = [next((y for y in tasks if y["task_id"] == x["task_id"]), x) for x in raw["tasks"]]
    (tmp / "tasks.json").write_text(json.dumps(raw), encoding="utf-8")
    assert store.refresh(tasks, split_of, dry_run=True) == [t.task_id]
    assert store.queue().task(t.task_id).query == t.query                     # dry run wrote nothing
    assert store.refresh(tasks, split_of) == [t.task_id]
    after = store.queue().task(t.task_id)
    assert after.query == "Fixed question?" and after.assigned_to == t.assigned_to and after.candidates == t.candidates
    assert t.task_id not in store.holds()
    store.label(t.task_id, who, [t.candidates[0]], q.bundle_sha256, minutes=1)


def test_rejected_fix_releases_the_hold_and_labelled_tasks_are_never_refreshed(env):
    store, _, tmp = env
    q = _queue(env)
    t, u = q.tasks[0], q.tasks[1]
    _fix(store, t)
    store.review.decide(f"{t.task_id}-fix-v1.2", "Sanvi", "reject", failed=["answer_correct"], note="no", minutes=1)
    assert t.task_id not in store.holds()
    store.label(u.task_id, u.assigned_to[0], [u.candidates[0]], q.bundle_sha256, minutes=1)
    tasks, split_of = load_dev_val(tmp / "tasks.json", tmp / "splits.json")
    tasks = [{**x, "query": "Changed?"} if x["task_id"] == u.task_id else x for x in tasks]
    with pytest.raises(NavLabelError, match="changed after being labelled"):
        store.refresh(tasks, split_of)


# --- C53a: the same two reviewers on every task, Cohen's kappa over all tasks -----------------

PAIR = ["Avaneesh Kumar Verma", "Sanvi Bhardwaj"]


def test_reassign_gives_every_task_the_same_two_reviewers_and_keeps_everything_else(env):
    from scripts import review as cli

    store, _, _ = env
    q = _queue(env)
    _fix(store, q.tasks[0])
    holds_before = store.holds()
    before = store.queue_path.read_text(encoding="utf-8")
    assert cli.main(["--root", str(store.root), "nav-reassign", "--reviewers", "Sanvi,Avaneesh",
                     "--decided-by", "Avaneesh Kumar Verma", "--reason", "Aryan does not label", "--dry-run"]) == 0
    assert store.queue_path.read_text(encoding="utf-8") == before                  # dry run wrote nothing
    q2 = store.reassign(["Sanvi", "Avaneesh"], "Avaneesh Kumar Verma", "Aryan Gupta does not label", now=T0)
    assert store.queue() == q2
    assert q2.reviewers == PAIR and all(t.assigned_to == PAIR for t in q2.tasks)
    assert q2.agreement_statistic == "cohen_kappa" and q2.agreement_scope == "all_tasks"
    assert (q2.bundle_sha256, q2.concept_count, q2.queue_id, q2.created_at, q2.seed) == \
           (q.bundle_sha256, q.concept_count, q.queue_id, q.created_at, q.seed)
    strip = lambda t: {k: v for k, v in t.model_dump().items() if k != "assigned_to"}
    assert [strip(t) for t in q2.tasks] == [strip(t) for t in q.tasks]               # tasks, text, candidates
    rec = q2.reassignments[-1]
    assert rec["previous_assignment"] == {t.task_id: t.assigned_to for t in q.tasks}
    assert rec["from_reviewers"] == q.reviewers and rec["to_reviewers"] == PAIR
    assert store.holds() == holds_before                                             # holds unchanged
    assert store.my_progress("Sanvi") == {"reviewer": "Sanvi Bhardwaj", "assigned": 6, "done": 0, "open_now": 5,
                                          "on_hold": 1, "minutes": 0}
    assert store.my_progress("Aryan")["assigned"] == 0
    t = q2.tasks[1]
    with pytest.raises(NavLabelError, match="assigned to"):
        store.label(t.task_id, "Aryan Gupta", [t.candidates[0]], q2.bundle_sha256, minutes=1)


def test_reassign_refused_once_a_label_exists_or_with_a_wrong_roster(env):
    store, _, _ = env
    q = _queue(env)
    with pytest.raises(NavLabelError, match="exactly 2"):
        store.reassign(["Sanvi"], "Avaneesh Kumar Verma", "x")
    with pytest.raises(NavLabelError, match="--reason"):
        store.reassign(["Sanvi", "Avaneesh"], "Avaneesh Kumar Verma", " ")
    t = q.tasks[0]
    store.label(t.task_id, t.assigned_to[0], [t.candidates[0]], q.bundle_sha256, minutes=1)
    with pytest.raises(NavLabelError, match="before any label"):
        store.reassign(["Sanvi", "Avaneesh"], "Avaneesh Kumar Verma", "x")
    assert store.queue() == q


def test_cohen_kappa_is_the_headline_over_all_tasks_after_reassignment(env):
    store, _, _ = env
    _queue(env)
    q = store.reassign(["Sanvi", "Avaneesh"], "Avaneesh Kumar Verma", "two fixed reviewers", now=T0)
    with pytest.raises(ValueError, match="same two reviewers"):
        NavQueue.model_validate({**q.model_dump(), "reviewers": sorted(ROSTER), "tasks": [{
            **q.tasks[0].model_dump(), "assigned_to": ["Aryan Gupta", "Sanvi Bhardwaj"]}] + [
            t.model_dump() for t in q.tasks[1:]]})
    _label_all(store, q, lambda t, r: [t.candidates[0]] if r == PAIR[0] or t.task_id != "t0" else [t.candidates[-1]])
    rep = agreement(store)
    assert rep["headline"] == "cohen_kappa" and rep["tasks"] == 6
    pair = rep["pairwise_cohen_kappa"]
    assert list(pair) == ["Avaneesh Kumar Verma vs Sanvi Bhardwaj"] and pair[list(pair)[0]]["tasks"] == 6
    assert rep["cohen_kappa"] == pair[list(pair)[0]]["kappa"] and 0 < rep["cohen_kappa"] < 1


# --- C54: evidence refresh, audit-apply, a later corrected fix supersedes a "fix" decision ------------------


def _fixv(store, task, version="1.2", query=None, answer=None, ev=("src/flask/ctx.py", 3, 9), batch=None):
    from benchmark.review import EvidenceSnippet, ReviewBatch, ReviewItem

    item = ReviewItem(item_id=f"{task.task_id}-fix-v{version}", kind="fix_proposal", split=task.split,
                      repository=task.repository, commit_sha="c" * 40, sdlc_stage=task.sdlc_stage,
                      task_type=task.task_type, query=query or task.query,
                      proposed_answer=answer or task.reference_answer, acceptable_alternatives=["also fine"],
                      evidence=[EvidenceSnippet(file=ev[0], start_line=ev[1], end_line=ev[2], text="line a\nline b",
                                                span_sha256="sha256:0")],
                      drafted_by="Claude Opus 5.5 (benchmark audit 2026-10-06)", requested_by="Avaneesh Kumar Verma")
    store.review.save_batch(ReviewBatch(batch_id=batch or f"audit-{task.task_id}-{version}", created_at=T0.isoformat(),
                                        purpose="fix_proposal", items=[item]))
    return item


def _apply(env, task_id, who="Avaneesh", **kw):
    from benchmark.audit_fixes import apply_fix

    store, _, tmp = env
    return apply_fix(task_id, who, store.review, tmp / "tasks.json", tmp / "splits.json", nav_store=store, now=T0, **kw)


def _task_file(tmp, task_id):
    return next(t for t in json.loads((tmp / "tasks.json").read_text(encoding="utf-8"))["tasks"] if t["task_id"] == task_id)


def _set_evidence(tmp, task_id, ev):
    data = json.loads((tmp / "tasks.json").read_text(encoding="utf-8"))
    for rec in data["tasks"]:
        if rec["task_id"] == task_id:
            rec["source_evidence"] = [{"file_path": ev[0], "line_start": ev[1], "line_end": ev[2]}]
    (tmp / "tasks.json").write_text(json.dumps(data), encoding="utf-8")


def test_evidence_only_fix_holds_until_applied_then_shows_the_new_citations(env, capsys):
    from scripts import review as cli

    store, _, tmp = env
    q = _queue(env)
    t = q.tasks[0]
    assert t.evidence_sha256 and t.cited_evidence == ["src/flask/ctx.py L3-L9"]
    item = _fixv(store, t, ev=("src/flask/app.py", 10, 20))                       # question and answer unchanged
    store.review.decide(item.item_id, "Sanvi", "approve", minutes=1, now=T0)
    assert "not applied" in store.holds()[t.task_id]                              # no longer opens on approval
    with pytest.raises(NavLabelError, match="on hold"):
        store.label(t.task_id, t.assigned_to[0], [t.candidates[0]], q.bundle_sha256, minutes=1)
    before = (tmp / "tasks.json").read_text(encoding="utf-8")
    assert _apply(env, t.task_id, dry_run=True)["item_id"] == item.item_id
    assert (tmp / "tasks.json").read_text(encoding="utf-8") == before              # dry run wrote nothing
    assert cli.main(["--root", str(store.root), "audit-apply", t.task_id, "--applied-by", "Avaneesh"]) == 0
    assert "Applied" in capsys.readouterr().out
    rec = _task_file(tmp, t.task_id)
    assert rec["source_evidence"][0]["file_path"] == "src/flask/app.py" and rec["source_evidence"][0]["line_start"] == 10
    assert rec["query"] == t.query and rec["acceptable_alternatives"] == ["also fine"] and rec["version"] == "1.2"
    h = rec["audit_fix_history"][-1]
    assert h["item_id"] == item.item_id and h["approved_by"] == ["Sanvi Bhardwaj"]
    assert h["applied_by"] == "Avaneesh Kumar Verma" and h["applied_at"]
    assert h["previous"]["source_evidence"][0]["line_start"] == 3                 # previous values kept
    after = store.queue().task(t.task_id)
    assert after.cited_evidence == ["src/flask/app.py L10-L20"] and after.evidence_sha256 != t.evidence_sha256
    assert after.assigned_to == t.assigned_to and after.candidates == t.candidates
    assert t.task_id not in store.holds()
    assert store.next_task(t.assigned_to[0]).task_id == t.task_id


def test_nav_next_never_serves_stale_citations_and_refresh_updates_them_until_labelled(env):
    store, _, tmp = env
    q = _queue(env)
    t, u = q.tasks[0], q.tasks[2]
    _set_evidence(tmp, t.task_id, ("src/flask/app.py", 1, 5))
    _set_evidence(tmp, u.task_id, ("src/flask/app.py", 1, 5))
    held = store.holds()
    assert "citations" in held[t.task_id] and "citations" in held[u.task_id]
    for r in ROSTER:
        nxt = store.next_task(r)
        assert nxt is None or nxt.task_id not in (t.task_id, u.task_id)
    tasks, split_of = load_dev_val(tmp / "tasks.json", tmp / "splits.json")
    assert store.refresh(tasks, split_of, dry_run=True) == sorted([t.task_id, u.task_id])
    assert store.refresh(tasks, split_of, only=[t.task_id]) == [t.task_id]
    assert store.queue().task(t.task_id).cited_evidence == ["src/flask/app.py L1-L5"]
    assert t.task_id not in store.holds() and u.task_id in store.holds()
    # back to what was queued: open again; once labelled, a later change cannot be refreshed
    _set_evidence(tmp, u.task_id, ("src/flask/ctx.py", 3, 9))
    assert u.task_id not in store.holds()
    store.label(u.task_id, u.assigned_to[0], [u.candidates[0]], q.bundle_sha256, minutes=1)
    _set_evidence(tmp, u.task_id, ("src/flask/app.py", 7, 8))
    tasks, split_of = load_dev_val(tmp / "tasks.json", tmp / "splits.json")
    with pytest.raises(NavLabelError, match="changed after being labelled"):
        store.refresh(tasks, split_of)
    with pytest.raises(NavLabelError, match="on hold"):
        store.label(u.task_id, u.assigned_to[1], [u.candidates[0]], q.bundle_sha256, minutes=1)


def test_old_queue_entries_get_their_evidence_hash_backfilled_without_changes(env):
    store, _, tmp = env
    q = _queue(env)
    raw = json.loads(store.queue_path.read_text(encoding="utf-8"))
    for t in raw["tasks"]:
        t.pop("evidence_sha256")                                                   # a queue built before C54
    store.queue_path.write_text(json.dumps(raw), encoding="utf-8")
    assert store.holds() == {}                                                     # citations compared directly
    tasks, split_of = load_dev_val(tmp / "tasks.json", tmp / "splits.json")
    assert store.refresh(tasks, split_of) == [] and len(store.backfilled) == 6
    assert [t.model_dump() for t in store.queue().tasks] == [t.model_dump() for t in q.tasks]


def test_audit_apply_refuses_unapproved_test_split_and_already_applied(env):
    from benchmark.review import ReviewError

    store, _, tmp = env
    q = _queue(env)
    t, u, v = q.tasks[0], q.tasks[1], q.tasks[2]
    item = _fixv(store, t, answer="Fixed answer.")
    with pytest.raises(ReviewError, match="pending, not approved"):
        _apply(env, t.task_id)
    store.review.decide(item.item_id, "Sanvi", "fix", failed=["answer_correct"], note="still wrong", minutes=1)
    with pytest.raises(ReviewError, match="needs_fix, not approved"):
        _apply(env, t.task_id)
    with pytest.raises(ReviewError, match="no audit fix"):
        _apply(env, u.task_id)
    fx = _fixv(store, v, answer="Other answer.")
    store.review.decide(fx.item_id, "Aryan", "approve", minutes=1)
    splits = json.loads((tmp / "splits.json").read_text(encoding="utf-8"))
    splits["splits"]["test"].append(v.task_id)
    (tmp / "splits.json").write_text(json.dumps(splits), encoding="utf-8")
    before = (tmp / "tasks.json").read_text(encoding="utf-8")
    with pytest.raises(ReviewError, match="held-out test task"):
        _apply(env, v.task_id)
    assert (tmp / "tasks.json").read_text(encoding="utf-8") == before
    splits["splits"]["test"].remove(v.task_id)
    (tmp / "splits.json").write_text(json.dumps(splits), encoding="utf-8")
    _apply(env, v.task_id)
    assert _task_file(tmp, v.task_id)["ground_truth"] == "Other answer."
    assert store.queue().task(v.task_id).reference_answer == "Other answer."
    with pytest.raises(ReviewError, match="already carries"):
        _apply(env, v.task_id)


def test_audit_apply_refused_when_the_task_already_has_a_navigation_label(env):
    from benchmark.review import ReviewError

    store, _, tmp = env
    q = _queue(env)
    t = q.tasks[3]
    store.label(t.task_id, t.assigned_to[0], [t.candidates[0]], q.bundle_sha256, minutes=1)
    fx = _fixv(store, t, answer="Later fix.")
    store.review.decide(fx.item_id, "Sanvi", "approve", minutes=1)
    before = (tmp / "tasks.json").read_text(encoding="utf-8")
    with pytest.raises(ReviewError, match="already has navigation label"):
        _apply(env, t.task_id)
    assert (tmp / "tasks.json").read_text(encoding="utf-8") == before


def test_later_approved_fix_supersedes_an_earlier_fix_decision_and_keeps_history(env):
    store, _, tmp = env
    q = _queue(env)
    t = q.tasks[0]
    v12 = _fixv(store, t, answer="First try.")
    store.review.decide(v12.item_id, "Sanvi", "fix", failed=["answer_correct"], note="cite L5", minutes=1)
    assert "needs_fix" in store.holds()[t.task_id]
    v13 = _fixv(store, t, version="1.3", answer="Second try.", ev=("src/flask/ctx.py", 5, 9))
    held = store.holds()[t.task_id]
    assert "v1.3 is pending" in held and f"supersedes {v12.item_id} (needs_fix)" in held
    store.review.decide(v13.item_id, "Aryan", "approve", minutes=1)
    assert "not applied" in store.holds()[t.task_id]
    out = _apply(env, t.task_id)
    assert out["item_id"] == v13.item_id and out["superseded"] == [{"item_id": v12.item_id, "status": "needs_fix"}]
    assert t.task_id not in store.holds()
    assert store.queue().task(t.task_id).reference_answer == "Second try."
    assert _task_file(tmp, t.task_id)["audit_fix_history"][-1]["superseded"][0]["item_id"] == v12.item_id
    assert store.review.status(v12) == "needs_fix"                                 # the old decision is untouched
    assert len(store.review.decisions()) == 2


# --- C57: corrected proposals (next version) from the reviewers' notes, one blind batch --------------------


def _snip(repo, f, s, e):
    from benchmark.review import EvidenceSnippet

    return EvidenceSnippet(file=f, start_line=s, end_line=e, text=f"{f}:{s}-{e}", span_sha256="sha256:x")


def _proposals(tmp, entries, name="corr.json"):
    path = tmp / name
    path.write_text(json.dumps({"version": "1.3", "drafted_by": "Claude Opus 5.5 (test drafter)",
                                "requested_by": "Avaneesh Kumar Verma", "proposals": entries}), encoding="utf-8")
    return path


def _queue_corr(env, path, to=("Sanvi", "Aryan"), **kw):
    from benchmark.audit_fixes import queue_corrections

    store, _, tmp = env
    return queue_corrections(store.review, path, kw.pop("batch_id", "r6"), list(to), kw.pop("n", 2),
                             tmp / "splits.json", order_seed=42, now=T0, snip=_snip, **kw)


def test_correction_changes_only_named_fields_and_unlocks_through_audit_apply_as_v13(env):
    store, _, tmp = env
    q = _queue(env)
    t, u = q.tasks[0], q.tasks[1]
    v12 = _fixv(store, t, answer="First try.")
    store.review.decide(v12.item_id, "Sanvi", "fix", failed=["answer_correct"], note="remove X", minutes=1)
    w12 = _fixv(store, u, answer="Fine.")
    store.review.decide(w12.item_id, "Sanvi", "approve", minutes=1)
    _apply(env, u.task_id)                                                         # u carries its approved v1.2
    path = _proposals(tmp, {
        t.task_id: {"base": v12.item_id, "base_sha": v12.content_sha(), "flagged": "X is unsupported.",
                    "why": "Removed X.", "ground_truth": "Second try.", "add_evidence": [["src/flask/app.py", 1, 4]]},
        u.task_id: {"base": w12.item_id, "base_sha": w12.content_sha(), "flagged": "old text only.",
                    "why": "Nothing left.", "no_change": True}})
    b = _queue_corr(env, path)
    assert b.blind and b.reviews_required == 2 and b.order_seed == 42 and b.purpose == "fix_proposal"
    assert b.assigned_to == ["Sanvi Bhardwaj", "Aryan Gupta"]
    v13, w13 = b.items
    assert v13.item_id == f"{t.task_id}-fix-v1.3" and v13.proposed_answer == "Second try."
    assert (v13.query, v13.acceptable_alternatives) == (v12.query, v12.acceptable_alternatives)   # untouched
    assert [(e.file, e.start_line) for e in v13.evidence] == [("src/flask/ctx.py", 3), ("src/flask/app.py", 1)]
    assert "CORRECTED FIX v1.3" in v13.status_note and "only people approve or reject" in v13.status_note
    assert (w13.query, w13.proposed_answer, w13.acceptable_alternatives) == (w12.query, w12.proposed_answer,
                                                                          w12.acceptable_alternatives)
    assert [(e.file, e.start_line, e.end_line) for e in w13.evidence] == [(e.file, e.start_line, e.end_line)
                                                                          for e in w12.evidence]
    assert "NO TEXT CHANGE" in w13.status_note
    assert "on hold" not in str(store.holds().get(u.task_id, "")) and u.task_id in store.holds()   # re-held: pending
    with pytest.raises(Exception, match="no self-approval"):
        store.review.decide(v13.item_id, "Avaneesh", "approve", minutes=1)        # requester never decides
    store.review.decide(v13.item_id, "Sanvi", "approve", minutes=1)
    assert "partially_approved" in store.holds()[t.task_id]                       # one approval is not enough
    store.review.decide(v13.item_id, "Aryan", "approve", minutes=1)
    assert "not applied" in store.holds()[t.task_id]
    out = _apply(env, t.task_id)
    assert out["item_id"] == v13.item_id and out["superseded"] == [{"item_id": v12.item_id, "status": "needs_fix"}]
    rec = _task_file(tmp, t.task_id)
    assert rec["version"] == "1.3" and rec["ground_truth"] == "Second try."
    assert t.task_id not in store.holds() and store.queue().task(t.task_id).reference_answer == "Second try."
    for r in ("Sanvi", "Aryan"):                                                   # unchanged text: approval releases it
        store.review.decide(w13.item_id, r, "approve", minutes=1)
    assert u.task_id not in store.holds()


@pytest.mark.parametrize("change, match", [
    ({"base_sha": "sha256:old"}, "changed since"),
    ({"query": None}, "same as in"),                     # None -> filled with the base's own query below
    ({}, "changes nothing"),
    ({"no_change": True, "ground_truth": "New."}, "no_change is set"),
    ({"add_evidence": [["src/flask/ctx.py", 3, 9]]}, "already shown"),
    ({"flagged": " "}, "what the reviewers flagged"),
])
def test_correction_refuses_stale_base_noop_and_duplicate_changes(env, change, match):
    from benchmark.review import ReviewError

    store, _, tmp = env
    t = _queue(env).tasks[0]
    v12 = _fixv(store, t)
    entry = {"base": v12.item_id, "base_sha": v12.content_sha(), "flagged": "F.", "why": "W.", **change}
    if "query" in change:
        entry["query"] = v12.query
    with pytest.raises(ReviewError, match=match):
        _queue_corr(env, _proposals(tmp, {t.task_id: entry}))
    assert not (store.review.queue_dir / "r6.json").exists()


def test_corrections_refuse_test_tasks_old_bases_requesters_and_too_few_reviewers(env, capsys):
    from benchmark.review import ReviewError
    from scripts import review as cli

    store, _, tmp = env
    t = _queue(env).tasks[0]
    v12 = _fixv(store, t)
    ok = {"base": v12.item_id, "base_sha": v12.content_sha(), "flagged": "F.", "why": "W.", "ground_truth": "New."}
    with pytest.raises(ReviewError, match="held-out test task"):
        _queue_corr(env, _proposals(tmp, {"held": dict(ok)}))
    with pytest.raises(ReviewError, match="may not decide"):
        _queue_corr(env, _proposals(tmp, {t.task_id: ok}), to=("Avaneesh", "Sanvi"))
    with pytest.raises(ReviewError, match="at least 2 reviewers"):
        _queue_corr(env, _proposals(tmp, {t.task_id: ok}), to=("Sanvi",))
    path = _proposals(tmp, {t.task_id: ok})
    args = ["--root", str(store.root), "queue-corrections", "--proposals", str(path), "--batch", "r6", "--to",
            "Sanvi,Aryan", "--reviews-required", "2", "--order-seed", "42", "--dry-run"]
    from benchmark import review as rv

    real = rv.snippet
    rv.snippet = _snip
    try:
        assert cli.main(args) == 0
        assert "Dry run" in capsys.readouterr().out and not (store.review.queue_dir / "r6.json").exists()
        _queue_corr(env, path)
        with pytest.raises(ReviewError, match="not the task's latest proposal"):
            _queue_corr(env, path, batch_id="r6b")                                  # v1.3 now governs
    finally:
        rv.snippet = real
