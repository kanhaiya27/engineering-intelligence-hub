"""
Review queue command line (docs/REVIEW_GUIDE_BENCHMARK.md; navigation labels: docs/REVIEW_GUIDE.md).

Reviewer commands (one command per decision):
  python scripts/review.py next    --reviewer Sanvi              show your next item, start its timer
  python scripts/review.py approve <task_id> --reviewer Sanvi    all four checks pass
  python scripts/review.py fix     <task_id> --reviewer Sanvi --failed answer_correct --note "..."
  python scripts/review.py reject  <task_id> --reviewer Sanvi --failed question_clear --note "..."

Lead commands:
  python scripts/review.py report  [--day 2026-10-06] [--json]   daily progress report
  python scripts/review.py kappa   <batch_id>                    day-one calibration agreement
  python scripts/review.py verify-key --batch <id> --key <path>  key holder: unlock blind rating
  python scripts/review.py import-existing --batch <id> --purpose calibration --ids a,b,c
        --drafted-by "<who wrote them>" [--assign all]           queue existing dev/val tasks

Navigation labels (RQ9, WORK_PLAN C52; docs/REVIEW_GUIDE.md):
  python scripts/review.py nav-next  --reviewer Sanvi            your next task + the bundle's concepts
  python scripts/review.py nav-label <task_id> --reviewer Sanvi --concepts code/flask/src/flask/ctx.py,...
  python scripts/review.py nav-label <task_id> --reviewer Sanvi --none --note "why"
  python scripts/review.py nav-build [--dry-run]                 lead: queue ALL dev/val tasks, once
  python scripts/review.py nav-extend [--dry-run]                lead: add tasks approved into dev/val later
  python scripts/review.py nav-refresh [--dry-run]               lead: take an applied audit fix into the queue
  python scripts/review.py nav-progress --reviewer Sanvi        your own progress (counts only)
  python scripts/review.py nav-reassign --reviewers A,B --decided-by .. --reason .. [--dry-run]
                                                                 lead: same two reviewers on every task (before any label)
  python scripts/review.py nav-report | nav-kappa | nav-reference
        lead: progress + coverage / agreement (all tasks) / union + intersection reference sets

Audit fixes and roster (WORK_PLAN C54):
  python scripts/review.py audit-apply <task_id> --applied-by Avaneesh [--dry-run]
                                                                 lead: write an APPROVED fix into the task file
  python scripts/review.py queue-corrections --proposals <file> --batch <id> --to A,B --reviews-required 2
        [--order-seed 42] [--priority 13] [--dry-run]           lead: one blind batch of corrected fixes (C57)
  python scripts/review.py reassign-batch --batch <id> --to A,B --decided-by .. --reason .. [--dry-run]
  python scripts/review.py reassign-rater --batch <id> --from NAME --to NAME --decided-by .. --reason ..
        [--dry-run]                                              lead: move a rater's blind-rating slots (before any rating)
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from benchmark.review import (  # noqa: E402
    CHECKS, ReviewBatch, ReviewError, ReviewStore, calibration_agreement, item_from_task, progress_report,
)

CHECK_HELP = ", ".join(CHECKS)


def show(batch, item, store: ReviewStore) -> str:
    done = store.current_decisions(item)
    out = [
        "=" * 78,
        f"{item.item_id}   batch {batch.batch_id}   split {store.effective_split(item)}   "
        f"needs {store.required_reviews(item, batch)} review(s), has {len(done)}"
        + ("   BLIND: review independently; others' decisions are hidden" if batch.blind else ""),
        f"repository {item.repository} @ {item.commit_sha[:12]}   ({item.status_note})",
        f"labels: stage={item.sdlc_stage}  type={item.task_type}  complexity={item.complexity}  "
        f"criticality={item.criticality}",
        "-" * 78, "QUESTION", item.query, "", "PROPOSED ANSWER", item.proposed_answer,
    ]
    if item.acceptable_alternatives:
        out += ["", "ALSO ACCEPTED"] + [f"  - {a}" for a in item.acceptable_alternatives]
    if not item.evidence:
        out += ["", "EVIDENCE  (none can be shown - see the note above)"]
    for e in item.evidence:
        out += ["", f"EVIDENCE  {e.file}  lines {e.start_line}-{e.end_line}"]
        out += [f"{n:>6} | {line}" for n, line in enumerate(e.text.splitlines(), start=e.start_line)]
    out += ["-" * 78, f"Check: {CHECK_HELP}",
            f"Then:  approve {item.item_id}  |  fix/reject {item.item_id} --failed <checks> --note \"...\""]
    return "\n".join(out)


def show_nav(task, q, store) -> str:
    """A navigation-label task: the task and the bundle's concepts. Never any navigation output."""
    from knowledge.okf.bundle import OKFBundle

    b = OKFBundle(store.bundle_root(q.bundle))
    out = [
        "=" * 78,
        f"NAVIGATION LABEL {task.task_id}   split {task.split}   labelled by 2 people, independently (blind)",
        f"bundle {q.bundle} @ {q.bundle_sha256}",
        f"repository {task.repository}   stage={task.sdlc_stage}  type={task.task_type}",
        "-" * 78, "QUESTION", task.query, "", "REFERENCE ANSWER", task.reference_answer,
    ]
    if task.cited_evidence:
        out += ["", "THE TASK CITES"] + [f"  - {e}" for e in task.cited_evidence]
    out += ["", f"CONCEPTS OF {task.repository} IN THE BUNDLE ({len(task.candidates)}; open "
            f"okf_bundles/{q.bundle}/<id>.md to read one; any other concept id of the bundle is also accepted)"]
    for cid in task.candidates:
        c = b.get(cid)
        desc = " ".join((c.doc.description or "").split()) if c else ""
        out.append(f"  {cid}" + (f"   - {desc[:110]}" if desc else ""))
    out += ["-" * 78,
            "Mark every concept a person would need to read to answer the question (not merely related ones).",
            f"Then:  nav-label {task.task_id} --concepts <id>,<id>   |   nav-label {task.task_id} --none --note \"why\""]
    return "\n".join(out)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="cmd", required=True)

    n = sub.add_parser("next")
    n.add_argument("--reviewer", required=True)
    n.add_argument("--batch")
    for name in ("approve", "fix", "reject"):
        d = sub.add_parser(name)
        d.add_argument("item_id")
        d.add_argument("--reviewer", required=True)
        d.add_argument("--note", default=None)
        d.add_argument("--failed", default="", help=f"comma list of failed checks: {CHECK_HELP}")
        d.add_argument("--minutes", type=float, default=None, help="time spent, if you did not use `next`")
    rn = sub.add_parser("rate-next")
    rn.add_argument("--reviewer", required=True)
    rt = sub.add_parser("rate")
    rt.add_argument("blind_id")
    rt.add_argument("--reviewer", required=True)
    rt.add_argument("--correctness", type=int, required=True, choices=range(1, 6))
    rt.add_argument("--completeness", type=int, required=True, choices=range(1, 6))
    rt.add_argument("--accept", required=True, choices=["yes", "no"])
    rt.add_argument("--note", default=None)
    vk = sub.add_parser("verify-key", help="key holder: check a rating key against the batch's key_sha256")
    vk.add_argument("--batch", required=True)
    vk.add_argument("--key", required=True, help="path of the key file (kept outside the repo)")
    r = sub.add_parser("report")
    r.add_argument("--day", default=None)
    r.add_argument("--json", action="store_true")
    k = sub.add_parser("kappa")
    k.add_argument("batch_id")
    imp = sub.add_parser("import-existing")
    imp.add_argument("--batch", required=True)
    imp.add_argument("--purpose", default="review", choices=["calibration", "review", "test_correctness_pass"])
    imp.add_argument("--ids", required=True)
    imp.add_argument("--drafted-by", required=True)
    imp.add_argument("--requested-by", default=None)
    imp.add_argument("--assign", default="", help="comma list of reviewers, or 'all'")
    nn = sub.add_parser("nav-next")
    nn.add_argument("--reviewer", required=True)
    nl = sub.add_parser("nav-label")
    nl.add_argument("task_id")
    nl.add_argument("--reviewer", required=True)
    nl.add_argument("--concepts", default="", help="comma list of needed concept ids")
    nl.add_argument("--none", action="store_true", help="no concept of the bundle is needed")
    nl.add_argument("--note", default=None)
    nl.add_argument("--minutes", type=float, default=None, help="time spent, if you did not use `nav-next`")
    nb = sub.add_parser("nav-build")
    nb.add_argument("--bundle", default=None, help="default: settings.okf.research_bundle (eih_research)")
    nb.add_argument("--dry-run", action="store_true", help="print the assignment, write nothing")
    ne = sub.add_parser("nav-extend")
    ne.add_argument("--dry-run", action="store_true", help="print what would be added, write nothing")
    nr = sub.add_parser("nav-refresh")
    nr.add_argument("--dry-run", action="store_true", help="list changed unlabelled tasks, write nothing")
    np_ = sub.add_parser("nav-progress", help="your own navigation-label progress (counts only)")
    np_.add_argument("--reviewer", required=True)
    na = sub.add_parser("nav-reassign", help="lead: the same two reviewers on every task, only before any label")
    na.add_argument("--reviewers", required=True, help="comma list of exactly two reviewers")
    na.add_argument("--decided-by", required=True)
    na.add_argument("--reason", required=True)
    na.add_argument("--dry-run", action="store_true")
    aa = sub.add_parser("audit-apply", help="lead: write an APPROVED audit fix into the task file, refresh the queue")
    aa.add_argument("task_id")
    aa.add_argument("--applied-by", required=True)
    aa.add_argument("--dry-run", action="store_true")
    qc = sub.add_parser("queue-corrections", help="lead: queue corrected fix proposals as one blind batch (C57)")
    qc.add_argument("--proposals", required=True, help="benchmark/data/review/proposals/<name>.json")
    qc.add_argument("--batch", required=True)
    qc.add_argument("--to", required=True, help="comma list of reviewers who decide (each blind)")
    qc.add_argument("--reviews-required", type=int, required=True)
    qc.add_argument("--order-seed", type=int, default=None, help="per-reviewer random item order")
    qc.add_argument("--priority", type=int, default=25)
    qc.add_argument("--dry-run", action="store_true")
    rb = sub.add_parser("reassign-batch", help="lead: change who may decide a batch (history kept)")
    rb.add_argument("--batch", required=True)
    rb.add_argument("--to", required=True, help="comma list of active reviewers")
    rb.add_argument("--decided-by", required=True)
    rb.add_argument("--reason", required=True)
    rb.add_argument("--dry-run", action="store_true")
    rr = sub.add_parser("reassign-rater", help="lead: give one rater's units in a rating batch to another (no rating yet)")
    rr.add_argument("--batch", required=True)
    rr.add_argument("--from", dest="old", required=True, help="the name exactly as recorded in the batch")
    rr.add_argument("--to", dest="new", required=True)
    rr.add_argument("--decided-by", required=True)
    rr.add_argument("--reason", required=True)
    rr.add_argument("--dry-run", action="store_true")
    sub.add_parser("nav-report")
    sub.add_parser("nav-kappa")
    sub.add_parser("nav-reference")
    args = p.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):   # Windows consoles default to cp1252
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    store = ReviewStore(Path(args.root)) if args.root else ReviewStore()
    try:
        if args.cmd == "next":
            found = store.next_item(args.reviewer, args.batch)
            if not found:
                print("Nothing left for you in the queue.")
                return 0
            batch, item = found
            store.start(args.reviewer, item.item_id)
            print(show(batch, item, store))
        elif args.cmd in ("approve", "fix", "reject"):
            failed = [c.strip() for c in args.failed.split(",") if c.strip()]
            rec = store.decide(args.item_id, args.reviewer, args.cmd, failed=failed, note=args.note,
                               minutes=args.minutes)
            batch, item = store.find(args.item_id)
            state = (store.status(item, batch) if store.blind_complete(item, batch)
                     else "in blind review (outcome hidden until all independent reviews are in)")
            print(f"Recorded: {rec.reviewer} {rec.decision} {rec.item_id} ({rec.minutes_spent} min). "
                  f"Item is now {state}.")
        elif args.cmd in ("rate-next", "rate"):
            from benchmark.rating import RatingStore

            rs = RatingStore(Path(args.root)) if args.root else RatingStore()
            if args.cmd == "rate-next":
                found = rs.next_unit(args.reviewer)
                if not found:
                    blocked = rs.unverified()
                    print("No answers left for you to rate." + (
                        f" Blocked until the key holder runs verify-key: {', '.join(blocked)}." if blocked else ""))
                    return 0
                b, u = found
                out = ["=" * 78, f"RATE {u.blind_id}   (batch {b.batch_id}; you do not see which system wrote it)",
                       "-" * 78, "QUESTION", u.query, "", "REFERENCE ANSWER", u.reference_answer, "",
                       "ANSWER TO RATE", u.answer]
                for e in u.evidence:
                    out += ["", f"EVIDENCE  {e['file']}  lines {e['start_line']}-{e['end_line']}"]
                    out += [f"{n:>6} | {line}" for n, line in enumerate(str(e["text"]).splitlines(),
                                                                         start=int(e["start_line"]))]
                out += ["-" * 78, "correctness 1-5: states the reference's key facts without contradicting the code?",
                        "completeness 1-5: covers everything the reference needs?  accept: would you accept it as correct?",
                        f"Then: rate {u.blind_id} --correctness N --completeness N --accept yes|no"]
                print("\n".join(out))
            else:
                rec = rs.rate(args.blind_id, args.reviewer, args.correctness, args.completeness,
                              args.accept == "yes", args.note)
                print(f"Recorded rating of {rec.blind_id} by {rec.rater}.")
        elif args.cmd == "verify-key":
            from benchmark.rating import RatingStore

            rs = RatingStore(Path(args.root)) if args.root else RatingStore()
            b = rs.verify_key(args.batch, Path(args.key))
            print(f"Key matches {b.key_sha256}. {b.batch_id} key_verified_at = {b.key_verified_at}; rating is open.")
        elif args.cmd == "report":
            ledgers = sorted((REPO_ROOT / "experiments" / "results" / "queue").glob("*/*/results.jsonl"))
            rep = progress_report(store, args.day, ledgers, REPO_ROOT / "ASK_ME.md")
            if args.json:
                print(json.dumps(rep, indent=2))
            else:
                for key, val in rep.items():
                    print(f"{key:28} {val}")
                if rep["reject_alert"]:
                    print("\nALERT: reject rate above 30% - fix the drafting prompt; do not loosen approval.")
        elif args.cmd.startswith("nav-"):
            from collections import Counter

            from benchmark import retrieval_labels as rl
            from benchmark.nav_labels import (
                NavLabelStore, agreement, build_queue, coverage, extend_queue, load_dev_val, reference_sets,
            )

            def dev_val():   # pilot dev/val + new tasks approved into dev/val (WORK_PLAN C30)
                return load_dev_val(rl.TASKS_PATH, rl.SPLITS_PATH, review_store=store)

            ns = NavLabelStore(Path(args.root)) if args.root else NavLabelStore()
            if args.cmd == "nav-next":
                task = ns.next_task(args.reviewer)
                if not task:
                    print("No navigation labels left for you.")
                    return 0
                q = ns.check_bundle()
                ns.start(args.reviewer, task.task_id, q.bundle_sha256)
                print(show_nav(task, q, ns))
            elif args.cmd == "nav-label":
                s = ns.session(args.reviewer)
                q = ns.queue()
                # the hash the reviewer was shown (nav-next); without a timer, the queue's own hash
                sha = s["bundle_sha256"] if s and s.get("task_id") == args.task_id else q.bundle_sha256
                rec = ns.label(args.task_id, args.reviewer, args.concepts.split(","), sha, none_needed=args.none,
                               note=args.note, minutes=args.minutes)
                what = "no concept needed" if rec.none_needed else f"{len(rec.needed)} concept(s)"
                print(f"Recorded: {rec.reviewer} labelled {rec.task_id} ({what}, {rec.minutes_spent} min) "
                      f"against {rec.bundle_sha256[:19]}.")
            elif args.cmd == "nav-build":
                from core.config import settings

                bundle = args.bundle or settings.okf.research_bundle
                tasks, split_of = dev_val()
                q = build_queue(bundle, ns.bundle_root(bundle), tasks, split_of, store.reviewers())
                print(f"{len(q.tasks)} dev/val tasks, {len(q.tasks) * q.reviewers_per_task} labels, bundle "
                      f"{q.bundle} @ {q.bundle_sha256} ({q.concept_count} concepts), seed {q.seed}")
                print("per reviewer:", dict(Counter(r for t in q.tasks for r in t.assigned_to)))
                print("per pair:", {" + ".join(k): v for k, v in Counter(tuple(t.assigned_to) for t in q.tasks).items()})
                if not args.dry_run:
                    print(f"Wrote {ns.save_queue(q)}")
            elif args.cmd == "nav-extend":
                q = ns.check_bundle()
                tasks, split_of = dev_val()
                ext, added = extend_queue(q, ns.bundle_root(q.bundle), tasks, split_of, q.reviewers)
                if not added:
                    print(f"Nothing to add: all {len(q.tasks)} dev/val tasks are queued.")
                    return 0
                new = ext.tasks[len(q.tasks):]
                print(f"{len(added)} task(s) to add (round {new[0].added_in}): {', '.join(added)}")
                print("pairs:", {t.task_id: " + ".join(t.assigned_to) for t in new})
                print("labels per reviewer after:", dict(Counter(r for t in ext.tasks for r in t.assigned_to)))
                if not args.dry_run:
                    print(f"Wrote {ns.save_extension(ext)}")
            elif args.cmd == "nav-progress":
                q = ns.check_bundle()      # refuses if the bundle on disk is not the frozen one
                me = ns.my_progress(args.reviewer)
                print(f"Bundle OK: {q.bundle} @ {q.bundle_sha256[:15]}...")
                print(f"{me['reviewer']}: {me['done']} of {me['assigned']} tasks labelled "
                      f"({me['minutes']} min). Open now: {me['open_now']}. On hold: {me['on_hold']}.")
            elif args.cmd == "nav-reassign":
                q2 = ns.reassign([r for r in args.reviewers.split(",") if r.strip()], args.decided_by, args.reason,
                                 dry_run=args.dry_run)
                print(f"{len(q2.tasks)} tasks, each labelled by {' and '.join(q2.reviewers)} "
                      f"({len(q2.tasks) * q2.reviewers_per_task} labels); headline agreement {q2.agreement_statistic}; "
                      f"bundle {q2.bundle} @ {q2.bundle_sha256}")
                print("per reviewer:", dict(Counter(r for t in q2.tasks for r in t.assigned_to)))
                print("Dry run: nothing written." if args.dry_run else f"Wrote {ns.queue_path}")
            elif args.cmd == "nav-report":
                rep = ns.progress()
                tasks, split_of = dev_val()
                rep["coverage"] = coverage(ns.queue(), tasks, split_of)
                print(json.dumps(rep, indent=2))
                if rep["coverage"]["not_in_queue"]:
                    print("\nNOT ALL dev/val tasks are queued: run `review.py nav-extend` (ASK_ME Q3: all tasks).")
                if rep["coverage"]["changed_since_queued"]:
                    print("\nSome queued tasks changed after queueing; their labels were made on the old text.")
            elif args.cmd == "nav-refresh":
                tasks, split_of = dev_val()
                ids = ns.refresh(tasks, split_of, dry_run=args.dry_run)
                print(("Would refresh: " if args.dry_run else "Refreshed: ") + (", ".join(ids) if ids else "nothing"))
                if getattr(ns, "backfilled", None):
                    print(("Would store" if args.dry_run else "Stored") + f" the evidence hash of {len(ns.backfilled)} "
                          "queued task(s) built before C54 (citations unchanged).")
            elif args.cmd == "nav-reference":
                print(json.dumps(reference_sets(ns), indent=2))
            else:
                print(json.dumps(agreement(ns), indent=2))
        elif args.cmd == "audit-apply":
            from benchmark import retrieval_labels as rl
            from benchmark.audit_fixes import apply_fix
            from benchmark.nav_labels import NavLabelStore

            ns = NavLabelStore(Path(args.root)) if args.root else NavLabelStore()
            out = apply_fix(args.task_id, args.applied_by, store, rl.TASKS_PATH, rl.SPLITS_PATH, nav_store=ns,
                            dry_run=args.dry_run)
            print(("Would apply " if args.dry_run else "Applied ") + f"{out['item_id']} to {out['task_id']} "
                  f"(approved by {', '.join(out['approved_by'])}; applied by {out['applied_by']})")
            if out["superseded"]:
                print("Supersedes: " + ", ".join(f"{x['item_id']} ({x['status']})" for x in out["superseded"]))
            if not args.dry_run:
                print("Navigation-label queue refreshed: " + (", ".join(out["refreshed"]) or "nothing to refresh"))
        elif args.cmd == "queue-corrections":
            from collections import Counter

            from benchmark import retrieval_labels as rl
            from benchmark.audit_fixes import queue_corrections

            b = queue_corrections(store, Path(args.proposals), args.batch, [r for r in args.to.split(",") if r.strip()],
                                  args.reviews_required, rl.SPLITS_PATH, order_seed=args.order_seed,
                                  priority=args.priority, dry_run=args.dry_run)
            print(f"{b.batch_id}: {len(b.items)} item(s), {dict(Counter(i.split for i in b.items))}; "
                  f"{b.reviews_required} blind review(s) each by {', '.join(b.assigned_to)}; priority {b.priority}; "
                  + (f"per-reviewer order seed {b.order_seed}" if b.order_seed is not None else "file order"))
            for r in b.assigned_to:
                print(f"  {r}: {len(b.items_for(r))} item(s)")
            print("Dry run: nothing written." if args.dry_run else f"Wrote {store.queue_dir / (b.batch_id + '.json')}")
        elif args.cmd == "reassign-batch":
            b = store.reassign_batch(args.batch, [r for r in args.to.split(",") if r.strip()], args.decided_by,
                                     args.reason, dry_run=args.dry_run)
            print(f"{b.batch_id}: {b.assignment_history[-1]['from']} -> {b.assigned_to}"
                  + ("   (dry run: nothing written)" if args.dry_run else ""))
        elif args.cmd == "reassign-rater":
            from benchmark.rating import RatingStore

            rs = RatingStore(Path(args.root)) if args.root else RatingStore()
            b = rs.reassign_rater(args.batch, args.old, args.new, args.decided_by, args.reason, dry_run=args.dry_run)
            h = b.rater_history[-1]
            print(f"{b.batch_id}: {len(h['units'])} unit(s) moved from {h['from']} to {h['to']}"
                  + ("   (dry run: nothing written)" if args.dry_run else ""))
        elif args.cmd == "kappa":
            print(json.dumps(calibration_agreement(store, args.batch_id), indent=2))
        elif args.cmd == "import-existing":
            from benchmark import retrieval_labels as rl

            splits = json.loads(rl.SPLITS_PATH.read_text(encoding="utf-8"))["splits"]
            split_of = {t: s for s, ids in splits.items() for t in ids}
            ids = [i.strip() for i in args.ids.split(",") if i.strip()]
            test_ids = [i for i in ids if split_of.get(i) == "test"]
            if test_ids and args.purpose != "test_correctness_pass":
                raise ReviewError(f"held-out test tasks {test_ids} may be queued only with "
                                  "--purpose test_correctness_pass (two reviewers, before any tuning)")
            tasks = {t["task_id"]: t for t in json.loads(rl.TASKS_PATH.read_text(encoding="utf-8"))["tasks"]
                     if t["task_id"] in ids}
            missing = sorted(set(ids) - set(tasks))
            if missing:
                raise ReviewError(f"unknown task ids {missing}")
            labels = {l["task_id"]: l for l in json.loads(rl.LABELS_PATH.read_text(encoding="utf-8"))["labels"]}
            items = [item_from_task(tasks[i], split_of.get(i, "unassigned"), args.drafted_by, args.requested_by,
                                    labels.get(i), allow_evidence_defects=args.purpose == "test_correctness_pass")
                     for i in ids]
            assign = store.reviewers() if args.assign == "all" else [
                store.resolve_reviewer(a) for a in args.assign.split(",") if a.strip()]
            batch = ReviewBatch(batch_id=args.batch, created_at=datetime.now(timezone.utc).isoformat(),
                                purpose=args.purpose, assigned_to=assign, items=items)
            print(f"Queued {len(items)} items in {store.save_batch(batch)}")
    except ReviewError as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
