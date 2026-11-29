# EIH Work Plan — one laptop, the original plan, nothing missed

**Single source of truth for what is done and what comes next.**
Last updated: 2026-10-05 (late night). Since this date the **whole project is built on one
laptop (laptop-a) by Avaneesh**; there is no second laptop and no task split (change C11).

## 0. Where the plan comes from (read first)

The **original plan** is fixed and is not changed by this file. It is frozen word for word in
**`docs/original_plan.md`** (the Major Project Report of 25/26 Aug 2026), with:

- `docs/PROJECT_REPORT.md` §3 (research questions RQ1–RQ8), §7 (five systems A–E, three
  test modes R/Q/P), §11 (phases 0–12)
- `docs/MASTER_DATASET_SPECIFICATION.md` §1 **locked decisions** (all six dataset tiers
  executed, local models only, **EIH-SWE 400–500 human-verified tasks**, top SE journal),
  §4 dataset registry, §8 order of work, §9 which dataset answers which RQ

These two documents have only received status updates since 2026-10-03; their research
content is unchanged. This file lists the work in order and tracks status. **Any deviation
from the original plan is in §5 (change register), with date and who decided.** If it is not
in §5, it has not changed. Nothing is dropped without Avaneesh's decision.

## 1. Plain words (glossary)

| Term | Meaning |
|---|---|
| **RAG** | Retrieval-Augmented Generation — the core of this project: first **retrieve** the relevant code/docs from the indexed repositories (dense vectors, BM25, hybrid, cross-encoder reranking, knowledge graph), then **generate** a grounded, cited answer from that evidence |
| **System A–E** | The five-system RAG ablation ladder, each adding one capability: **A** LLM only, no retrieval · **B** + fixed hybrid RAG (dense + BM25, fixed top-k) · **C** + task classification and adaptive retrieval · **D** + knowledge-graph augmentation · **E** + quality gate and bounded escalation (the full system). **E + routing** adds task-aware model routing (RQ4) |
| **Mode R** | Retrieval test: did retrieval find the right files/spans? (Recall@K, Precision@K, MRR, NDCG; no generation, cheap) |
| **Mode Q** | Question-answer test: is the answer correct and does it cite the right code? |
| **Mode P** | Patch test: the AI writes a code fix and the project's own tests check it |
| **EIH-SWE** | Our own benchmark of 400–500 human-checked engineering questions (main contribution) |
| **EIH-Fresh** | ~150 brand-new questions for the final, memorisation-free test |
| **Calibration (P0-3)** | Tuning on the 12 practice ("validation") questions, then freezing every setting |
| **Held-out test** | The 24 questions nobody looks at until the very end; run once |
| **Manifest** | The frozen record of every setting, with a fingerprint (hash) |

## 2. Deadlines

**None (C31, 2026-10-06).** Avaneesh removed every deadline from the plan, including the
25 Oct and 15 Nov dates that stood here. Work runs in the order of §3 and `docs/SCHEDULE.md`
until it is done; nothing is cut to save time. Any date set outside this plan (university or
supervisor) is not tracked here.

## 3. The work, in order (original phase numbers in brackets)

Status: ✅ done · 🟡 started · ⬜ not started. Each step is one branch and one PR.

