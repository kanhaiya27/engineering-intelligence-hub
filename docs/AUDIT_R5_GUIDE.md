# Audit fixes and R5 re-review: step-by-step guide (Windows)

**For:** Sanvi Bhardwaj, Aryan Gupta and Avaneesh Kumar Verma.
(Navigation labels: `docs/REVIEW_GUIDE.md`. The four checks and the general review rules:
`docs/REVIEW_GUIDE_BENCHMARK.md`.)

**Why this matters now.** 20 navigation-label tasks are **on hold**. Each has a proposed correction
(an "audit fix") that nobody has decided on yet. A task opens for navigation labelling only after its fix
has been decided. The same 20 tasks are also in the **R5 re-review**, where each of you checks the
*original* task on your own.

Every command is typed in the **Command Prompt** (Start → `cmd` → Enter). Text after `REM` is only an
explanation.

---

## What there is to do (as of 2026-12-02, no decision recorded yet)

| Batch | What | Items | Decisions needed | Who |
|---|---|---|---|---|
| `calibration-01` | R5: 10 of the 20 held tasks, original text, **blind** | 10 | 30 (each of you once per task) | Sanvi, Aryan, Avaneesh |
| `r5-independent-01` | R5: the other 10 held tasks, original text, **blind** | 10 | 30 | Sanvi, Aryan, Avaneesh |
| `test-correctness-01..04` | R5: the 24 held-out test tasks, **blind** | 24 | 72 | Sanvi, Aryan, Avaneesh |
| `audit-fixes-01` | The 20 proposed fixes | 20 | 20 (one per fix) | **Sanvi or Aryan** (not Avaneesh: he asked for the fixes, so the tool refuses him) |

So each of you has **44 R5 decisions**, and Sanvi and Aryan share the **20 fix decisions** (whoever
decides a fix first decides it; the tool then stops showing it to the other).

---

## The order to work in (important)

1. **First** your R5 decisions on `calibration-01` and `r5-independent-01`. They show the 20 tasks as
   they are now. Decide them **before** you see any fix, because a fix shows what the audit thinks is
   wrong with the same task.
2. **Then** (Sanvi and Aryan) the fixes in `audit-fixes-01`. These open the held tasks.
3. **Then** the test tasks `test-correctness-01..04`.

The plain `next` command serves batches in a fixed priority order, so in this guide every command names
its batch (`--batch ...`) to keep to the order above. Do not open `docs\AUDIT_FIXES_01_CHANGES.md` or
`docs\BENCHMARK_AUDIT.md` before step 1 is done.

---

## Part 1: Setup (once per laptop)

If you already set up the project for navigation labels (`docs\REVIEW_GUIDE.md`, Part 1), skip to
Part 2. Otherwise, after installing Git and Python 3.11 (`docs\REVIEW_GUIDE.md`, Part 1, Step 1):

```
cd %USERPROFILE%\Documents
git clone https://github.com/kanhaiya27/engineering-intelligence-hub.git
cd engineering-intelligence-hub
py -3.11 -m venv .venv
.venv\Scripts\activate.bat
python -m pip install -r requirements-review.txt
```

(The knowledge bundle zip is **not** needed for this guide.)

---

## Part 2: Every time you review

```
cd %USERPROFILE%\Documents\engineering-intelligence-hub
.venv\Scripts\activate.bat
git pull
```

In the commands below, replace `Aryan` with your own first name (`Sanvi`, `Aryan` or `Avaneesh`).

### Step 1. R5 re-review (all three of you, blind)

```
python scripts\review.py next --reviewer Aryan --batch calibration-01
```

This shows one task (question, answer, the exact code lines) and starts a timer. The top line says
`BLIND: review independently; others' decisions are hidden`. Use the four checks
(`question_clear`, `answer_correct`, `evidence_correct`, `labels_fit`) and record **one** decision. The
task id is on the first line of what `next` showed. In this example it is the **made-up** id
`eih-phase1-example-000` (not a real task):

