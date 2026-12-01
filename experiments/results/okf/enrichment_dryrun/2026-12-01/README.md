# Enrichment dry runs, before/after C50 (2026-12-01, laptop-a)

App output, **not research evidence** (no proposals filed, `--dry-run`). Real Ollama output, nothing estimated.

- Model `qwen2.5-coder:7b`, digest `dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364`
  (equals the CLAUDE.md pin), Ollama 0.35.1, driver 621.01, `machine_id` laptop-a. Docker (Qdrant, Neo4j) running.
- Same 5 concepts as run `54d2c1ab2c4b` (2026-11-29), on a copy of the `eih` bundle, one concept at a time:
  `python -m scripts.okf_dryrun_thermal <label> <dir>`, then `python -m scripts.okf_dryrun_compare <dir> …`.
- GPU temperature, utilisation and thermal-slowdown flags were logged every 5 s with `nvidia-smi … -l 5`
  (`gpu_temp_<label>.csv`). Because of that polling, **no energy is reported** (the NVML meter was off).
- Gate: pause until ≤ 65 °C before a concept, and after any concept whose peak exceeded 85 °C; repeat a concept
  whose peak exceeded 90 °C.

| Run | Code | Gate | GPU peak | Samples > 85 °C | Thermal-slowdown samples | Pauses |
|---|---|---|---|---|---|---|
| `before_ungated` | master `90e4fc9` | **start-only (flawed)** | **87.33 °C** | 14 of 72 | 20 (software) | **0: four concepts peaked 86.2–87.3 °C and the run did not pause** |
| `before` | master `90e4fc9` | fixed | 83.99 °C | 0 of 43 | 5 (software) | 0 (never above 85 °C) |
| `after` | C50 branch | fixed | 84.70 °C | 0 of 52 | 11 (software) | 0 (never above 85 °C) |

`before_ungated` is kept as recorded. Its gate only checked the temperature at each concept's start, so it
never paused, which breaks the "pause above 85 °C" rule. The gate was fixed and the run repeated as `before`.

## Results (`comparison.json`)

| Measure | before_ungated | before | after (budget + cap 40) |
|---|---|---|---|
| Prompt overflows refused by the provider (`num_ctx`) | 1 (`applications.py`, 11,967 + 2,048) | 1 (`applications.py`, 11,995 + 2,048) | **0** |
| Concepts refused by the budget | n/a | n/a | 0 |
| Concepts trimmed to fit | n/a | n/a | 1 (`applications.py` cite prompt 12,024 → 10,230 tokens, excerpts cut to 254 lines) |
| Concepts completing both passes | 4 of 5 | 4 of 5 | **5 of 5** |
| Status | 4 dry_run, 1 failed | 4 dry_run, 1 failed | 3 dry_run, 2 nothing_kept |
| `[src:]` tags in the model's cite output: n / median / max width (lines) | 39 / 400 / 400 | 29 / 7 / 400 | 43 / 10 / 400 |
| … tags wider than 40 lines / ≥ 100 lines | 23 / 22 | 11 / 10 | 19 / 18 |
| Accepted citations (distinct): n / median / max width | 19 / 6 / 400 | 21 / 6 / 400 | 20 / 4 / **14** |
| … accepted wider than 40 lines | 4 | 5 | **0** |
| Sentences checked / kept | 61 / 41 | 61 / 36 | 76 / 36 |
| Dropped: invalid citation (of which too wide) | 0 (0) | 0 (0) | 19 (19) |
| Dropped: no citation | 20 | 22 | 21 |
| **Invalid-citation rate, sentences** (dropped for an invalid citation ÷ checked) | 0.000 | 0.000 | **0.250** |
| **Invalid-citation rate, tags** (invalid ÷ evaluated) | not recorded before C50 | not recorded before C50 | **0.442** (19 / 43) |

Before C50 the invalid-citation rate was 0 because a 400-line citation counted as valid. All 19 invalid tags after
C50 are width rejections, and in every case the model copied the whole code-excerpt header unchanged (18 × `#L1-L400`,
1 × `#L1-L69`, a whole 69-line file), although the system prompt said "at most 40 lines".

