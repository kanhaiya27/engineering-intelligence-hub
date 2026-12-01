# Reviewer guide: checking benchmark tasks

For: Sanvi Bhardwaj, Aryan Gupta, Avaneesh Kumar Verma (full names confirmed 2026-11-25; Aayan
and Radhesh were removed, WORK_PLAN C36). About 3 hours a day. On the command line your first name
is enough: `Sanvi`, `Aryan`, `Avaneesh`.

**Who the reviewers are (disclosed in the paper).** One of the three benchmark reviewers, Aryan
Gupta, is the project's supervisor (Mr. Aryan Gupta, UPES, the project guide). Avaneesh Kumar Verma
is the system's developer. Sanvi Bhardwaj is a reviewer.

Each benchmark task is a question about a real open-source project (Flask, FastAPI, Requests,
Pytest, Sphinx, Pylint) at one fixed version, with an answer and the exact lines of code or docs
that prove the answer. Your job is to check that the task is right. A wrong task makes every
experiment that uses it wrong.

## The four checks

| Check | Ask yourself |
|---|---|
| `question_clear` | Could a developer understand exactly what is asked? Is there only one reasonable reading? |
| `answer_correct` | Is the answer true **for the code shown**? Is anything important missing or invented? |
| `evidence_correct` | Do the shown file and lines actually contain what proves the answer? Would other lines be needed? |
| `labels_fit` | Do the stage (requirements, architecture, development, testing, code review, maintenance) and the task type fit the question? |

Only the shown lines count. They are the project at its fixed version. If you know the
answer is different in a newer version, judge it against the shown code.

## Commands (run in the repository folder)

```
python scripts/review.py next --reviewer <your first name>
```
This shows your next task and starts a timer. Then record **one** decision:

```
python scripts/review.py approve <task_id> --reviewer <name>
python scripts/review.py fix     <task_id> --reviewer <name> --failed answer_correct --note "Line 212 shows X, not Y"
python scripts/review.py reject  <task_id> --reviewer <name> --failed question_clear,evidence_correct --note "why"
```

- **approve**: all four checks pass.
- **fix**: the task is worth keeping but something specific is wrong. Say exactly what and how
  to correct it. It goes back for correction and is reviewed again.
