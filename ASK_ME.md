# ASK_ME: open decisions for Avaneesh

Each item gives the exact question and a recommended default. Work continues on other steps
until you answer. To answer, reply with the item ID and your choice. Answered items move to
"Decided" with the date.

## Capacity (from `docs/SCHEDULE.md`)

- None open (G1, G2, R1, R3, R5 answered 2026-11-25; see Decided).

## Benchmark and labels

- None open (L2 answered 2026-11-25; see Decided).

## Blind ratings (M1 key)

- [ ] **K3 (open, 2026-12-02, WORK_PLAN C54): who rates `m1-rating-01` now that Aryan Gupta does no more
  review work?** The batch's raters are unchanged: **Aryan Gupta 28, Avaneesh Kumar Verma 27, Sanvi
  Bhardwaj 25** of the 40 answers, 2 raters per answer (pairs: Aryan + Avaneesh 15, Aryan + Sanvi 13,
  Avaneesh + Sanvi 12). **0 ratings recorded.** The key was verified on 2026-11-29, so rating is open.
  Nothing is changed until you decide (`raters` in `reviewers.yaml` still lists Aryan Gupta).
  - (a) **Keep Aryan Gupta as a rater for M1 only.** Rating is a separate, blind task (he never sees
    which system wrote an answer). No change. His stepping back from review does not affect it, but he
    must do 28 ratings.
  - (b) **Give his 28 slots to Aayan Mehrotra** (`mehrotra`), unchanged otherwise. Raters become Avaneesh,
    Sanvi, Aayan, with the same pairs. Possible because no rating exists yet. Aayan reads
    `docs/M1_PROTOCOL.md` first and must not have seen the answers or the key.
  - (c) **Spread his 28 slots over Avaneesh and Sanvi.** Every answer is then rated by Avaneesh and Sanvi
    (40 each, 80 ratings), one fixed pair (Cohen's kappa). More work for two people; Avaneesh (developer)
    rates every answer.
  - Recommendation: **(b)**. It keeps three raters with balanced pairs and the planned workload, and
    removes the supervisor from all rating, as from review. Answer K3 with a, b or c.

## System E+OKF (WORK_PLAN C45; built, never run)

- None open (O1–O4 answered 2026-11-29; see Decided).
- Before any E+OKF run, the bundle must be frozen: the manifest stores `okf.bundle_sha256`, and the
  run refuses to start if the bundle changed since then.

## RQ9: OKF as a research question (WORK_PLAN C48, C49, C52)

- None open (Q1–Q6 answered 2026-12-01, N1 answered 2026-12-02; see Decided).

## Plan decisions still open (WORK_PLAN §4)

- [x] **D3: Closed by C31** (no deadlines).

## Citations

- None open (C-9, C-10 answered 2026-11-25; see Decided). D15 stays open for citation [2]'s DOI.

## For information (no answer needed)

- No hash lock (C30). **Test-task corrections from the two-reviewer pass must still be applied before
  the test split's final run**, which happens exactly once.

- Output limit: the master prompt lists 1,024 tokens as provisional. The logs show that 1,024
  cut off a real answer (System A, task req-010: stopped at exactly 1,024; it completed at 1,134).
  So it was raised to the plan's 2,048 for all systems (WORK_PLAN C17, `configs/inference.yaml`).
  Its smoke run was rerun.
- Run-to-run variation at temperature 0 / seed 42 also appears in the 5 Oct smoke runs. B on
  req-010 gave 981 vs 853 output tokens; A on req-008 gave 482 vs 347. Step 2c measures it.
- Step 1c installs `statsmodels` (mixed-effects models for RQ5) and adds it to the requirements.

## Decided

- 2026-12-02 (reviewer team, WORK_PLAN C54): **team decision**, recorded by Avaneesh Kumar Verma.
  Supersedes the reviewer list of R3 (2026-11-25); R3 itself is kept below as it was.
  - [x] **Aryan Gupta (project guide) does no more review work.** He recorded **no** review decision (0 in
    git on 2026-12-02); any decision of his would stay as recorded history and keep counting. The tool
    refuses new review decisions and navigation labels from him (`former_reviewers` in `reviewers.yaml`).
    Whether he still rates M1 answers is open (K3 above).
  - [x] **Aayan Mehrotra is re-added as a reviewer.** He was **removed on 2026-11-25 under R3** (WORK_PLAN
    C36) and is **re-added by team decision on 2026-12-02**. His id is **`mehrotra`**: on the command line
    he is named `mehrotra` or by his full name, never by first name, so he is never mixed up with Aryan
    Gupta. No history is mixed up: no decision, label or rating exists under either name; the earlier
    records that name him are his own (the original plan's author list, and "Aayan" as the requester of
    `draft-r1-03`). Because he requested `draft-r1-03`, the no-self-approval rule keeps him off those 20
    drafts.
  - [x] **Navigation labels: unchanged** (Avaneesh Kumar Verma and Sanvi Bhardwaj on every task, C53a).
  - [x] **R5 (dev/val and test): Avaneesh Kumar Verma, Sanvi Bhardwaj and Aayan Mehrotra**, each task blind
    and by all three, agreement Fleiss' kappa over 3 raters. Checked first: no R5 decision existed (no
    decision of any kind in git). Aayan took no part in the joint "lead_researcher" approval, so his R5
    decisions are independent of it.
  - [x] **Audit fixes: Sanvi Bhardwaj or Aayan Mehrotra** (never Avaneesh, who requested them).
  - [x] **Drafts:** `draft-r1-01` Sanvi or Aayan; `draft-r1-02` Avaneesh or Aayan; `draft-r1-03` any of the
    three (in practice Avaneesh or Sanvi: Aayan requested it). A second approval for a draft that lands in
    the test split is never the requester and never the first approver (tool rules, tested).
  - Batches were reassigned with `review.py reassign-batch` (refused once a blind batch has a decision);
    every batch keeps its earlier `assigned_to` in `assignment_history`. `labels-L1-01/02` (Avaneesh, Sanvi)
    are unchanged.

