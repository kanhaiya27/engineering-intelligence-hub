# EXPERIMENT PLAN

Engineering Intelligence Hub — Experiment Design

**Status:** Draft — subject to revision as implementation progresses.

---

## Experimental Design Overview

All experiments follow a common structure:
1. Load benchmark tasks (filtered by SDLC stage, task type, split).
2. Execute the pipeline configuration defined in the experiment config.
3. Log every call to `experiments/results/<experiment_id>/events.jsonl`.
4. Compute quality and efficiency metrics.
5. Store `ExperimentResult` per task.

---

## Named Baselines and Experiments

### Baseline A — LLM Only (No RAG)
**Config:** `experiments/baselines/baseline_a.yaml`

- No retrieval
- Fixed model: gpt-4o-mini
- No quality gate
- No routing

**Purpose:** Quantify the contribution of retrieval. Compare against all other configs.

---

### Baseline B — Fixed RAG + Fixed Model
**Config:** `experiments/baselines/baseline_b.yaml` (Phase-1)

- Fixed retrieval: `dense` strategy, top_k=5
- Fixed model: gpt-4o-mini
- No quality gate, no routing, no reranking

**Purpose:** Quantify the contribution of adaptive elements. Isolates retrieval effect.

---

### Baseline C — Hybrid RAG + Fixed Model
**Config:** `experiments/baselines/baseline_c.yaml` (Phase-1)

- Fixed retrieval: `hybrid` strategy, top_k=7
- Fixed model: gpt-4o-mini
- No quality gate, no routing

**Purpose:** Isolate hybrid retrieval vs. dense-only. Quantify BM25 contribution.

---

### Experiment D — Adaptive Retrieval
**Config:** `experiments/configs/experiment_d.yaml` (Phase-2)

- Adaptive retrieval: task-type driven strategy selection
- Fixed model: gpt-4o-mini
- No quality gate, no routing

**Purpose:** Quantify the contribution of retrieval adaptation alone.

---

### Experiment E — Adaptive Retrieval + Model Routing
**Config:** `experiments/configs/experiment_e.yaml` (Phase-2)

- Adaptive retrieval: task-type driven
- Adaptive model: tier-based routing (SMALL → escalate to MEDIUM if needed)
- No quality gate

**Purpose:** Quantify joint contribution of retrieval + routing adaptation.

---

### Experiment F — Full Pipeline (Adaptive + Quality Gate)
**Config:** `experiments/configs/experiment_f.yaml` (Phase-2)

- Adaptive retrieval
- Adaptive model routing
- Quality gate active (threshold per task type)
- Escalation: up to 2 rounds

**Purpose:** Full system evaluation. Primary comparison against baselines.

---

### Advanced — Graph Augmented + Agent Orchestration
**Config:** `experiments/configs/advanced.yaml` (Phase-3/4)

- Graph-augmented retrieval
- Adaptive routing
- Quality gate
- Agent orchestration for complex multi-step tasks

---

## Ablation Study Matrix

Each ablation disables one component of Experiment F:

| Ablation | Component Disabled |
|---|---|
| ABL-01 | Adaptive retrieval → fixed `hybrid` strategy |
| ABL-02 | Model routing → fixed gpt-4o-mini |
| ABL-03 | Quality gate → no escalation |
| ABL-04 | Graph retrieval → no graph context |
| ABL-05 | Reranking → disable reranker |
| ABL-06 | Quality threshold variation → 0.60, 0.70, 0.75, 0.80, 0.85 |
| ABL-07 | Task criticality variation → LOW vs HIGH tasks only |

---

## Metrics to Collect

### Quality
- Task correctness (vs. ground truth)
- Groundedness
- Relevance
- Code compilation success (for code generation tasks)
- Test execution success (for test generation tasks)
- Aggregated quality score

### Efficiency
- End-to-end latency (ms)
- Input tokens, output tokens
- Estimated cost (USD)
- Estimated energy (joules) — method flagged
- Estimated CO₂e (grams)
- Retrieval latency (ms)
- Number of retrieved chunks

### Engineering Outcome
- Task completion rate
- Number of escalations
- Number of retries
- Rework proxy score

### Proposed Research Metrics
- Energy per Successful Engineering Task
- CO₂e per Successful Engineering Task
- Quality-Constrained Energy Efficiency

---

## Statistical Analysis Plan

- Report mean ± standard deviation (multiple runs with different seeds for variance)
- Pareto frontier plots: quality vs. energy, quality vs. cost, quality vs. latency
- Per-SDLC-stage breakdown
- Per-task-type breakdown
- Per-model breakdown
- Wilcoxon signed-rank test for statistical significance between configurations

