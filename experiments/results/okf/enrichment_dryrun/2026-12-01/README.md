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