Per concept, after (`cite` tokens counted with the real tokenizer = Ollama `prompt_eval_count` in all 10 prompts):

| Concept (fastapi) | Draft prompt | Cite prompt (full → sent) | Kept / dropped | Too wide | Peak |
|---|---|---|---|---|---|
| `.github/actions/comment-docs-preview-in-pr/app/main.py` | 2,071 | 4,954 | 8 / 11 | 1 | 84.16 °C |
| `.github/actions/notify-translations/app/main.py` | 8,992 | 7,476 | 8 / 8 | 2 | 84.70 °C |
| `.github/actions/people/app/main.py` | 9,656 | 7,191 | 0 / 14 → nothing_kept | 11 | 83.93 °C |
| `fastapi/_compat.py` | 7,498 | 5,883 | 5 / 7 → nothing_kept (only related-concept items kept) | 5 | 83.51 °C |
| `fastapi/applications.py` | 5,821 | 12,024 → 10,230 (cap 254 lines) | 15 / 0 | 0 | 82.49 °C |

## What this shows (and does not)

- The budget works: no overflow, `applications.py` now completes, and the counted tokens equal Ollama's counts.
- The cap works as a filter: no accepted citation is wider than 14 lines (was up to 400). **But the model does not
  follow the width instruction**: on two modules nothing usable survives (`people/app/main.py`: 0 kept; `_compat.py`: only 5 related-concept items)
  now. The yield on the four modules that also completed before fell from 36 kept sentences (`before`) to 21.
- Run-to-run variation at temperature 0 / seed 42 is visible between the two `before` runs of identical code
  (`people/app/main.py`: 11 vs 7 kept; `applications.py` cite prompt 11,967 vs 11,995 tokens). Five concepts per
  run are far too few for any rate to be more than a description of these runs.

---

# C50a: the citation pass shows the module source in 40-line blocks (branch `fix/okf-citation-blocks`)

Change: pass 2 shows the code and docstring excerpts in consecutive blocks of at most 40 lines, each with its own
`[src:…#La-Lb]` header; the cap stays 40 and wider citations are still rejected (never split). The budget cuts,
splits, then counts (headers included). A citation is accepted when all its lines were shown, also across two
adjacent blocks. An empty module is now skipped (it crashed prompt building before: `list index out of range`,
recorded as "model call failed" in `c50_20`; no model call was made).

Runs (all `qwen2.5-coder:7b`, digest `dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364`, laptop-a;
the code commit is in each run file under `code`):

| Run | Code | Bundle | Concepts |
|---|---|---|---|
| `after` (above) | C50, `ef50d96` working tree | `eih` | the same 5 |
| `c50_20` | C50 (master) at `7b221ee` | `eih_research` | 20 fixed in `sample20_eih_research_seed42.json` |
| `blocks_5` | C50a, `f655a89` | `eih` | the same 5 |
| `blocks_20` | C50a, `f655a89` | `eih_research` | the same 20 |

**The 20-concept sample** (`python -m scripts.okf_dryrun_sample`, committed at `7b221ee` before any run): the 216 thin
`Python Module` concepts of `eih_research` that enrichment would select, minus the 5 above, sorted by module lines at
the pinned commit and cut into 4 equal-count strata (0–23, 25–97, 100–223, 228–4,432 lines), 5 per stratum,
`random.Random(42)`. Repositories in the sample: pylint 11, pytest 4, fastapi 4, flask 1. One pick is an empty
module (`fastapi/openapi/__init__.py`, 0 lines).

## Before vs after the block fix

