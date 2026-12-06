# Project mode, Phase 1: index the EIH repository (MEASURED, laptop-a, 2026-12-06)

Application only (`project_mode/`); Systems A-E are not involved. Raw numbers: `project_index_check.json`
(`python -m scripts.project_index_check`, final run 17:42-17:43 UTC). RTX 4050 6 GB, driver 621.01,
BGE-small `BAAI/bge-small-en-v1.5` on `cuda:0`, embedded local Qdrant (qdrant-client 1.15 local mode),
WASM tree-sitter service on. GPU: one NVML temperature read before (49 C) and after (70 C), plus the indexer's
guard (one read per embedding flush, pause above 85 C: never triggered). No power reads.

## Index of this repository

| | |
|---|---|
| files indexed | 403 (204 code, 87 test, 89 doc, 23 config) |
| lines | 75,064 |
| chunks (vectors in `eih_project_<id>`) | 5,461 |
| symbols (definitions) | 3,097 (2,875 Python AST, 209 tree-sitter, 11 regex) |
| references (calls / uses / imports) | 31,687 |
| import statements | 2,475 -> 1,062 resolved file-to-file edges |
| modules (folders / packages) | 85, with 241 module-to-module import edges |
| files with parse errors | 0 |
| skipped | 54 default-skip folders, 7 git-ignored or `.eihignore`d folders, 1 git-ignored file, 7 unsupported types, 26 empty |

`.eihignore` (new, repo root) keeps `benchmark/data/` (incl. the held-out split), `experiments/results/`,
`docs/app_measurements/` and `okf_bundles/` out of the index.

## Timings

| run | wall | breakdown (indexer) |
|---|---|---|
| BGE load (once per process, not charged to indexing) | 7.83 s | |
| full index, empty collection | **41.62 s** | parse+chunk 8.94 s, embed 25.87 s, write 6.32 s, scan 0.18 s |
| second pass, nothing changed | **0.22 s** | scan 0.16 s (mtime + size check, 403 unchanged) |
| one file re-indexed (`project_mode/indexer.py`, 17 chunks; stored hash invalidated, file not modified) | **0.29 s** | |

How the full index got from 181.7 s to 41.6 s (all three runs MEASURED on this laptop, same day):

| run | files | chunks | total | embed | write |
|---|---|---|---|---|---|
| 1: no `.eihignore`, every JSON | 501 | 9,353 | 181.7 s | 69.4 s | 82.5 s |
| 2: `.eihignore` + data files > 100 KB skipped, no delete for new files | 403 | 5,459 | 92.4 s | 34.4 s | 48.8 s |
| 3: + SQLite WAL in the embedded Qdrant, one encode call per flush | 403 | 5,461 | 41.6 s | 25.9 s | 6.3 s |

Run 1 also indexed `benchmark/data/` (including `splits_v1.0.json`). That index was deleted right
after (no model or chat ever read it), and `.eihignore` now excludes those folders. A test checks this.
Micro-benchmark behind the WAL change: 3,000 points into the local Qdrant took 24.1 s (one commit per point) and 1.08 s with WAL + synchronous=NORMAL.
All 3,000 were there after reopening.

## Live API check (uvicorn on :8010, real app start-up incl. warm-up and project resume)

Fixture copy of `tests/fixtures/project_mode/sample_project`:
- `POST /projects` -> 201; ready in 1.47 s wall (indexer 1.24 s): 12 files, 29 chunks, 21 symbols, watcher on.
- `GET /projects/{id}/symbols/get_user`: defined `app/db.py:14`; called from `app/auth.py:22` (in `login`) and
  `app/routes.py:17` (in `handle_register`). Correct, checked by hand.
- `GET /projects/{id}/map`: 5 modules, edge `tests -> app`.
- Watcher: a new file `app/payments.py` was searchable **1.64 s** after saving and gone **1.58 s** after deleting
  (debounce 1.5 s).
- `POST /projects` with `C:/` -> 400 "a whole drive is too broad"; a missing folder -> 400.
- `DELETE /projects/{id}` dropped only `eih_project_<id>`; the EIH project stayed `ready`; every project file was still there.
- `/health` 200 throughout; the research collection `eih_knowledge_v2` (Docker Qdrant) is never opened by Project mode.
