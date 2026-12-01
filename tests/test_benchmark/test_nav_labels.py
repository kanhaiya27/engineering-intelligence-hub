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