- 2026-12-02 (RQ9 navigation labels, WORK_PLAN C52): decided by **Avaneesh Kumar Verma**.
  - [x] **N1 = union primary, intersection as sensitivity; both reported.** Each dev/val task has two
    independent navigation labels. The reference "needed" set for navigation precision/recall is the
    **union** of the two (needed by at least one reviewer) as the primary analysis, and the
    **intersection** (needed by both) as a sensitivity analysis. Both are always reported
    (`benchmark.nav_labels.reference_sets`, `review.py nav-reference`). Agreement (kappa) is computed
    first, on the raw labels.
  - [x] **Q3 scope confirmed:** "all dev/val tasks" means all dev/val tasks E+OKF will run on: the 36
    pilot dev/val tasks now, and every new task approved into dev/val later (WORK_PLAN C30). The queue
    is extendable (`review.py nav-extend`), and all of it is labelled before any E+OKF run.

- 2026-12-01 (RQ9, WORK_PLAN C49): decided by **Aryan Gupta (guide) and Avaneesh Kumar Verma**. The guide
  answered Q1–Q6 and Avaneesh agreed.
  - [x] **Q1 = (a)**: RQ9 is added as an extra, exploratory question. E → E+OKF runs on dev/val first and is
    reported separately from the A–E headline. The held-out test split runs only once, at the end, with
    everything else.
  - [x] **Q2 = (a)**: two manifests (producer-only bundle and enriched bundle) with no new system id. The
    "navigation off" control **is** run as well (this changes the earlier recommendation to skip it).
  - [x] **Q3 = as proposed, but ALL dev/val tasks are labelled (no subset)**. Two of the three reviewers label
    each task, blind to navigation output, before any E+OKF run, against the frozen bundle hash. A
    double-labelled set measures agreement.
    - **Clarification (2026-12-02, WORK_PLAN C52; not a new decision):** Q3 is read strictly as "two
      reviewers per task, all tasks". Every dev/val task (36: 24 dev, 12 val) gets two independent
      labels from two of the three reviewers (seed 42, load-balanced: 24 labels per reviewer, 12 tasks
      per pair). Because every task is double-labelled, the double-labelled set **is all tasks**:
      agreement (kappa) is computed over all tasks, and there is no separate agreement subset.
    - **Clarification (2026-12-02, WORK_PLAN C53a; decided by Avaneesh Kumar Verma, not a new decision):**
      "two of the three reviewers" means **the same two for every task**: **Sanvi Bhardwaj and Avaneesh
      Kumar Verma** label all 36 tasks (36 labels each, 72 in total). **Aryan Gupta does not label**
      navigation, and he has been informed. Agreement is **Cohen's kappa over all tasks** (one fixed pair
      of raters), still with no separate subset. The queue was reassigned before any label existed (0
      labels recorded, checked first). The bundle hash (sha256:3e63221f…) and the 20 holds are unchanged.
      Disclosed in the paper: one labeller is the system's developer and labels blind to system output
      (`docs/PROJECT_REPORT.md` §12).
  - [x] **Q4 = (b)**: the research bundle is built from wave-1 code only. The app keeps the full bundle.
  - [x] **Q5 = yes**: enrichment review for research is approve/reject only, with no reviewer edits.
  - [x] **Q6 = yes**: fix the token budget and the citation width before any real enrichment run.