- **reject**: the task cannot be saved (the question is unanswerable from this code, it's a
  duplicate, or it's wrong at its core).

`--failed` takes one or more of the four check names, separated by commas.

## Rules

- **Never decide on a task you drafted or asked for.** The tool refuses it.
- Test-split tasks are each checked by **two different people**, independently (D12). Under R5
  all three of you check each of the 24 pilot test tasks: those batches require 3 reviews and the
  tool keeps offering each task until all three are in (WORK_PLAN C42). Don't discuss a test task
  with anyone before all of you have decided.
- Work in **batches of 25** with a break between batches.
- Don't approve to save time. A reject or fix with a clear note is worth as much as an approval.
- If the reject rate goes above 30%, the drafting is fixed. The bar for approval stays the same.

## Order of work (ASK_ME R1, decided 2026-11-25)

Review in queue order at the current pace: **blind ratings first** (`rate-next`, below), then the
queue in the priority order of the table below, in which the test-task correctness pass comes
right after the calibration and R5 batches. No extra reviewer hours.

With 3 reviewers instead of 4 the review takes longer. R1's figure was ~1,000 reviews at
4 × ~25 = ~100 a day, about 10 working days. At 3 × ~25 = ~75 a day that becomes about 13–14
working days. With the R5 re-review and EIH-Fresh back at ~150 (`docs/SCHEDULE.md` §4, ~1,250
reviews) it is about **17 working days**. These are **estimates**, re-set from the measured minutes
per review after day one.

## Day one (calibration)

All three of you review the **same 10 tasks** (batch `calibration-01`) on your own, without
talking about them. We measure how often you agree: Cohen's kappa for each pair and **Fleiss'
kappa over the 3 raters** (`python scripts/review.py kappa calibration-01`). This number goes in
the paper. After everyone has finished, we discuss the disagreements.

## Independent re-review of the pilot tasks (ASK_ME R5, decided 2026-11-25)

The 44 pilot tasks marked `human_approved_by: "lead_researcher"` were approved by the three of you
**jointly**. A joint approval is not an independent one, so each of you re-reviews all 44 on your
own: the 10 in `calibration-01`, the 10 in `r5-independent-01` and the 24 test tasks in
`test-correctness-01..04`. Agreement is Fleiss' kappa over 3 raters.

Stay blind until all three of you have finished a batch. The six R5 batches (`calibration-01`,
`r5-independent-01`, `test-correctness-01..04`) carry `reviews_required: 3`, and for them the tool
(WORK_PLAN C42):

- offers every task to each of you until all three decisions are in, whatever the others decided;
- takes **one** decision per person per task (no second decision, no fourth reviewer);
- after your decision says only "in blind review", never the task's outcome; `review.py next`
  shows how many reviews a task has, never what anyone decided;
- shows these tasks as `in_blind_review` in `review.py report`, and refuses `review.py kappa` on a
  batch until every task in it has its three reviews.

The decisions are still plain files in git, so do not open `benchmark/data/review/decisions/`
(or anyone's `.jsonl` there) before all three of you have finished. `human_approved_by` on these
tasks is updated only after the re-review (`docs/benchmark.md` §2).

## What is in the queue (served in this order)

`python scripts/review.py next --reviewer <name>` gives you the highest-priority item you may
decide on:

| Priority | Batch | What you check |
|---|---|---|
| 10 | `calibration-01` | Day-one agreement: all three of you, same 10 tasks (also R5) |
| 12 | `r5-independent-01` | R5: 10 pilot dev/val tasks, each reviewed by all three of you, blind |
| 20 | `labels-L1-01/02` | Retrieval labels: do the shown lines contain the evidence needed for the answer? (`evidence_correct`) |
| 25 | `audit-fixes-01` | Proposed fixes to 20 dev/val tasks (`docs/BENCHMARK_AUDIT.md`). Approve only if the corrected task is right against the shown lines |
| 15 | `test-correctness-01..04` | The 24 held-out test tasks, at least two different reviewers each (all three under R5), before any tuning |
| 50 | `draft-*` | New tasks drafted by Claude: never approve one you requested |

## Test-task fixes

If a test task is wrong, use `fix` and write the correction in the note: exact file and lines
(e.g. `src/flask/app.py L966-1090`) plus the corrected answer. Claude does not read test tasks. A
person, not Claude, turns your note into a proposal, and two *other* reviewers must approve it.

## Navigation labels (RQ9, WORK_PLAN C52)

RQ9 asks whether System E+OKF's navigator opens the right parts of the OKF knowledge bundle. To
measure that, people first say which parts are needed. For each dev/val task you mark the
**concepts** (one per source file, plus one per repository) of the research bundle `eih_research`
that a person would need to read to answer the question.

**How many (real counts, 2026-12-02):** all **36 dev/val tasks** (24 dev, 12 val; 18 Flask, 18
FastAPI), no subset. Each task is labelled by **two** of you, independently: 72 labels, **24 each**,
assigned with seed 42 and balanced over the three pairs (12 tasks per pair). Agreement (kappa) is
computed over all tasks; there is no separate agreement subset (ASK_ME Q3 clarification).

**More tasks join later.** The 70 new drafted tasks (all six repositories) are still waiting for
review and have no split yet. Each gets its split when it is first approved, and those approved into
dev/val are added to the navigation queue with `review.py nav-extend` (lead), still before any E+OKF
run. If all 70 were approved, 42 would join dev/val, so the queue would grow to 78 tasks and 156
labels, 52 each. Pytest, Pylint and Sphinx tasks show more concepts (77, 177 and 193), so they take
longer per label.

**Time (ESTIMATED, not measured):** about 6–10 minutes per label (read the task, scan the 25 Flask or
47 FastAPI concept lines, open the 2–4 concept files that matter), so about **2.4–4 hours each**
(24 labels) and **7–12 reviewer-hours in total** for the 36 tasks, about one to one and a half days at
3 hours a day. With all 42 possible new dev/val tasks it would be about **16–26 reviewer-hours**
(ESTIMATED, more for the larger repositories).
`review.py nav-report` shows the real minutes; this estimate is reset from them after the first
day.

```
python scripts/review.py nav-next  --reviewer <name>
python scripts/review.py nav-label <task_id> --reviewer <name> --concepts code/flask/src/flask/ctx.py,repositories/flask
python scripts/review.py nav-label <task_id> --reviewer <name> --none --note "general Python question, no file helps"
```

`nav-next` shows the question, the reference answer, the files the task cites, and every concept of
that task's repository with its one-line description. Open a concept with
`okf_bundles/eih_research/<concept id>.md`. You may also mark a concept of another repository. Mark
what is **needed**, not everything related. Use `--none` only if no concept in the bundle would help.

Rules (the tool enforces them):

- **You never see navigation output.** Labels come before any E+OKF run, and the tool never runs
  the navigator. Do not run E+OKF, or look at its traces in the app, until all 72 labels are in.
- **Labels are tied to one bundle.** The queue records the sha256 of the frozen producer-only
  `eih_research` bundle, and each label stores it. A label made against another hash is refused,
  and labelling stops if the bundle on disk changes. Never edit or re-produce `eih_research` while
  labels are open.
- **One label per task per person, independently.** Don't discuss a task with the other person who
  labels it, and don't open `benchmark/data/review/nav_labels/labels/` before all labels are in.
  `review.py nav-kappa` refuses to report until every task has both labels.

Lead only: `python scripts/review.py nav-build` builds the queue **once**, after the research bundle
is frozen (`--dry-run` prints the assignment and writes nothing). It refuses a bundle that is not
code-only or not producer-only (enriched, edited or `verified` concepts).

## Reviewing research enrichment: approve or reject only (ASK_ME Q5)

In the app's Review page, proposals for the research bundles (`eih_research`, `eih_research_*`) can
only be **approved as proposed** or **rejected with a note**. There is no "Edit before approving",
"Edit" or "New concept" for these bundles, and the API refuses edits (WORK_PLAN C52). If one
sentence is wrong or its citation block does not support it, reject the proposal and say which
sentence. The enriched bundle must be exactly what the model proposed and a person accepted. The
app bundle `eih` keeps its edit buttons.

## Blind answer rating (M1)

These 40 answers decide how answer correctness is measured. You never see which system wrote an
answer, and you should not try to guess (some never cite files).

```
python scripts/review.py rate-next --reviewer <name>
python scripts/review.py rate <H0xx> --reviewer <name> --correctness 1-5 --completeness 1-5 --accept yes|no
```

| Field | Question to ask |
|---|---|
| correctness | Does it state the reference's key facts without contradicting the shown code? |
| completeness | Does it cover everything the reference needs? |
| accept | Would you accept it as a correct answer? Extra correct detail is fine |

Each answer is rated by two different people. With three raters that is 27, 25 and 28 answers
(Avaneesh, Sanvi, Aryan), reassigned with seed 42 on 2026-11-25.

**Rating is blocked until the batch's key is verified** (WORK_PLAN C42). The key (which system
wrote each answer) is kept outside the repository by a key holder, never on a rater's machine.
The key holder runs, once per batch:

```
python scripts/review.py verify-key --batch <batch> --key <path to the key file>
```

This checks the key against the checksum in the batch file and stores only a timestamp
(`key_verified_at`). Until then `rate-next` shows nothing and `rate` is refused. Raters never need
the key. For `m1-rating-01` the key holder is **Abdon William Luiz** (not a rater, not on the team; WORK_PLAN
C43). The key was recovered on 2026-11-28; it goes to the key holder, all local copies are then deleted, and
rating opens once the key holder has run `verify-key` (details in `docs/M1_PROTOCOL.md`).

Because the key can be regenerated from the repository, **do not run** `scripts/recover_rating_key.py`,
`experiments/m1_selection.py` or the rating sampler before all ratings are in.