| Step | Work | Original | Status 2026-10-05 |
|---|---|---|---|
| 1 | RAG corpus: ingest + index (Qdrant vectors, BM25) the 6 wave-1 repositories (Flask, FastAPI, Requests, Pytest, Sphinx, Pylint) | Phase 0 | ✅ 48,046 chunks |
| 2 | Local LLMs 1.5B / 3B / 7B installed, measured, routing wired; job queue; single config `configs/inference.yaml` | Phase 1 | ✅ PRs #4, #8, #10 + audit |
| 3 | Measurement and validity fixes from the restore-original-plan audit (§5 C6–C7, C12–C18) | P0 audit | ✅ branches `feat/m5-live-calibration`, `restore-original-plan` (PRs to merge) |
| 4 | **Fix oversized chunks**: 3,485 of 48,046 chunks exceeded BGE's 512-token window (wrong tokenizer, long functions/paragraphs/lines never split, code between definitions dropped, wrong sub-chunk line ranges). Fixed; re-ingested into `eih_knowledge_v2` (53,905 chunks, 0 over 512, every line covered); retrieved chunks now carry line ranges into the prompt and citation check | Phase 0 | ✅ branch `fix/ingestion-chunk-size` |
| 5 | **Own knowledge-graph builder** (AST + Git history) and the graph for the 6 repositories: 37,066 nodes / 58,982 edges in Neo4j, every indexed file has a node, graph preflight passes; System D now injects relation-stating graph context (it injected 0 chunks before) | Phase 3 | ✅ branch `feat/knowledge-graph-wave1` |
| 6 | Answer locations (retrieval labels) for dev + val: 16 tasks corrected (benchmark v1.1, approved), 36 labels / 78 spans with 0 open issues; human check via `docs/RETRIEVAL_LABELS_REVIEW.md`; the 24 test questions are labelled only right before the final run (decided) | Phase 4 | 🟡 awaiting Avaneesh's review |
| 7 | **Calibration** on the 12 practice questions with the live 7B; freeze the manifest. Must include the strategy score thresholds: with the current fixed thresholds 2–5 of the 36 dev+val questions get **zero** hybrid evidence (fused scores 0.58–0.96), which would starve C/D but not B (D17) | P0-3 | ⬜ |
| 8 | Mode R on our questions: **implement** Recall@K, Precision@K, MRR, NDCG@K (not built yet — plan §9.2) and run them; re-measure reranker energy in batches | Phase 5 | ⬜ |
| 9 | Mode Q: Systems A–E on the dev + practice questions | Phase 6 | ⬜ (job queue ready; A/B/C smoke-verified) |
| 10 | System E + routing (1.5B→3B→7B) vs E for RQ4 | Phase 1 / RQ4 | 🟡 system implemented (`system_e_routed`), not yet run |
| 11 | **EIH-SWE annotation tool** (schema v2, validator, SHA-256 task fingerprint — plan §8.2; not built yet) and **annotation to 400–500 questions** — continuous from now on | Phase 4 | 🟡 60 exist |
| 12 | **Licence audit** of every external dataset (blocking for downloads) | spec §4.1 | ⬜ |
| 13 | External Mode R: RepoBench, CrossCodeEval | Phase 5 | ⬜ |
| 14 | External Mode Q: CodeRepoQA (1,000 stratified), StackRepoQA (1,318) | Phase 6 | ⬜ |
| 15 | Large-AI-model baseline (spec §7.3, decision D4) | spec §7.3 | ⬜ data from the long-context probe exists |
| 16 | Code splitting (tree-sitter) for Java, Go, Rust, JS/TS, C/C++ | Phase 2 | 🟡 built 2026-11-23 (WASM, C34), waves 2+ only; validated on 6 repos (`experiments/results/chunking/`); awaiting review |
| 17 | More projects: corpus waves 2–4 (≥ 8 repos, ≥ 4 languages) + their code map | Phase 3 | ⬜ |
| 18 | Security-risk slice: Big-Vul / PrimeVul (500 each, classification, RQ4) | spec §8 phase 6 | ⬜ |
| 19 | Mode P patch harness incl. the **agentic** routing tier of Fig. 6.1 (not built yet): Defects4J → BugsInPy, CodeFlaws → SWE-bench Lite, SWE-bench Pro (731), SWE-rebench (~500) → Multi-SWE-bench flash (300), SWE-bench Multilingual (300). **Scope (C39):** a seeded random sample of ~50 bugs per set (seed 42; all 8 sets, all systems), fixed in `docs/MODE_P_SAMPLE.md` before any run; GPU: rough estimate 200–300 GPU-h (ESTIMATED), re-measured on the first set | Phase 7 | ⬜ (C39) |
| 20 | Systems studies: scalability 10K→500K chunks, resilience / fallback, latency breakdown | Phase 8 | ⬜ |
| 21 | Build EIH-Fresh (~150 post-cutoff questions, fingerprinted, frozen; ~300 reviews at 2 each; C38 reverses C27's cut to 50) and run it once | Phase 9 | ⬜ |
| 22 | Final held-out test, once, N = 5; Pareto frontier; ablation deltas Δ(A→B)…Δ(D→E); CO₂e per successful task | Phase 10 | ⬜ |
| 23 | Optional human study (8–12 participants) if ethics approval is obtained | Phase 11 | ⬜ optional |
| 24 | Project website: overview, live demo, results dashboard (API contract v1 done) | added (C8) | 🟡 `web/` app (chat, knowledge, review, results, status) and `/v1/trace` + `/v1/trace/stream` implemented 2026-11-23 |
| 25 | Paper, written alongside from the first real results; reproducibility package | Phase 12 | ⬜ |
| 24a | **OKF knowledge layer (app feature, C33)**: Open Knowledge Format producer, consumer, validator, explorer and human-agent proposal/approval workflow, synchronised to Qdrant and Neo4j; chat navigator index → concept → link (C44). Not part of Systems A–E | added (C33, C44) | 🟡 built and live-tested 2026-11-23 (`docs/okf.md`); awaiting Avaneesh's review |
| R | **Post-SSD recovery (C32)**: tools, Ollama 0.35.1 + pinned models, Qdrant `eih_knowledge_v2` re-ingest, Neo4j access + graph rebuild, measurement rules re-checked on driver 621.01 | recovery | 🟡 all restored and verified 2026-11-23 except the driver-621.01 re-check of the measurement rules (branch `fix/post-ssd-recovery`) |

Supporting corpora (spec §4): CommitBench (reference for our own commit layer), LogHub (log
analysis), SWE-bench Multimodal (diagram track) — used as the spec describes, not as benchmarks.

## 4. Open decisions (Avaneesh, with the supervisor where noted)

| # | Decision | Recommendation |
|---|---|---|
| D3 | **Closed (C31): no deadlines.** What "experiments complete" meant on 25 Oct | — |
| D4 | **Decided 2026-10-06 (C28).** Large-AI-model baseline (spec §7.3) | The 7B at the largest context that fits (16K measured) + cited published figures |
| D6 | **Decided 2026-10-06 (C28); superseded 2026-11-25 by C39** (seeded ~50 bugs per set, all 8 sets; ASK_ME P2). Mode P scope (one person now) | Defects4J first; the rest in the order of step 19 as time allows |
| D9 | **Done (Qdrant 1.15.1 running).** This laptop's Qdrant is v1.13.2; `docker-compose.yml` pins v1.15.1 | Snapshot, then upgrade (needs OK: recreates the container) |
| D10 | **Decided 2026-11-25 (ASK_ME D10):** delete merged branches only, keep every unmerged branch; the exact list waits for explicit approval before anything is deleted. Delete old merged / unused branches | After this plan is merged (needs OK) |
| D12 | **Decided 2026-10-06:** two independent reviewers check the test tasks before any tuning (queued). *Note 2026-11-25 (C36, C37): the reviewer pool is now Sanvi Bhardwaj, Aryan Gupta, Avaneesh Kumar Verma; each of the three reviews every test task (R5).* Blind labelling of the 24 test questions (one person can't be blind to their own system) | Label them before the systems are tuned, freeze the labels, record the date |
| D13 | **Decided 2026-11-25 (C40):** the spec's 400–500 is binding; the paper text now says 26 repositories (8 languages) and 22 task types + `unknown`. The original documents disagree with each other: EIH-SWE "~300–450 tasks" (report §11) vs "400–500" (spec §1, locked); "28 repositories" (report §8.1) vs 26 in `datasets/registry.yaml` since it was first committed; "21 task types" (report §6.2) vs 22 + `unknown` in the code since the first commit | Treat the spec's locked 400–500 as binding; correct the two counts in the paper text |
| D14 | **Decided 2026-10-06 (C28).** Quality metric "completeness" (plan §9.2) has no evaluator yet (evidence coverage is the closest) | Add a completeness evaluator, or define coverage as completeness in the paper |
| D15 | **[9] and [10]: decided 2026-11-25 (C41), removed.** Still open: citation [2]'s DOI is unconfirmed (`docs/CITATION_AUDIT.md`) | Confirm [2]'s DOI in the ACM DL before submission, or cite arXiv:2601.02522 only |
| D17 | **Resolved 2026-10-06 (C26).** Strategy score thresholds (0.50–0.70) were uncalibrated: 2–5 of 36 dev+val questions get zero evidence under C/D strategies (measured 2026-10-05) | Calibrate thresholds in step 7 on dev/val only; never per-task |
| D16 | System C's answer to dev task 010 differed between two runs (778 vs 292 tokens) at temperature 0, seed 42 | Calibration (3 trials per task) measures run-to-run variance before any claim |

## 5. Change register — every deviation from the original plan

| # | Date | Change | Decided by | Why |
|---|---|---|---|---|
| C1 | 2026-10-03 | Team smaller than the 3–4 members the plan assumed | fact | see C11 |
| C2 | 2026-10-05 | Systems A–E use one fixed model, `qwen2.5-coder:7b`, all layers on the GPU; routing 1.5B→3B→7B is evaluated as an extra system (RQ4 unchanged) | Avaneesh | A–E then differ only in search/checking |
| C3 | 2026-10-05 | Retry (escalation) steps 2 → 3 (spec open decision 5) | Avaneesh | At 2 the strongest retry step was unreachable |
| C4 | 2026-10-05 | Context 12,288 tokens; thermal rule 90 °C → cool to 65 °C, repeat. The output limit was set to 1,024, then **restored to the plan's 2,048** (C17) | Avaneesh / evidence | Measured: largest prompts ~9K; 7B fits at 12K, slows 5–7× from 20K |
| C5 | 2026-10-05 | CO₂e uses India's grid (713 gCO₂e/kWh), not the UK default (233) | `.env` | The laptop is in India; the UK value was a stale default |
| C6 | 2026-10-05 | Manifest built from the real settings (hash `aa733133d041f11c` → `bc6c83d062f075d9`) | fix | The old manifest (gpt-4o-mini, temp 0.1, 2 repos) was never what ran |
| C7 | 2026-10-05 | System A gets a "no project files" prompt | fix | With the evidence-only prompt A refused every question |
| C8 | 2026-10-05 | Project website added | Avaneesh | Addition; nothing removed |
| C9 | 2026-10-05 | The first version of this file had dropped original items (400–500 questions, licence audit, external datasets, EIH-Fresh, systems studies) | — | **Reverted** — all restored above |
| C10 | 2026-10-05 | Calibration uses the local 7B, not gpt-4o-mini as the M5 audit wrote | locked decision | Spec §1 (local only) overrides the audit |
| C11 | 2026-10-05 | **One person, one laptop (laptop-a).** All former laptop-b work is in §3. Work laptop-b already merged is kept (escalation fix, 36 retrieval labels, API contract v1, Qdrant healthcheck). Laptop-b's unmerged graph builder is **not** used; we build our own (step 5) | Avaneesh | Avoid drift and miscommunication between two laptops |
| C12 | 2026-10-05 | One config file `configs/inference.yaml` for Systems A–E and all routing tiers; removed the unused `configs/default.yaml` (stale UK/OpenAI values) and paid-API models from `configs/models.yaml` | audit | Single source of truth; locked local-only decision |
| C13 | 2026-10-05 | Systems C–E run the **real** task classifier (they had been given the benchmark's answer-key labels and threshold since 2026-08-20) | audit (fix) | Plan C1/§6.2: classification is automatically inferred |
| C14 | 2026-10-05 | Measurement tiers exactly as plan §9.1 (CO₂e and cost ESTIMATED, not DERIVED); CPU energy restored as ESTIMATED (TDP × CPU utilisation × time) | audit (fix) | Plan §9.1, §12 |
| C15 | 2026-10-05 | Plan §9.2 latency decomposition recorded per trial (T_query, T_retrieval, T_rerank, T_context, T_generation) | audit (restore) | It was missing |
| C16 | 2026-10-05 | `system_e_routed` (E + task-aware model routing) added for RQ4 | audit (restore) | Plan C1 / Fig. 6.1 routing; no experiment could run RQ4 |
| C17 | 2026-10-05 | Output limit back to the plan's 2,048 tokens; untimed warm-up before trials | evidence | 1,024 cut off a real answer; one-time loading leaked 16–18 s into a measured trial (plan §10.4) |
| C18 | 2026-10-05 | README title and research questions restored to the original (they had become "Task-Aware Energy-Efficient RAG" and a generic research question); two-laptop tooling removed/archived | audit (restore) | Original plan |
| C19 | 2026-10-05 | Missing evaluator scores are recorded as missing (None), excluded from quality aggregates and counted; the runner used to fill 0.50. Correctness is plain token F1: an unexplained ×1.5 "scale" (capped at 1.0) is removed | fix (Step 1d) | Invented numbers; the ×1.5 inflated every correctness score and appears in no plan or source |
| C20 | 2026-10-05 | Every Mode Q trial is measured with one counter-only NVML window over the whole trial (retrieval, embedding, reranking, all generations); model loads are subtracted and reported separately but counted in CO₂e per successful task. The single-sample reranker estimate is no longer needed | fix (Step 1h) | Plan §2.2/§6.3: full-pipeline energy; retrieval energy was not measured |
| C21 | 2026-10-05 | The manifest binds the retrieval/inference/models config hashes, the task, split and label files, the graph build report and (live) the collection point count and graph node/edge counts; real runs refuse any mismatch | fix (Step 1g) | Plan §7.2: everything not under study is frozen and hashed |
| C22 | 2026-10-05 | RQ3 outcome measured independently of System E's gate: cited line spans vs the human-checked evidence spans (`evaluation/outcome.py`); refusals reported separately | fix (Step 1f) | The gate's own evaluators scored the outcome (circular) |
| C23 | 2026-10-06 | System D = System C's exact retrieval (same strategy, retriever, cut-offs) **plus graph context on every task** (hop depth 2 unless the strategy or an escalation step sets more). Before, D used the graph only when the policy picked a graph strategy (3 of 36 dev/val tasks), so Δ(C→D) measured the policy. Decided before any test-split use; Mode R rerun on dev/val (`mode-r-devval-2026-10-06-A1`): D now adds graph context on 28/36 tasks | Avaneesh (A1) | Plan §7.1: each system adds exactly one capability |
| C24 | 2026-10-06 | Primary success (for CO₂e per successful task and success rates) = correct (lexical F1 ≥ the task's threshold) **and** cites ≥ 1 labelled evidence span (`TrialResult.grounded_success`). The gate-based `quality_constrained_success` (60% System E's own signals) is reported as secondary | Avaneesh (A2) | Success must not mean "passed E's gate" |
| C25 | 2026-10-06 | Task-classifier rules revised from the 24 dev tasks only (generation first; errors in tests = test-failure analysis; error diagnosis = MAINTENANCE since the benchmark has no operations stage; component explanations = ARCHITECTURE; config/utility lookups = requirement retrieval; non-production errors and non-security defects = MEDIUM criticality; writing code/tests +0.15 complexity). Agreement with the benchmark labels, all four fields: dev 3 to 12 of 24, val (untouched) 1 to 2 of 12; per field, val stage 5 to 7, type 7 to 8, complexity 6 to 6, criticality 6 to 6 (`experiments/results/classifier/`) | Step 2a | Plan C1: classification must be inferred; it was right on all four fields for 1 of 4 tasks checked |
| C26 | 2026-10-06 | Score cut-offs (D17): in hybrid retrieval the cut-off now applies to the fused score only (it was also applied to the dense cosine and the BM25 score, so one-retriever hits needed e.g. 0.86 cosine); the fused cut-off of the 5 hybrid-family strategies is 0.25, the largest value that keeps every dev/val task's best labelled-relevant candidate (at the old 0.50-0.60, 13 of 28 tasks lost all labelled evidence). Dense-only (0.70) and sparse strategies unchanged: on dev/val their cut-offs never bind. Mode R after: 0 zero-evidence tasks for every system (C/D had 3); B 5.0, C/D 6.5 text chunks per task | Step 2b (dev/val only) | Zero evidence starved C/D but not B (confound for RQ1/RQ2) |
| C27 | 2026-10-06 | EIH-Fresh = 50 tasks (spec Tier 3 said ~150) | Avaneesh (F1) | Review hours to 12 Oct do not fit 150 two-reviewer tasks |
| C28 | 2026-10-06 | Decisions: D4 large-LLM baseline = the 7B at full context, plus published figures labelled "not measured here" and never compared as if run locally; D6 Mode P = Claude builds the harness, Avaneesh decides, Defects4J stratified subset by 20 Oct, rest after; D14 completeness reported as "completeness (proxy)" = evidence coverage; RQ6 repositories = google/gson (Java) + expressjs/express (JavaScript) from the registry; new EIH-SWE tasks get a fixed stratified 40/20/40 split (seed 42) assigned at approval (S1); sets locked by hash on 12 Oct, later approvals form new held-out sets never merged into the paper's test set | Avaneesh | Step 3 go |
| C29 | 2026-10-06 | Correctness yardstick (M1) to be replaced by the measure that agrees best with 30-50 blind human ratings, chosen before any system comparison; threshold set on dev/val from the ratings; token F1 reported alongside. Applied in ONE change set with the verified audit fixes and label changes, then one dev/val rerun and re-freeze | Avaneesh | 0/648 trials passed the F1 threshold |
| C30 | 2026-10-06 | The 12 Oct hash lock is removed (supersedes the lock part of C28 and the master prompt's "lock sets by hash on 12 Oct"). No lock file and no set fingerprints; `lock_sets` and `draft_tasks.py lock` are deleted. Tasks approved at any time before a set's final run join their split (all in set `eih-swe-v2`); there is no post-lock held-out set. Unchanged: the 40/20/40 split is still assigned by seed at approval, the test split, EIH-Fresh and external sets are still never used for tuning and each is run exactly once. Cost to validity, disclosed in the paper: there is no hash record showing the test set was fixed before its results existed | Avaneesh | Decided after Claude explained the trade-off (recommended moving the lock to ~16 Oct instead) |
| C31 | 2026-10-06 | Every deadline removed from the plan: the 20 Oct target, 21-25 Oct buffer, 25 Oct experiments/paper, 15 Nov final, 9 Oct freeze date and 12 Oct reviewer date. Work runs in step order until done. G1 (GPU shortfall to 20 Oct) and D3 (meaning of 25 Oct) closed; every run keeps its full trials. Decisions whose reason was a date (C27 Fresh = 50; D6 Defects4J subset first) are unchanged until Avaneesh reopens them (ASK_ME F2, P2) | Avaneesh | Instruction of 2026-10-06 |

| C32 | 2026-11-22 | Post-SSD-failure recovery (≈2026-11-01): Python, Git, Docker reinstalled; Qdrant data, Neo4j graph, Ollama + models and `C:\EIH_share` / `C:\EIH_backups` were lost and are rebuilt from the pinned registry and builders. `qdrant-client` pinned to 1.15.x to match the pinned server. NVIDIA driver is now 621.01 (rules were measured on 617.14) and must be re-checked before any measured run | fact / Avaneesh | Restore the state the plan assumes; nothing in the plan changes |
| C33 | 2026-11-22 | **Addition:** Google's Open Knowledge Format (OKF, spec v0.2, reads v0.1) as an application feature (step 24a). Research title, RQs and the A–E ablation ladder are unchanged; OKF is not a research system | Avaneesh | Shared, portable knowledge layer between the user and the agent; nothing removed |
| C34 | 2026-11-23 | Tree-sitter chunking (step 16) applies to **waves 2–4 only**; wave 1 keeps its chunker (proved byte-identical: 53,905 chunks, fingerprint `d5c5e2f6…`). Parsing uses the official **WebAssembly** build of tree-sitter in Node (`tools/treesitter/`), because Windows Smart App Control blocks the native Python binding; Smart App Control stays on | Avaneesh (T16 option (a); WASM route) | Keeps the corpus, manifest and dev/val results of wave 1 valid; no security setting changed |
| C35 | 2026-11-25 | Mode Q on the ~234 newly approved dev/val tasks is skipped; it runs only if the GPU is otherwise idle, and no claim may use those results (ASK_ME G2; `docs/SCHEDULE.md` §3, `EXPERIMENT_PLAN.md`) | CODE RAD for the team, with Avaneesh | No claim uses dev results and calibration uses val; saves ~35 GPU-h (ESTIMATED, 30 s planning rate) |
| C36 | 2026-11-25 | Benchmark reviewers = **Sanvi Bhardwaj, Aryan Gupta, Avaneesh Kumar Verma** (Aayan and Radhesh removed; 3 reviewers instead of the 4 the review plan assumed). Every queue and rating slot of Aayan or Radhesh reassigned (seed 42, lowest expected load first; no decision or rating had been recorded, so none was superseded). Review in queue order at the current pace, blind ratings and the test-task pass first (queue priority of `test-correctness-01..04` 30 → 15), no extra reviewer hours. Disclosed in the paper: Aryan Gupta is the project's supervisor and Avaneesh Kumar Verma the system's developer (ASK_ME R1, R3) | CODE RAD for the team, with Avaneesh | Full names are recorded in `human_approved_by` and the paper; R1's review-time estimate grows from ~10 to ~13–14 working days (ESTIMATED) |
| C37 | 2026-11-25 | "lead_researcher" (44 pilot tasks) = the three reviewers jointly. A joint approval is not independent: each of the three re-reviews the 44 tasks blind and independently (`calibration-01` 10, new `r5-independent-01` 10, `test-correctness-01..04` 24, all assigned to the three), agreement is Fleiss' kappa over 3 raters, and `human_approved_by` is updated only after the re-review. Tool limit: `review.py next` stops serving a test-split item once it has 2 approvals, so the third test-task review needs a one-line change to `ReviewStore.next_item` (follow-up code PR) before the test pass starts (ASK_ME R5) | CODE RAD for the team, with Avaneesh | Independence of the pilot approvals comes only from this blind re-review |
| C38 | 2026-11-25 | **Reverses C27:** EIH-Fresh is ~150 tasks again, as spec Tier 3 says (~300 reviews at 2 each) (ASK_ME F2) | CODE RAD for the team, with Avaneesh | C27's only reason (review hours to 12 Oct) is gone since C31; more tasks give RQ7 real power |
| C39 | 2026-11-25 | **Supersedes D6 / C28 "Defects4J first":** Mode P runs a seeded random sample of ~50 bugs per set across all 8 Mode P sets (step 19) and all systems; seed 42; uniform without replacement over each set's official instance list (all instances if a set has fewer than 50); plan written before any run in `docs/MODE_P_SAMPLE.md`. GPU: rough estimate 200–300 GPU-h (ESTIMATED), re-measured on the first set (ASK_ME P2) | CODE RAD for the team, with Avaneesh | All 8 sets in full were a guessed ~1,300 GPU-h |
| C40 | 2026-11-25 | Paper-facing counts corrected to the real data (D13): **26 repositories in 8 languages** (`datasets/registry.yaml`; the report said 28) and **22 task types plus `unknown`** (`knowledge/schemas/tasks.py` `TaskType`, 23 values; the report said 21). EIH-SWE target 400–500 (spec §1, locked) is binding. `docs/original_plan.md` stays frozen | CODE RAD for the team, with Avaneesh | The original documents disagreed with each other and with the data |
| C41 | 2026-11-25 | References [9] and [10] removed (not found, `docs/CITATION_AUDIT.md`); the sentence citing them in `docs/PROJECT_REPORT.md` §4.3 is reworded without them; the remaining references are renumbered in `docs/PROJECT_REPORT.md` and `docs/SRS.md`. The frozen `docs/original_plan.md` still cites them (ASK_ME C-9, C-10) | CODE RAD for the team, with Avaneesh | No replacement is invented |
| C42 | 2026-11-25 | Review tooling for 3 reviewers and the R5 re-review (completes the C37 tool follow-up): a batch may require more independent reviews than its split's default (`reviews_required`, never fewer; the held-out default of 2 is unchanged for EIH-Fresh and external sets). Set to 3 on `calibration-01`, `r5-independent-01` and `test-correctness-01..04`. These batches are blind: every assigned reviewer is served each task until 3 decisions are in, one decision per person, the outcome is hidden in the CLI and the report, and `kappa` is refused until all reviews are in; agreement = Fleiss' kappa over 3 raters, pairwise Cohen's kappa still reported. R5 coverage checked: 44 of 44 pilot tasks (10 + 10 + 24) have three independent slots. `REQUESTERS` and `PAIRS` = the three reviewers (a test checks them against `reviewers.yaml`); existing batches keep their recorded history. The lost `m1-rating-01` key: recovery attempted (`scripts/recover_rating_key.py`) = **NO MATCH** under the recovery rule (A reproduced the checksum; B unique on 35 of 40, the 5 others are identical answers from two systems), nothing written; decision open in ASK_ME K1/K2. Blind rating now refuses to start until the key holder verifies a batch's key (`review.py verify-key` → `key_verified_at`); new keys go to `C:/EIH_keys/` | Avaneesh (task of 2026-11-25) | Makes C37's third independent test-task review possible, removes the old names from code, and stops ratings while no verified key exists |
| C43 | 2026-11-28 | ASK_ME K1 = (b), K2. The lost `m1-rating-01` key is **accepted as recovered by method A** (seeded re-sampling, seed 42; the rebuilt bytes' sha256 equals the stored `key_sha256` exactly). This overrides C42's strict rule that every answer needs exactly one content match: 5 of the 40 answers were produced word for word by two systems on the same task, so their attribution by content is arbitrary, but their ratings are unaffected, and method B contradicts A nowhere (35/35 unique matches agree, 5/5 ambiguous picks among the candidates). `scripts/recover_rating_key.py --accept-method-a` wrote the key once, outside the repo (`C:/EIH_keys/`); it is never committed or printed. `m1-rating-02` is not built. **Key holder: Abdon William Luiz** (not a rater, not on the team); the key file is handed to the key holder, every local copy is deleted, and the key holder runs `review.py verify-key` once, which unlocks rating. Disclosed in `docs/M1_PROTOCOL.md` and `docs/PROJECT_REPORT.md` §12 | Team decision of 2026-11-28 (via Avaneesh) | The checksum proves the rebuilt key is the original; a rebuilt batch would discard the pre-registered sample for no gain |
| C44 | 2026-11-29 | **App feature (step 24a, extends C33): OKF navigator.** In the chat agent, a navigation step now sits between the question and the answering model: `knowledge/okf/navigator.py` walks the bundle the way OKF intends (root `index.md` → directory indexes → concepts → their Markdown links), asking the small routing-tier model (`settings.okf.navigator_model`, default `qwen2.5-coder:1.5b` from `configs/inference.yaml`; call options from that file only) which listed entries to open, with a strict JSON reply. Every returned id is checked against the offered options, `validate_concept_id` and the bundle; nothing outside the bundle root is read. The existing semantic/lexical search seeds the walk. The answering model gets a knowledge brief (selected concepts with trust tier, status, staleness and derived instructions); `[okf:id]` citations, the citation check and gap proposals are unchanged, and a citation to a concept not in the brief is invalid. Invalid JSON twice or a failed call → deterministic fallback to the old search + link hop, reported as `mode="fallback"`. `/chat` and `/chat/stream` return `okf_navigation` (stream event `navigation`); the Chat page shows a "Knowledge used" panel. **Systems A–E, `system_e_routed` and the experiment harness are unchanged** (no file under `experiments/`, `generation/quality_rag.py` or `apps/api/trace_adapter.py` touched). No research run, no numbers | Avaneesh (task of 2026-11-29) | Concepts reach the model because navigation chose them, not only because search ranked them; app output only, not evidence |

## 6. Routine

- **Start of every session** (Claude does it): `git fetch`, sync the branch with `master`,
  read `PROGRESS-A.md`, say what was done last and what is next in §3.
- **End of every session**: tests → `PROGRESS-A.md` entry → commit on the feature branch →
  push (GitHub = private backup) → Avaneesh merges the PR on GitHub.
- Never push to `master`, never force-push, never delete anything without asking.
- **One plan:** changes go into this file; deviations into §5.

Repository (private backup): https://github.com/kanhaiya27/engineering-intelligence-hub