---

## Reproducibility Requirements

Every experiment must record:
- `git_commit_sha` of codebase
- Full `ExperimentConfig` as `config.json`
- All random seeds
- Model IDs and versions
- Carbon intensity value and region used
- Hardware: CPU, GPU, VRAM, RAM
- Python version and key dependency versions

---

## Order of work

No dates (WORK_PLAN C31).

| Phase | Experiment |
|---|---|
| Phase-1 | Baseline A |
| Phase-1 | Baseline B, C |
| Phase-2 | Experiments D, E, F |
| Phase-2 | Ablations ABL-01 to 07 |
| Phase-3 | Advanced (graph + agents) |

---

## RQ9 (approved 2026-12-01, exploratory): an OKF knowledge layer with navigation

> **Status: APPROVED 2026-12-01 as an extra, exploratory question (WORK_PLAN C49; ASK_ME Q1–Q6, decided by
> Aryan Gupta (guide) and Avaneesh Kumar Verma).** Proposed on 2026-11-29 (C48). RQ9 was added **after the
> original plan was frozen**: it is not in `docs/original_plan.md` (RQ1–RQ8, not edited). Its results are
> reported separately from the A–E headline (ASK_ME O1 (b), Q1). **Nothing here has been run and there are no
> numbers.** No E+OKF run happens until the harness, research-bundle and labelling work is merged (C50–C52),
> the research bundle is frozen and the navigation labels are done.
>
> The system names above (Baseline A … Experiment F) predate the current ladder. This section uses the
> current names: Systems **A–E** (`docs/PROJECT_REPORT.md` §7.1), **E+OKF** (`system_e_okf`, WORK_PLAN C45).

### Research question

**RQ9: Does an OKF knowledge layer with navigation (index → concept → link) improve answer quality and
groundedness, and reduce tokens/energy per successful task, compared with retrieval over raw chunks alone?**