| Measure | 5: C50 `after` | 5: C50a `blocks_5` | 20: C50 `c50_20` | 20: C50a `blocks_20` |
|---|---|---|---|---|
| Overflows refused by the provider | 0 | 0 | 0 | 0 |
| Prompts trimmed to the budget | 1 (12,024 → 10,230) | 1 (12,219 → 10,239, code cut to 247 lines) | 1 (10,292 → 10,240) | 1 (10,495 → 10,237) |
| Status | 3 dry_run, 2 nothing_kept | **5 dry_run** | 17 dry_run, 2 nothing_kept, 1 failed (empty-module crash) | **19 dry_run**, 1 skipped (empty module) |
| Widest accepted citation (lines) | 14 | 40 | 39 | 40 |
| Accepted citations: n / median width | 20 / 4 | 33 / 7 | 60 / 5 | 71 / 7 |
| … exactly 40 lines | 0 | 14 | 0 | 13 |
| … equal to a whole excerpt as shown (copied header) | 1 | 15 | 30 | 38 |
| Widest `[src:]` tag in the model output | 400 | 40 | 396 | 100 |
| Sentences kept / checked | 36 / 76 | **55 / 76** | 133 / 247 | **147 / 247** |
| Dropped: no citation | 21 | 21 | 77 | 75 |
| Dropped: too wide | 19 | **0** | 16 | **4** |
| **Invalid-citation rate, sentences** | 0.250 | **0.000** | 0.073 (18 / 247) | **0.016** (4 / 247) |
| **Invalid-citation rate, tags** | 0.442 (19 / 43) | **0.000** (0 / 43) | 0.173 (18 / 104) | **0.038** (4 / 104) |
| Width rejections: module source / doc file | 19 / 0 | 0 / 0 | 16 / 0 | 4 / 0 |
| GPU peak | 84.70 °C | 84.93 °C | **86.82 °C** | **85.27 °C** |
| Samples > 85 °C / thermal-slowdown samples | 0 / 11 | 0 / 8 | 19 / 70 | 1 / 48 |
| Pauses (gate > 85 °C) | 0 | 0 | **11** | **1** |

In `c50_20` the 18 invalid tags were 16 too wide (10 copied whole-excerpt headers, 6 ranges the model wrote, 41–115
lines) and 2 citing lines past the end of a file (`ast_walker.py#L106-L109`, a 106-line file). The 4 left in `blocks_20`
are all ranges the model wrote over several blocks (42, 46, 55 and 100 lines), none a copied header.

Per size stratum (20 concepts; kept / checked sentences, width rejections):

| Stratum (lines) | C50 `c50_20` | C50a `blocks_20` |
|---|---|---|
| 1 (0–23) | 14 / 25, 0 (1 failed: empty module) | 14 / 25, 0 (1 skipped: empty module) |
| 2 (25–97) | 42 / 76, 0 | 43 / 76, 0 |
| 3 (100–223) | 42 / 81, 6 (1 nothing_kept) | 45 / 81, 3 |
| 4 (228–4,432) | 35 / 65, 10 (1 nothing_kept) | 45 / 65, 1 |

Modules of up to 40 lines show one block either way, so their prompts are identical before and after; their results
were identical too (same kept/dropped counts), as expected at temperature 0 / seed 42 on the same prompt.

**Pauses.** In `c50_20` the gate paused 11 times and in `blocks_20` once, each after a concept whose peak exceeded
85 °C (85.15–86.82 °C). A pause cannot happen inside a model call, so the temperature was above 85 °C for parts of those
concepts (19 and 1 five-second samples). By the check, 5.5 s after the concept ended, the GPU had already cooled to
54.7–60.5 °C (≤ 65 °C), so each pause lasted 0.2 s. No concept exceeded 90 °C, so none was repeated.

## What this shows (and does not)

- The block fix removes the copied wide headers: no accepted citation is wider than 40 lines, and invalid citations fell
  from 0.250 to 0.000 (5 concepts) and from 0.073 to 0.016 of sentences (20 concepts). No concept is left with nothing
  usable; kept sentences rose 36 → 55 (5) and 133 → 147 (20).
- **The citations are capped, not precise.** The model still often copies a header: 15 of 33 (5) and 38 of 71 (20)
  accepted citations are a whole shown excerpt, many exactly 40 lines. "Cited" therefore often means "somewhere in
  this 40-line block". That is the precision the cap allows; it is not line-level support. Human approval remains
  the only check that a block supports its sentence (EXPERIMENT_PLAN RQ9, threat 2).
- About a third of checked sentences are still dropped for having no citation (75 of 247), unchanged by the fix.
- 20 concepts from 4 repositories, one run each: a description of these runs, not an estimate of rates over the bundle.
