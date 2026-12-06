# Reviewer guide: checking benchmark tasks and blind rating

(Moved here unchanged from `docs/REVIEW_GUIDE.md` on 2026-12-02, WORK_PLAN C53a. The navigation-label
guide is now `docs/REVIEW_GUIDE.md`.)

For: Sanvi Bhardwaj, Avaneesh Kumar Verma and Aayan Mehrotra (team decision 2026-12-02, WORK_PLAN
C54: Aryan Gupta does no more review work; Aayan Mehrotra, removed on 2026-11-25 under C36, is
re-added). About 3 hours a day. On the command line: `Sanvi`, `Avaneesh`, and **`mehrotra`** for Aayan
Mehrotra (his id; the first name is not accepted, so he is never confused with Aryan Gupta).

**Who the reviewers are (disclosed in the paper).** Avaneesh Kumar Verma is the system's developer.
Sanvi Bhardwaj and Aayan Mehrotra are reviewers. Until 2026-12-02 the third reviewer was the project's
supervisor, Aryan Gupta; he recorded no decision. Step-by-step commands for the R5 re-review and the
audit fixes: `docs/AUDIT_R5_GUIDE.md`.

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
| 13 | `r6-fixes-01` | R6: 19 corrected fixes (v1.3) of the dev/val pilot tasks, Sanvi and Aayan, blind, own item order (below) |
| 20 | `labels-L1-01/02` | Retrieval labels: do the shown lines contain the evidence needed for the answer? (`evidence_correct`) |
| 25 | `audit-fixes-01` | Proposed fixes to 20 dev/val tasks (`docs/BENCHMARK_AUDIT.md`). Approve only if the corrected task is right against the shown lines |
| 15 | `test-correctness-01..04` | The 24 held-out test tasks, at least two different reviewers each (all three under R5), before any tuning |
| 50 | `draft-*` | New tasks drafted by Claude: never approve one you requested |

## R6: corrected fixes after R5 (WORK_PLAN C57, 2026-12-04)

No pilot task passed R5, and 14 audit fixes got `fix`. Batch `r6-fixes-01` holds **19 corrected proposals**
(`<task_id>-fix-v1.3`) for the 20 dev/val pilot tasks. 16 change only what your R5 and audit-fix notes flagged.
3 (`dev-028`, `req-002`, `test-038`) are the applied v1.2 text **unchanged**: your R5 notes were about the
text from before v1.2, and these 3 still need an independent review. `ops-054` is not in the batch (a
decision for Avaneesh). The proposals were **drafted by an AI coding agent (Claude Opus 5.5) from your
notes only**. Only you approve or reject them. The first line of each item (`status_note`) says what was
flagged and what changed. It never says who decided what.

- **Who:** Sanvi Bhardwaj and Aayan Mehrotra, **both decide every item, blind** (`reviews_required: 2`). An
  item is approved only if both approve. Avaneesh asked for the corrections, so the tool refuses him.
- **Order:** each of you gets the 19 items in your own random order (seed 42), so you do not work through
  them in the same sequence.
- **Blind:** don't discuss an item and don't open `benchmark\data\review\decisions\` or
  `benchmark\data\review\proposals\r6-corrections-2026-12-04.json` (it names who raised each note) until
  both of you have finished all 19.

Windows Command Prompt, after Avaneesh has merged the R6 pull request (Aayan types `mehrotra` instead of `Sanvi`):

```
cd %USERPROFILE%\Documents\engineering-intelligence-hub
.venv\Scripts\activate.bat
git pull
python scripts\review.py next --reviewer Sanvi --batch r6-fixes-01
python scripts\review.py approve eih-phase1-xxx-000-fix-v1.3 --reviewer Sanvi
python scripts\review.py fix     eih-phase1-xxx-000-fix-v1.3 --reviewer Sanvi --failed answer_correct --note "what is still wrong, with line numbers"
python scripts\review.py reject  eih-phase1-xxx-000-fix-v1.3 --reviewer Sanvi --failed question_clear --note "why it cannot be saved"
```

Use the exact item id printed at the top of `next` (it ends in `-fix-v1.3`). Repeat `next` and one decision
until it says "Nothing left". Send your decision file back as in `docs/AUDIT_R5_GUIDE.md`, Part 3. An
approved corrected fix is written into the task file with `review.py audit-apply` (task version 1.3), and
that opens its navigation labels. The 24 test tasks are not in R6. People, not Claude, draft their
corrections from your notes (below).

## Test-task fixes

If a test task is wrong, use `fix` and write the correction in the note: exact file and lines
(e.g. `src/flask/app.py L966-1090`) plus the corrected answer. Claude does not read test tasks. A
person, not Claude, turns your note into a proposal, and two *other* reviewers must approve it.

## Navigation labels (RQ9)

Moved to `docs/REVIEW_GUIDE.md` (step-by-step for Windows cmd). Since 2026-12-02 (WORK_PLAN C53a) they
are made by Sanvi Bhardwaj and Avaneesh Kumar Verma on every task; Aryan Gupta does not label navigation.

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
(Avaneesh, Sanvi, Aayan Mehrotra), reassigned with seed 42 on 2026-11-25. Aayan Mehrotra took Aryan
Gupta's 28 slots on 2026-12-02, before any rating (ASK_ME K3 = b, C55). Aayan types `--reviewer mehrotra`.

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