"Retrieval over raw chunks alone" is System E. "An OKF knowledge layer with navigation" is E+OKF: System E
plus a knowledge brief from the OKF navigator (`knowledge/okf/navigator.py`), which walks the frozen bundle
from the root `index.md` through directory indexes, concepts and their links. The brief goes before E's
retrieved evidence and is background only (no `[okf:…]` tags; E's gate is unchanged, ASK_ME O3). The
navigator is the fixed 7B (O2) and its seeds are lexical search over the hashed bundle files (O4). Each
task is navigated once, before the first attempt (C45).

Two outcomes are fixed **before any run**. The primary outcome is the project's primary success measure in
Mode Q, `grounded_success` (decision A2): correct by the M1 correctness measure chosen from the blind human
ratings (C29), and citing at least one labelled evidence span. The existing `quality_constrained_success`
(composite quality and correctness both at the task's threshold) is reported next to it. The headline
efficiency outcome is CO₂e per successful task (`docs/PROJECT_REPORT.md` §9.3). Everything else below is
secondary.

### Ablation 1: E → E+OKF

- **Data:** Mode Q, the dev/val tasks first. The held-out test split runs **only once, at the end, with
  everything else** (`docs/PROJECT_REPORT.md` §7.3; RQ9 accepted 2026-12-01, ASK_ME O1 (c), Q1). Nothing
  about navigation (budget, seeds, prompt) is tuned on test.
- **Research bundle = wave-1 code only (ASK_ME Q4 = (b)).** The research bundle is produced from the wave-1
  repositories only, with none of EIH's own project documents (a producer option, C50). The app keeps the
  full `eih` bundle. The manifest's `okf.bundle_sha256` is the research bundle's hash.
- **Same frozen manifest:** one manifest, frozen with
  `ExperimentManifest.create_default(okf_bundle="eih", live=True)`, holds both systems, so E and E+OKF share
  every frozen variable (corpus pins, model digest, seed, temperature, output limit, trials per task,
  carbon region). The manifest also records the bundle's content hash, its concept count and the
  navigator's model digest (C45). Its hash differs from the default A–E manifest's, because it carries
  that OKF identity. So E is run again inside it, paired with E+OKF on the same tasks and trials, and not
  borrowed from the A–E run. A–E's prompts are byte-identical with or without the OKF code (C45 test), so the
  rerun of E is the same system; how far it differs from the A–E run's E is run-to-run variation (step 2c).
- **Preflight:** the run refuses to start unless the bundle on disk, the navigator digest and a committed
  bundle snapshot all match the manifest (`okf_preflight`, C45 and C47).

### Ablation 2: E+OKF (producer-only bundle) → E+OKF (enriched bundle)

- **Bundles:** *P* is the deterministic producer bundle (`knowledge/okf/producer.py`). *P+E* is *P* plus the
  enrichment proposals (`knowledge/okf/enrichment.py`, C46) that a person approved. Each has its own snapshot
  and hash (`python -m scripts.okf_produce snapshot`).
- **What it measures:** what the enrichment pass adds on top of the same layer and the same navigation.
- **Review rule for the research bundle (decided 2026-12-01, ASK_ME Q5):** approve or reject only, no reviewer edits.
  An edited approval makes the reviewer the author (`collaboration.py`), which would mix "enrichment" with
  "human writing".
- **Harness (decided 2026-12-01, ASK_ME Q2 = (a); built in C51):** two manifests that share `system_e_okf`,
  one per bundle (producer-only and enriched). Each stores its own `okf.bundle_sha256`, and a run refuses to
  start if its bundle changed. No new system id; A–E are untouched. **Built (C51):** `python -m scripts.okf_manifest
  freeze --arm producer_only|enriched [--navigation off]`; both arms use the code-only research bundle (the enriched
  one in its own directory, checked at freeze time to be the producer-only bundle plus approved, unedited enrichment
  only). See `docs/okf.md` §2f.
- **Before any real enrichment run (ASK_ME Q6, C50):** the citation prompt gets a token budget (excerpts plus
  the 2,048-token output limit must fit in `num_ctx` 12,288, counted with the real tokenizer), and a cited range
  gets a configurable maximum width in lines; wider citations are rejected or split, and each rejection is
  logged in the run report.
- **Report coverage with the result:** how many thin concepts were enriched, how many failed, and how many
  were rejected. The effect can only come from the concepts that changed.

### Control: navigation off (decided 2026-12-01, ASK_ME Q2)

The "navigation off" control **is run** (this changes the 2026-11-29 recommendation to skip it). It is
`system_e_okf` with the same frozen bundle, selected by a manifest flag, not a new system id (C51). It runs on
**both arms**: producer-only and enriched each get their own control over their own bundle. The
only difference from E+OKF is navigation: the control gets OKF bundle text without the index → concept →
link walk. **Defined in C51 (`docs/okf.md` §2f):** for each task and trial the control gets the top *k* hits of the
same lexical search over the same frozen bundle that seeds navigation, where *k* is the number of concepts the
navigated run of the same arm used for that task and trial (**matched k**, decided 2026-12-01). *k* is read from the
navigated run's frozen trial records when the control is frozen (stored in its manifest with the sha256 of those
records); the control refuses to run if they are missing or changed, so navigated runs come first. The concepts are
rendered by the same brief renderer with the same per-concept limit, in the same block before E's evidence; no
`index.md`, no navigator call, no link following. Remaining differences are the brief's first line and each concept's
`via` label (both name the selection method) and which *k* concepts were chosen (the effect being measured). Every
E+OKF trial records `okf_k`, `okf_k_mode`, `okf_k_target`, `okf_brief_chars` and `okf_brief_sha256`. A top-8
(`max_concepts`) mode exists only as a documented fallback outside RQ9 and is not used for RQ9. Comparing E+OKF with the control separates the effect of
navigation from the effect of extra OKF text in the prompt. A–E are untouched.

### Metrics

| Metric | Kind | Source |
|---|---|---|
| `grounded_success` (Mode Q, M1 measure + labelled span) | existing, **primary** | `experiments/m5/metrics.py` |
| `quality_constrained_success` | existing | `experiments/m5/metrics.py` |
| CO₂e per successful task | existing, **headline efficiency** | `docs/PROJECT_REPORT.md` §9.3 |
| Correctness, faithfulness/groundedness, citation accuracy, refusals (scored as refusals) | existing | §9.2; C22 outcome measure |
| **Navigation precision / recall** against the concepts a person marks as needed for each dev/val task | new | labels: see below |
| **Invalid-citation rate**: share of an answer's citations that point at nothing it was given | new for this comparison | E's existing citation check; E+OKF has no `[okf:]` tags (O3), so this asks whether the brief makes the model cite things that are not in its evidence |
| **Prompt tokens** per trial, and navigation tokens on their own | new split of an existing metric | `okf_navigation_input_tokens`, `okf_navigation_output_tokens` |
| **Navigation share of total energy and latency** | new | `okf_navigation_energy_joules`, `okf_navigation_latency_ms` against the trial totals. Navigation sits inside the whole-trial NVML window (counter read at start and end only). Single calls shorter than a few seconds are below the counter's ~100 ms steps, so the share is reported over batches and labelled with its measurement tier |
| Navigation fallback rate (`mode = "fallback"`) | new | `okf_navigation_mode` |
| Brief size per trial: concepts *k* and characters | new, describes the control comparison (k is matched by design; characters are not) | `okf_k`, `okf_k_target`, `okf_brief_chars` (C51) |
| **Cited-range widths** of the enriched bundle: distribution (min, quartiles, max) of accepted citation widths in lines | new, ablation 2 (decided 2026-12-01) | enrichment run report `citation_widths` (min, q1, median, q3, max, counts per width; computed by `citation_width_metrics`, C51) |
| **Share of whole-block citations**: accepted citations equal to a whole ≤40-line block as shown (38 of 71 in the C50a 20-concept dry run) | new, ablation 2 (decided 2026-12-01) | computed automatically (C51): every citation tag record carries `whole_block` (equals one block/excerpt exactly as shown) and `sentence_kept`; the run report's `citation_widths.whole_block_share`. Unit = distinct accepted citations per concept, the unit of the dry-run README (the function reproduces 38 of 71 and 33/15, 60/30, 20/1 from the 2026-12-01 dry-run reports). A citation often means "somewhere in this block", and human approve/reject is the check that the block supports the sentence |

**Navigation labels (decided 2026-12-01, ASK_ME Q3).** **All** dev/val tasks are labelled (no subset). Two
of the three reviewers label each task: they mark which concepts of the frozen research bundle (concept ids,
keyed to the bundle hash) are needed to answer it. Labels are made blind to any navigation output, before
any E+OKF run, against the frozen bundle hash. Every task is double-labelled, so agreement is computed
over **all** tasks: there is no separate agreement subset (clarification of Q3, 2026-12-02, C52).
**Labellers (clarification of Q3, 2026-12-02, C53a):** the same two reviewers label every task, Sanvi
Bhardwaj and Avaneesh Kumar Verma (36 labels each); Aryan Gupta does not label navigation.
Agreement unit: one (task, concept) needed/not-needed decision over the task's shown concepts plus
any other concept either reviewer marked; the headline is **Cohen's kappa over all tasks** (one fixed
pair of raters), with Fleiss' kappa and the mean per-task Jaccard of the two needed sets alongside. The
queue was built in C52/C53 (`benchmark/nav_labels.py`, `review.py nav-*`; 36 dev/val tasks: 24 dev,
12 val; 18 Flask, 18 FastAPI; 72 labels) with a seed-42 assignment over three reviewers, and reassigned
to the fixed pair before any label (C53a; the old assignment is kept in the queue file). The queue is
extendable: a new task approved into dev/val later (WORK_PLAN C30) is added with `review.py nav-extend`
against the same bundle hash, and labelled before any E+OKF run. **Reference set (ASK_ME N1, decided
2026-12-02):** the union of the two labels is the primary "needed" set, the intersection is a
sensitivity analysis, and both are reported.
Precision = |chosen ∩ needed| / |chosen|; recall = |chosen ∩ needed| / |needed|. Tasks with no
needed concept are reported on their own. The label file lives with the benchmark labels: it never enters
the bundle, and enrichment never reads it (C46 guard).