- 2026-11-29 (System E+OKF, WORK_PLAN C45): Avaneesh accepted the recommended defaults.
  - [x] **O1 = (a)**: E+OKF is not in the dev/val runs for now. A–E run as planned; E+OKF stays built but
    unused until the research-plan item (RQ9, Part 5 of the OKF task) has Avaneesh's and the guide's OK.
    Then (b): an extra system on dev/val, reported separately, never in the A–E headline. (c), the held-out
    test split, only if RQ9 is accepted.
  - [x] **O2**: the navigator for E+OKF stays the fixed 7B (one model on the 6 GB GPU).
  - [x] **O3**: the brief stays background (no `[okf:…]` tags; E's gate is unchanged).
  - [x] **O4**: seeds stay lexical search over the hashed bundle files.

- 2026-11-28 (blind-rating key, WORK_PLAN C43):
  - [x] **K1 = (b)**: accept method A's recovered key for `m1-rating-01`. Re-sampling with seed 42 rebuilt
    bytes whose sha256 equals the stored `key_sha256` exactly; method B contradicts nothing (35 of 35 unique
    matches agree; on the 5 answers that two systems wrote word for word, A's pick is one of the two). The key
    was written once outside the repo (`C:/EIH_keys/m1-rating-01_key.json`) and is never committed or printed.
    `m1-rating-02` is not built.
  - [x] **K2**: the key holder is **Abdon William Luiz**, who is not a rater and not on the team. The raters stay
    Avaneesh Kumar Verma, Sanvi Bhardwaj and Aryan Gupta. Hand-off: the key file goes to the key holder,
    every local copy is deleted, and the key holder runs `review.py verify-key` once
    (`docs/M1_PROTOCOL.md`, `docs/REVIEW_GUIDE_BENCHMARK.md`).

- 2026-11-25 (team answers to all open items): decided by CODE RAD for the team, with Avaneesh.
  - [x] **G1**: closed by C31.
  - [x] **G2**: skip Mode Q on the ~234 newly approved dev/val tasks. Run them only if the GPU is
    otherwise idle. No claim may use them (WORK_PLAN C35).
  - [x] **R1**: review in queue order at the current pace: blind ratings and the test-task
    correctness pass first. No extra reviewer hours (C36). With 3 reviewers instead of 4 the review
    takes longer. At 3 × ~25 reviews/day (~75/day), R1's ~1,000 reviews take about 13–14 working
    days instead of ~10 (ESTIMATED). With R5 and F2 added (~1,250 reviews) it is about 17 working
    days (ESTIMATED; `docs/REVIEW_GUIDE_BENCHMARK.md`).
  - [x] **R3** (reviewer list superseded on 2026-12-02 by C54, see above): the reviewers are **Sanvi
    Bhardwaj, Aryan Gupta, Avaneesh Kumar Verma**. Aayan and
    Radhesh are removed (C36). **Disclosure for the paper:** one of the three benchmark reviewers,
    Aryan Gupta, is the project's supervisor (Mr. Aryan Gupta, UPES, the project guide), and Avaneesh
    Kumar Verma is the system's developer (`docs/PROJECT_REPORT.md` §12). Every queue and rating slot
    of Aayan or Radhesh was reassigned (seed 42, load-balanced). No decision or rating had been
    recorded by anyone, so none was superseded.
  - [x] **D12 note (2026-11-25)**: the 2026-10-06 D12 entry below is kept as it was. The reviewer
    pool for the test-task pass is now Sanvi Bhardwaj, Aryan Gupta and Avaneesh Kumar Verma.
  - [x] **R5**: "lead_researcher" was all three reviewers jointly (Sanvi Bhardwaj, Aryan Gupta,
    Avaneesh Kumar Verma). A joint approval is not an independent one, so each of the three
    re-reviews, blind and independently, the 44 pilot tasks with `human_approved_by:
    "lead_researcher"`, which include the 10 calibration tasks. Agreement on them is Fleiss' kappa
    over 3 raters. `human_approved_by` is updated only after the re-review (C37). Queue:
    `calibration-01` (10), `r5-independent-01` (10), `test-correctness-01..04` (24; see C37 for the
    third test-task review).
  - [x] **L2**: the drafted-task approval rules in `docs/REVIEW_GUIDE_BENCHMARK.md` (four checks;
    approve/fix/reject) are confirmed as written.
  - [x] **F2**: EIH-Fresh goes back to ~150 tasks (~300 reviews at 2 each). Reverses C27 (C38).
  - [x] **P2**: Mode P runs a seeded random sample of ~50 bugs per set, across all 8 Mode P sets and
    all systems (seed 42). Supersedes D6 / C28 "Defects4J first" (C39). The sampling plan is
    `docs/MODE_P_SAMPLE.md`, fixed before any run. GPU: rough estimate 200–300 GPU-h (ESTIMATED),
    to be re-measured on the first set.
  - [x] **D10**: delete merged branches only; keep every unmerged branch. The exact deletion list
    waits for explicit approval (PR description); nothing has been deleted.
  - [x] **D13**: the dataset spec is binding: EIH-SWE is 400–500 tasks. The paper text is corrected
    to the real data: 26 repositories in 8 languages (`datasets/registry.yaml`) and 22 task types plus
    `unknown` (`knowledge/schemas/tasks.py` `TaskType`, 23 values) (C40).
  - [x] **C-9, C-10**: references [9] and [10] are removed (C41, `docs/CITATION_AUDIT.md`). The frozen
    `docs/original_plan.md` still cites them.
- 2026-11-23: **T16 = option (a)**: tree-sitter only for new waves 2–4; wave 1 unchanged (WORK_PLAN C34). Tree-sitter runs as WebAssembly in Node (Smart App Control stays on).

- 2026-10-06 (Step 3 "go"):
  - **M1** approved with guardrails: candidate correctness measures are compared against 30–50 blind
    human ratings; the measure is chosen by agreement with humans BEFORE any system-level comparison;
    raters never see the system; the threshold is set on dev/val from the human ratings; token F1 is
    reported alongside.
  - **T1**: keep 2,048; the routing-tier loops are reported as a measured failure.
  - **V1**: keep 3 trials and report the variance.
  - **Audit fixes**: all go into the review queue; nothing is applied before a human verifies them
    against the pinned code; test-task fixes need two reviewers.
  - **Decision table**: L1 (via the queue), L3 (after review), D4 (7B at full context + published
    figures labelled "not measured here", never compared as if run locally), D6, D14 ("completeness
    (proxy)"), F1 (EIH-Fresh 50, change C27), S1, R2, R4, RQ6 = google/gson + expressjs/express,
    citation [2] = arXiv 2601.02522 (venue only once confirmed).
  - **Freeze**: one change set (M1 + verified audit fixes + verified label changes), then one dev/val
    rerun and a re-freeze.
  - **Classifier**: no further tuning.
- D9 (Qdrant 1.15.1) was done before Step 1; the client warns 1.19 vs server 1.15.1, which works.

- 2026-10-06 **A3**: backup exported (`C:/EIH_backups/neo4j_graph_pre_A3_2026-10-06.jsonl.gz`), then
  `test:node:a`, `test:node:b` and their edge deleted. The graph now equals its build record
  (37,066 / 58,982, labels and edge types identical). The log is
  `experiments/results/graph_build/machine_A/graph_maintenance_2026-10-06_A3.json`. The full test
  suite leaves the live graph unchanged.
- 2026-10-06 **A1**: System D adds graph context on every task (WORK_PLAN C23).
- 2026-10-06 **A2**: success = correct AND cites labelled evidence lines.
- 2026-10-06 **D12**: two independent reviewers (from Avaneesh, Sanvi, Aayan, Radhesh) check the
  test tasks' correctness before any tuning sees the test split.

- 2026-10-05: four benchmark fixes (ops-052, ops-053, code-014, rev-045) and 12 evidence fixes,
  approved by Avaneesh (`docs/BENCHMARK_FIXES_2026-10-05.md`, PR #17).
- 2026-10-05: provisional settings num_ctx 12,288, all layers on the GPU (C4).