```
python scripts\review.py approve eih-phase1-example-000 --reviewer Aryan
python scripts\review.py fix     eih-phase1-example-000 --reviewer Aryan --failed answer_correct --note "Line 212 shows X, not Y"
python scripts\review.py reject  eih-phase1-example-000 --reviewer Aryan --failed question_clear --note "why"
```

- **approve**: all four checks pass.
- **fix**: worth keeping, but something specific is wrong. Say exactly what in `--note`.
- **reject**: cannot be saved.

Repeat `next` until it says `Nothing left for you in the queue.`, then do the same with
`--batch r5-independent-01`.

R5 decisions do **not** change any navigation-label hold. They decide whether each pilot task counts as
independently approved (`human_approved_by`), and their agreement (Fleiss' kappa over the three of you)
goes in the paper.

### Step 2. Audit fixes (Sanvi and Aryan)

```
python scripts\review.py next --reviewer Aryan --batch audit-fixes-01
```

The id ends in `-fix-v1.2`. The second line says `PROPOSED FIX (...) - audit reason: ...`, which tells you
what was wrong with the original. You see the **corrected** question, answer and evidence lines. Check
the corrected task against the shown lines with the same four checks, then:

```
python scripts\review.py approve eih-phase1-example-000-fix-v1.2 --reviewer Aryan
python scripts\review.py reject  eih-phase1-example-000-fix-v1.2 --reviewer Aryan --failed answer_correct --note "the new answer is wrong because ..."
python scripts\review.py fix     eih-phase1-example-000-fix-v1.2 --reviewer Aryan --failed evidence_correct --note "what must still change"
```

(Again a made-up id. Use the one `next` shows you.) Want to see the old text next to the new? It is in
`docs\AUDIT_FIXES_01_CHANGES.md`. Open it **only after Step 1**.

**What each decision does to the navigation-label hold** (checked on a copy of the data, 2026-12-02):

| Your decision | The task's navigation-label hold |
|---|---|
| no decision yet | stays **on hold** |
| **approve**, and the fix changes only the evidence (11 tasks: code-017, dev-021, dev-028, dev-030, req-005, req-008, req-010, rev-043, rev-046, rev-047, test-034) | **opens at once**: question and answer are unchanged |
| **approve**, and the fix changes the question or answer (9 tasks: code-015, code-016, dev-023, dev-026, ops-054, ops-058, ops-059, req-002, test-038) | stays on hold until Avaneesh applies the fix to the task file and runs `nav-refresh` (Part 4); then it opens with the corrected text |
| **reject** | **opens at once**, with the original text |
| **fix** | stays **on hold** (the proposal must be corrected first; see Part 4) |

"At once" means: on every laptop that has your decision. Until you send it back (Part 3), the hold is
released only on your own laptop.

### Step 3. Test tasks (all three of you, blind)

```
python scripts\review.py next --reviewer Aryan --batch test-correctness-01
```

Same commands as Step 1, then `test-correctness-02`, `-03` and `-04`. These are the held-out test tasks:
never discuss them with anyone until all three of you have decided.

### Check your progress

```
python scripts\review.py report
```

It shows counts only, and blind items as `in_blind_review` (never what anyone decided).

---

## Part 3: Sending your decisions back

Your decisions are in one file: `benchmark\data\review\decisions\<your name>.jsonl` (for example
`aryan_gupta.jsonl`). Send it after each session in which you decided audit fixes, so the held tasks open
for everyone.

**A. With Git** (first time: `git switch -c decisions/aryan`; later sessions: `git switch decisions/aryan`):

```
git switch -c decisions/aryan
git add benchmark/data/review/decisions/aryan_gupta.jsonl
git commit -m "Review decisions: Aryan Gupta"
git push -u origin decisions/aryan
```

**B. As a file:** copy it to your Desktop and give it to Avaneesh. Don't open it in Excel or Word first.

```
copy benchmark\data\review\decisions\aryan_gupta.jsonl %USERPROFILE%\Desktop\
```

**Blindness:** the file also holds your blind R5 decisions. Nobody opens anyone else's decision file
(`benchmark\data\review\decisions\`) before all three of you have finished all R5 batches.

---

## Part 4: For Avaneesh (lead) after decisions arrive

1. Merge the reviewers' decision files into master (PR), then `git pull`.
2. `python scripts\review.py nav-report`: the `held` list shows what is still waiting, and why.
3. For each **approved** fix that changes the question or answer: apply it to
   `benchmark/data/meib_phase1_tasks.json` on a branch (question, answer, alternatives, `source_evidence`;
   `version` 1.2; `human_approved_by` and date; `docs/BENCHMARK_AUDIT.md`, "What happens after approval").
   There is no tool for this step. The text must be **exactly** the approved text, or the hold stays.
4. `python scripts\review.py nav-refresh --dry-run`, then `python scripts\review.py nav-refresh`, then
   `nav-report` again. Refresh is refused for a task that already has a navigation label.

**Two gaps in the tool, for you to decide (nothing changed yet):**

- **Old citations after an evidence-only fix.** For the 11 evidence-only fixes the task opens as soon as
  the fix is approved, but `nav-next` still shows the **old** cited lines (for example rev-047 still cites
  `sessions.py L30-L70`, which the audit says is the wrong class). `nav-refresh` does not update them,
  because the task hash covers only the question and answer. Options: (a) accept, since cited files are
  only a hint; (b) make the hold and `nav-refresh` also require the corrected evidence (a small code change).
  I recommend (b), before anyone labels those 11.
- **A `fix` decision on a fix is a dead end.** The task stays held, and with the current code it stays held
  even if a corrected `-fix-v1.3` is later approved (the old item still counts as open). This only matters
  if someone chooses `fix`. It needs a small code change if it happens.

---

## Appendix: the 70 drafted new tasks waiting for review

Not needed to open the held tasks. Drafted by Claude Opus 5.5 (EIH drafting tool); **0 decisions so far**;
no split yet (a split is given at the first approval, WORK_PLAN C30). Only ids and labels are listed here.

**Command** (after your R5 and fix decisions):

```
python scripts\review.py next --reviewer Aryan --batch draft-r1-01
```

Then `approve` / `fix` / `reject` as in Step 1. Who may decide:

| Batch | Tasks | Asked for by | May decide |
|---|---|---|---|
| `draft-r1-01` | 25 (Flask 12, FastAPI 11, Requests 2) | Avaneesh | Sanvi or Aryan |
| `draft-r1-02` | 25 (Requests 10, pytest 11, Sphinx 4) | Sanvi | Avaneesh or Aryan |
| `draft-r1-03` | 20 (Sphinx 8, Pylint 12) | Aayan (no longer on the team) | any of the three |

One approval decides a task, **unless the approval puts it in the test split**. Then it needs a second
approval from a different reviewer (held-out rule). If all 70 were approved, 28 would land in test (DERIVED
from the seeded split order, WORK_PLAN C52), so up to **98 decisions** in total. Every task approved into
dev/val (42 if all are approved) must also get **navigation labels before any E+OKF run** (`nav-extend`,
ASK_ME Q3).

### All 70 drafts

| # | Task id | Batch | Repository | Stage | Task type |
|---|---|---|---|---|---|
| 1 | `eih-swe-7e8808f642` | draft-r1-01 | pallets/flask | requirements | requirement_understanding |
| 2 | `eih-swe-d335c727ce` | draft-r1-01 | pallets/flask | requirements | requirement_understanding |
| 3 | `eih-swe-8beff3b7b5` | draft-r1-01 | pallets/flask | architecture | code_explanation |
| 4 | `eih-swe-d6b29cd240` | draft-r1-01 | pallets/flask | architecture | code_explanation |
| 5 | `eih-swe-f550e90051` | draft-r1-01 | pallets/flask | development | code_explanation |
| 6 | `eih-swe-c426550739` | draft-r1-01 | pallets/flask | development | code_generation |
| 7 | `eih-swe-0ea9d9e10e` | draft-r1-01 | pallets/flask | testing | test_explanation |
| 8 | `eih-swe-84c37c74a1` | draft-r1-01 | pallets/flask | testing | test_generation |
| 9 | `eih-swe-680bcbae0f` | draft-r1-01 | pallets/flask | code_review | defect_detection |
| 10 | `eih-swe-327a6ce3cf` | draft-r1-01 | pallets/flask | code_review | review_assistance |
| 11 | `eih-swe-fa2e2dfafb` | draft-r1-01 | pallets/flask | maintenance | error_analysis |
| 12 | `eih-swe-9d2955d61c` | draft-r1-01 | pallets/flask | maintenance | error_analysis |
| 13 | `eih-swe-6264764902` | draft-r1-01 | fastapi/fastapi | requirements | requirement_understanding |
| 14 | `eih-swe-b7d72f5dc3` | draft-r1-01 | fastapi/fastapi | architecture | architecture_qa |
| 15 | `eih-swe-5cf5f86be8` | draft-r1-01 | fastapi/fastapi | architecture | architecture_qa |
| 16 | `eih-swe-540e2ae52d` | draft-r1-01 | fastapi/fastapi | development | code_explanation |
| 17 | `eih-swe-7015830d56` | draft-r1-01 | fastapi/fastapi | development | code_explanation |
| 18 | `eih-swe-3e685e14d3` | draft-r1-01 | fastapi/fastapi | testing | test_explanation |
| 19 | `eih-swe-8c5cc0429e` | draft-r1-01 | fastapi/fastapi | testing | test_explanation |
| 20 | `eih-swe-681a690f44` | draft-r1-01 | fastapi/fastapi | code_review | review_assistance |
| 21 | `eih-swe-52d37a8df8` | draft-r1-01 | fastapi/fastapi | code_review | risk_identification |
| 22 | `eih-swe-66d90350ef` | draft-r1-01 | fastapi/fastapi | maintenance | error_analysis |
| 23 | `eih-swe-3916b06f71` | draft-r1-01 | fastapi/fastapi | maintenance | error_analysis |
| 24 | `eih-swe-8a7774724d` | draft-r1-01 | psf/requests | requirements | requirement_understanding |
| 25 | `eih-swe-a1c49fb1ca` | draft-r1-01 | psf/requests | requirements | requirement_retrieval |
| 26 | `eih-swe-4b7c9600aa` | draft-r1-02 | psf/requests | architecture | architecture_qa |
| 27 | `eih-swe-2ab1116451` | draft-r1-02 | psf/requests | architecture | architecture_qa |
| 28 | `eih-swe-1310f6c93d` | draft-r1-02 | psf/requests | development | code_explanation |
| 29 | `eih-swe-2afc6b44c3` | draft-r1-02 | psf/requests | development | code_explanation |
| 30 | `eih-swe-78960ddd6a` | draft-r1-02 | psf/requests | testing | test_explanation |
| 31 | `eih-swe-e16a29dbee` | draft-r1-02 | psf/requests | testing | test_generation |
| 32 | `eih-swe-29a070d31f` | draft-r1-02 | psf/requests | code_review | defect_detection |
| 33 | `eih-swe-d44b3c3a04` | draft-r1-02 | psf/requests | code_review | review_assistance |
| 34 | `eih-swe-df537cd66d` | draft-r1-02 | psf/requests | maintenance | root_cause_assistance |
| 35 | `eih-swe-80aad40d85` | draft-r1-02 | psf/requests | maintenance | error_analysis |
| 36 | `eih-swe-9e1188c19c` | draft-r1-02 | pytest-dev/pytest | requirements | requirement_retrieval |
| 37 | `eih-swe-a8c9a4e0bd` | draft-r1-02 | pytest-dev/pytest | architecture | architecture_qa |
| 38 | `eih-swe-07f400f6fd` | draft-r1-02 | pytest-dev/pytest | architecture | code_explanation |
| 39 | `eih-swe-688f82aec3` | draft-r1-02 | pytest-dev/pytest | development | code_explanation |
| 40 | `eih-swe-2a2fde0311` | draft-r1-02 | pytest-dev/pytest | development | code_generation |
| 41 | `eih-swe-ac5338a819` | draft-r1-02 | pytest-dev/pytest | testing | test_explanation |
| 42 | `eih-swe-6f011f4010` | draft-r1-02 | pytest-dev/pytest | testing | test_generation |
| 43 | `eih-swe-5471fe3d97` | draft-r1-02 | pytest-dev/pytest | code_review | review_assistance |
| 44 | `eih-swe-8423699df0` | draft-r1-02 | pytest-dev/pytest | code_review | review_assistance |
| 45 | `eih-swe-a45a28ab7f` | draft-r1-02 | pytest-dev/pytest | maintenance | error_analysis |
| 46 | `eih-swe-8fced42135` | draft-r1-02 | pytest-dev/pytest | maintenance | error_analysis |
| 47 | `eih-swe-104d1417c6` | draft-r1-02 | sphinx-doc/sphinx | requirements | requirement_retrieval |
| 48 | `eih-swe-538f929cda` | draft-r1-02 | sphinx-doc/sphinx | requirements | requirement_understanding |
| 49 | `eih-swe-c0371e1d99` | draft-r1-02 | sphinx-doc/sphinx | architecture | architecture_qa |
| 50 | `eih-swe-0e19254ac1` | draft-r1-02 | sphinx-doc/sphinx | architecture | code_explanation |
| 51 | `eih-swe-0a72dc2d68` | draft-r1-03 | sphinx-doc/sphinx | development | code_explanation |
| 52 | `eih-swe-6cba57727d` | draft-r1-03 | sphinx-doc/sphinx | development | code_explanation |
| 53 | `eih-swe-b02e9ec3dc` | draft-r1-03 | sphinx-doc/sphinx | testing | test_explanation |
| 54 | `eih-swe-b3d62cf058` | draft-r1-03 | sphinx-doc/sphinx | testing | test_explanation |
| 55 | `eih-swe-c47821a75f` | draft-r1-03 | sphinx-doc/sphinx | code_review | review_assistance |
| 56 | `eih-swe-ebd1f3bfbe` | draft-r1-03 | sphinx-doc/sphinx | code_review | review_assistance |
| 57 | `eih-swe-ec2163320c` | draft-r1-03 | sphinx-doc/sphinx | maintenance | error_analysis |
| 58 | `eih-swe-25c886bcf6` | draft-r1-03 | sphinx-doc/sphinx | maintenance | error_analysis |
| 59 | `eih-swe-0d51b048e7` | draft-r1-03 | pylint-dev/pylint | requirements | requirement_retrieval |
| 60 | `eih-swe-da3adda00f` | draft-r1-03 | pylint-dev/pylint | requirements | requirement_retrieval |
| 61 | `eih-swe-205c53f8b1` | draft-r1-03 | pylint-dev/pylint | architecture | architecture_qa |
| 62 | `eih-swe-8c066991bd` | draft-r1-03 | pylint-dev/pylint | architecture | dependency_understanding |
| 63 | `eih-swe-45e894edb1` | draft-r1-03 | pylint-dev/pylint | development | code_explanation |
| 64 | `eih-swe-5c49ce024b` | draft-r1-03 | pylint-dev/pylint | development | code_explanation |
| 65 | `eih-swe-2adcbdaa90` | draft-r1-03 | pylint-dev/pylint | testing | test_explanation |
| 66 | `eih-swe-79717a565e` | draft-r1-03 | pylint-dev/pylint | testing | test_explanation |
| 67 | `eih-swe-f928ad9d62` | draft-r1-03 | pylint-dev/pylint | code_review | defect_detection |
| 68 | `eih-swe-97c6e8984c` | draft-r1-03 | pylint-dev/pylint | code_review | review_assistance |
| 69 | `eih-swe-ffd40ecf64` | draft-r1-03 | pylint-dev/pylint | maintenance | change_understanding |
| 70 | `eih-swe-cda00edf3e` | draft-r1-03 | pylint-dev/pylint | maintenance | change_understanding |