**Links to the existing questions.**

- **RQ3:** does E+OKF reduce unsupported answers? Measured with the same outcome measure as RQ3
  (`answer_supported`: cited spans against the human-checked evidence spans, C22), with refusals counted
  separately and E's gate unchanged.
- **RQ5:** does the benefit vary by SDLC stage (and complexity, criticality)? Measured with the same
  per-stage breakdown and mixed-effects model as RQ5.

**Statistics.** Paired by task and trial. Per-task continuous metrics use the Wilcoxon signed-rank test,
as in the plan above. Paired success uses McNemar's test (proposed; not yet in `experiments/m5/analysis.py`). Effect sizes are reported with confidence intervals.
Dev/val results are exploratory. RQ9 is reported as an added question, apart from RQ1–RQ8.

### Freeze procedure before any comparison run

1. Produce the research bundle from wave-1 code only (ASK_ME Q4, C50). Check it for benchmark content: no task ids, questions, answers or labels. A text
   search of the 11 mirrored project documents on 2026-11-29 found none; repeat the check at freeze time.
2. `snapshot` it and commit the snapshot file.
3. Freeze the manifest with `okf_bundle=…, live=True` (bundle hash plus the 7B's digest).
4. Make the navigation labels against that bundle hash.
5. Run. Any change to the bundle means a new snapshot, a new manifest and a re-check of the labels for
   the changed concepts.

### Threats to validity

1. **Same corpus, so this is a knowledge-organisation effect, not new information.** The producer bundle is
   built from the same wave-1 repositories at the same pinned commits as the research corpus (AST facts,
   docstrings, links), plus EIH's own project documents. Enrichment reads the same repositories at the same
   SHAs. Any difference between E and E+OKF comes from how the same knowledge is organised, summarised and
   reached, not from facts the corpus lacks. EIH's project documents describe EIH itself, not the benchmark
   repositories: for benchmark tasks they are noise, and a possible leakage path that must be checked at
   every freeze (ASK_ME Q4 asks whether the research bundle should leave them out).
2. **The enrichment model is the answering model.** Enrichment uses `qwen2.5-coder:7b`, the same model that
   answers (and, in E+OKF, navigates, O2). The answerer may agree too readily with its own family's
   summaries. The citation checker verifies that a cited file and line range exist and were shown to the
   model. It does not verify that the lines support the sentence, so a confident wrong summary can pass
   and then be repeated. Human approval is the only check on support.
3. **The bundle hash must be frozen before any comparison run.** A bundle that changes between E+OKF runs,
   or between labelling and running, makes the comparison meaningless. The preflight enforces it (bundle
   hash, navigator digest, committed snapshot); it does not stop someone from re-freezing after seeing
   results, so every freeze is dated and committed.
4. **Enrichment dry-run findings (2026-11-29, run `54d2c1ab2c4b`, 5 concepts).** This is app output from
   `enrich --dry-run --limit 5`, not research evidence and not an estimate. It shows problems to fix before
   a real enrichment run:
   - **Weak self-citations.** Of the 4 modules that completed, 3 cited only their own source file, each with
     one span covering lines 1–400 (`#L1-L400`). Pass 2 rarely used the repositories' docs. The checker accepts
     such a citation because the range exists and was shown. So a "cited" sentence can be supported only by
     "somewhere in the first 400 lines", which is much weaker than it looks. Before ablation 2, the checker
     needs a limit on how wide a cited range may be, or the result must report citation width.
   - **Large modules exceed the context window.** `fastapi/applications.py` failed: its citation prompt
     (12,087 tokens) plus the 2,048-token output limit is more than `num_ctx` 12,288. The call was refused,
     not truncated. As it stands, enrichment covers small modules and skips large ones, so ablation 2 would
     compare bundles that differ mainly on small modules (a size confound). The excerpt budget has to be
     fixed, and coverage by module size reported.
   - **GPU thermal throttling.** The GPU reached 85–88 °C, with hardware and software thermal slowdown
     reported during the run. Latency and energy then depend on thermal state. Enrichment energy is a
     one-off build cost: it is reported apart from per-task energy and never added to CO₂e per successful
     task. Long runs follow the existing rule (log temperatures; above 90 °C, cool to 65 °C and repeat).
5. **The same people review, label and rate.** The navigation labels and the enrichment approvals would be
   done by the benchmark reviewers (since 2026-12-02, C54: Avaneesh Kumar Verma, the system's developer,
   Sanvi Bhardwaj and Aayan Mehrotra; the supervisor, Aryan Gupta, no longer reviews or rates; ASK_ME R3, K3, C54, C55). The navigation labels are made by Sanvi Bhardwaj and Avaneesh Kumar Verma on every
   task (C53a), so **one of the two labellers is the system's developer** (disclosed in the paper). Mitigations:
   labelling blind to navigation and other system output, before any E+OKF run, against the frozen bundle;
   neither labeller sees the other's labels; approve/reject only (no edits); and the audit trail recording
   every reviewer.
6. **More context, not better knowledge.** E+OKF adds prompt tokens. A quality change may come from more
   context, not from OKF's structure or navigation. Tokens are reported, but this is not controlled. A
   control would separate it: E+OKF with navigation switched off, i.e. search plus one link hop, the
   navigator's fallback path. That control is not built (ASK_ME Q2).
7. **Navigator fallback.** When the navigator's reply is invalid twice, the brief comes from search plus
   one hop. Trials in fallback mode are reported, and the analysis is repeated without them.
8. **Contamination.** Enrichment cannot read `benchmark/` (C46 guard and tests). The navigation labels must
   never enter the bundle. The mirrored project documents are checked at each freeze (item 1).
