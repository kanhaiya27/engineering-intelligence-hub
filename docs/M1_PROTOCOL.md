# M1 protocol: choosing the correctness measure (pre-registered)

Written and committed **before any rating exists** (2026-10-06). It is approved by Avaneesh (Step 3 decision M1).

**Why.** Plain token F1 between long answers and short references never reached a task threshold
(0 of 648 dev/val trials). The correctness yardstick is replaced by the measure that agrees best with
human judgement. It is chosen before any system-level comparison.

## Data

- **Ratings.** 40 blind answers (`benchmark/data/review/rating/m1-rating-01.json`).
  - They are non-refusal, trial-0 answers from the Step 2c dev/val run, spread over SDLC stage × system
    (seed 42).
  - 9 tasks whose question or reference answer has a proposed fix are excluded, decided from the audit
    alone before any rating.
- **Raters.** Each answer is rated by 2 of the 4 reviewers (rotating pairs). *Note 2026-11-25 (WORK_PLAN
  C36): there are now 3 raters (Avaneesh Kumar Verma, Sanvi Bhardwaj and, since 2026-12-02, Aayan Mehrotra in
  place of Aryan Gupta: ASK_ME K3 = b, C55, before any rating), so each answer is
  rated by 2 of the 3 (27 / 25 / 28 answers each, seed 42). Inter-rater agreement here stays pairwise,
  2 raters per answer. Fleiss' kappa over 3 raters applies to the R5 task re-review (`docs/REVIEW_GUIDE_BENCHMARK.md`),
  not to these ratings.* Raters see:
  - the question;
  - the reference answer;
  - the answer;
  - the labelled evidence lines.

  They never see the system, trial or any score.
- **Key.** The blind-id → task/system key is stored outside git (`C:/EIH_backups/`). Its sha256 is in the
  batch file. The selection code reads only task ids from it, never system ids.
  *Note 2026-11-25 (WORK_PLAN C42): the key was lost with `C:/EIH_backups` in the SSD failure. A recovery
  was attempted with `scripts/recover_rating_key.py` from the Step 2c dev/val trial results the batch was
  built from (`modeq-dev-2c-2026-10-06`, `modeq-val-2c-2026-10-06`; pool of 147 trial-0, non-refusal answers
  after the 9 exclusions). (A) Deterministic re-sampling with seed 42 reproduced the stored checksum
  `sha256:bde0ce13…3e00` exactly, using val-then-dev input order (the 2nd of the 4 fixed orders tried).
  (B) The content cross-check found exactly one matching trial for 35 of the 40 answers. Each of the other
  5 is an answer that two systems produced word for word on the same task, so content alone cannot say
  which system it was. A agrees with B on all 35 unique matches, and A's choice is one of B's candidates on
  all 5. Under the recovery rule (every answer must have exactly one content match) this is recorded as
  **NO MATCH**. No key was written and the checksum was not forced. Rating stays blocked: the batch has no
  `key_verified_at` and the tool refuses ratings until the key holder runs `review.py verify-key`. Next
  step: the team's decision in `ASK_ME.md` K1 (rebuild `m1-rating-02` or accept A's key) and K2 (who
  holds the key). New keys go to `C:/EIH_keys/`, outside the repository.*
  *Decision 2026-11-28 (WORK_PLAN C43, ASK_ME K1 = b, K2).*
  - **Disclosure: the key was lost and rebuilt.** The original key file was lost with the SSD. It was rebuilt
    by re-sampling the same pool with the same seed (42), and the rebuilt bytes' sha256 matched the stored
    `key_sha256` exactly, so the rebuilt key is byte-for-byte the original, fixed before any rating.
  - **Disclosure: 5 of 40 answers are word-for-word identical across two systems** (each on the same task).
    For those 5, which of the two systems the key names is arbitrary as far as the answer text goes; the
    ratings are unaffected, because the raters judge the same text either way.
  - The key was written once with `scripts/recover_rating_key.py --accept-method-a` to
    `C:/EIH_keys/m1-rating-01_key.json`, outside the repository. It is never committed, printed or logged.
  - **Key holder: Abdon William Luiz**, who is not a rater and not on the team. The raters are Avaneesh Kumar Verma,
    Sanvi Bhardwaj and Aayan Mehrotra (C55; Aryan Gupta until 2026-12-02, with no rating).
  - **Hand-off:** (1) the key file is given to the key holder; (2) every local copy is deleted (the file in
    `C:/EIH_keys/`, any copy made to transfer it, and the recycle bin); (3) the key holder runs
    `python scripts/review.py verify-key --batch m1-rating-01 --key <path>` once, which checks the sha256 and
    stamps `key_verified_at` in the batch file (a team member commits that one-line change); (4) the key holder
    keeps the file sealed and releases it only after all 80 ratings (40 answers × 2 raters) are recorded. Until
    step 3 the tools refuse every rating.
  - **Limit stated in advance:** the key can be regenerated from the repository (the trial results, the batch
    file and seed 42 are all in git), so its secrecy rests on the raters not doing so. Raters do not run
    `scripts/recover_rating_key.py`, `sample_rating_units` on these trials, or `experiments/m1_selection.py`
    before all ratings are in.
- **Ratings recorded:** correctness 1–5, completeness 1–5, accept yes/no.

## Human targets

- **Continuous:** mean correctness of the two raters (1–5).
- **Binary ("human-correct"):** both raters accept.
- **Inter-rater agreement is reported first:**
  - quadratic-weighted Cohen's kappa on correctness;
  - Cohen's kappa on accept.

## Candidate measures (computed per answer, maximum over the reference and its alternatives)

| Measure | Definition | Note |
|---|---|---|
| `token_f1` | Set-based token F1 (current measure, no ×1.5) | Reported alongside whatever is chosen |
| `ref_recall` | Share of the reference's content tokens (lower-case words of ≥ 3 characters, stop-words removed) found in the answer | Does not penalise extra correct detail |
| `semantic` | Cosine similarity of BGE-small-en-v1.5 embeddings, answer vs reference | 512-token window: long answers are truncated |
| `llm_judge` | The local 7B asked whether the answer states the reference's key facts without contradicting them (YES = 1, NO = 0) | **The judge is the evaluated model: self-preference risk**, disclosed whatever the outcome |

## Selection rule (fixed now)

1. **Primary:** Spearman ρ between the measure and mean human correctness, over the 40 answers. Each ρ
   gets a 95% bootstrap CI (10,000 resamples, seed 42). The measure with the highest ρ is chosen.
2. **Threshold:** the cut-off *t* that maximises Cohen's kappa between (measure ≥ *t*) and
   human-correct. Every observed value is scanned. When several values tie, the midpoint of the best
   range is taken. The kappa and its bootstrap CI are reported.
3. **Report:** ρ, kappa and the agreement table for **every** candidate, plus inter-rater agreement.
4. **Order:** the selection result (measure, threshold, all agreement numbers) is committed **before**
   any system is rescored with it. No measure or threshold may be chosen because it makes a system
   look better. The selection script computes no per-system numbers.
5. **Then (one change set):** the chosen measure and threshold, the verified audit fixes and the
   verified label changes are applied together. Dev/val is rerun once and the config re-frozen
   (WORK_PLAN C29).

## Limits stated in advance

- 40 answers with 2 raters each give a modest sample. CIs will be wide and are reported.
- **Answer style can hint at the system.** System A never cites files. Raters are told not to guess.
- **These are dev/val answers.** The threshold is set on dev/val (allowed) and is never re-tuned on test.
