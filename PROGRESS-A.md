# PROGRESS — Laptop A (Avaneesh · RTX 4050 6 GB)

`machine_id: laptop-a` · Owns: `routing/` `generation/` `verification/`
`experiments/` `retrieval/` `sustainability/`

Newest entries on top. One entry per working session: what changed, what was
measured (with numbers only if actually measured), what is blocked.

---

## 2026-12-07 - Project mode, Phase 2 follow-up: citation matching and latency

Branch `feat/project-mode-chat`. App-only; `/chat`, Systems A-E, research configuration and collections remain unchanged.

**Changed**
- Citation validation now resolves a basename or partial path to an indexed file when unique, or uses the cited chunk
  to disambiguate it. Unknown paths and files cited from the wrong source still fail closed.
- Added server timing for turn/model setup and check, retrieval sub-stages, scope, module-map/context assembly,
  generation, citation validation and residual time. Project chat reports navigator/proposal calls and retries as zero.
  Generation is capped at one attempt (zero retries).
- The main-chat speed settings were already present in this branch and were verified active: `qwen2.5-coder:7b` for
  both chat paths, navigator set to `same`, proposals disabled, 60-minute keep-alive, model warm-up enabled, and
  IPv4-first localhost active. The real run confirmed the model was resident fully on GPU at context 12,288.
- Added the final ten-question report at `docs/app_measurements/2026-12-07_project_chat/chat_check_latency_after_v2.json`.
  The prior report `chat_check_final_v4.json` contains client elapsed totals only, not stage timings or residency.

**Tests (MEASURED)**
- `pytest tests\test_project_mode`: **67 passed** in 26.33 s.
- `python -m pytest -q`: **852 passed, 1 warning** in 443.78 s (the existing statsmodels warning).
- Focused citation/API regressions: **43 passed** in 13.81 s. `git diff --check`: passed.

**Real-model latency (MEASURED, laptop-a, `qwen2.5-coder:7b`, digest
`dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364`; five hand-written questions per project, not
a benchmark). Before = previous measured client elapsed; after = new client elapsed. Per-stage numbers are server ms
from the after run; exact symbol-index questions do not call the model.**

| Project | Question | Before | After | Retrieval / generation / validation | Result |
|---|---|---:|---:|---:|---|
| EIH | How does Project mode decide which files to index? | 65,855 ms | 208,366 ms | 1,160 / 206,476 / 14 ms | Citations resolve, but the answer still does not explain the file-selection rules; unsupported. Output reached the 1,024-token cap. |
| EIH | How does the chat gate detect small talk? | 43,754 ms | 30,956 ms | 921 / 29,777 / 7 ms | Citations resolve to the chat gate and caller. |
| EIH | Where is `build_module_map` defined? | 127 ms | 246 ms | 0 / 0 / 0 ms | Exact symbol-index result; citation resolves to `project_mode/modules.py:103`. |
| EIH | What would I need to change to add a new chat page? | 111,596 ms | 61,480 ms | 1,209 / 59,938 / 12 ms | Withheld: generated test path `tests/test_web/pages/ChatPage.test.tsx` is not indexed. |
| EIH | How are project chat answers streamed to the browser? | 61,139 ms | 48,922 ms | 1,123 / 47,348 / 14 ms | Citation resolves to the project-chat streaming route. |
| Fixture | How does login work? | 21,979 ms | 18,813 ms | 46 / 18,652 / 5 ms | Citations resolve to `app/auth.py` and `app/routes.py`. |
| Fixture | How are passwords hashed? | 18,818 ms | 16,649 ms | 38 / 16,542 / 6 ms | Withheld: claim names a different file than its cited source. |
| Fixture | Where is `get_user` called? | 31 ms | 55 ms | 0 / 0 / 0 ms | Exact symbol-index definitions/call sites/imports; citations resolve. |
| Fixture | What would I need to change to add password reset? | 14,454 ms | 11,368 ms | 43 / 11,251 / 4 ms | Withheld: claim names a different file than its cited source. |
| Fixture | How does registration work? | 14,511 ms | 13,086 ms | 52 / 12,975 / 2 ms | Citations resolve to `app/routes.py` and `app/auth.py`. |

Retrieval was 38-1,209 ms for model-backed answers; generation was 11,251-206,476 ms; validation was 2-14 ms.
Navigator, proposals and retries were each **0** for all ten questions. Derived mean elapsed: EIH **56,494 -> 69,994 ms**
(one 208-second generation outlier; **23.9% slower**); fixture **13,958 -> 11,994 ms** (**14.1% faster**). The
baseline has no stage timings, so there is no measured before/after stage comparison. Returned citations passed file
reads; this does not establish semantic support, and the unsupported EIH answer plus three withheld answers remain.

**Status / next**: these focused fixes are complete. Phase 2 is still not complete because of the unsupported answer and
remaining fail-closed cases. Stop here; no Phase 3 work started.

---

## 2026-12-07 — Project mode, Phase 2: project pages and chat · branch `feat/project-mode-chat`

**Status: implementation is present; Phase 2 is not complete.** The ten-question local-model review still found one
unsupported answer and several fail-closed fallbacks. Per instruction, no further tuning was done after this review.

**Changed**
- Added the Projects list/open flow, project module map, reindex/delete controls, and project chat page with streaming,
  conversation history, follow-ups, and clickable code citations. Added the Projects navigation link; the existing
  `/chat` page was not changed.
- Project chat uses project-local retrieval and symbol/reference lookup. Compound file-name matching and citation checks
  fail closed when citations are invalid, mismatched to a named file, or unsupported for a proposed change. Scope
  threshold remains `0.653`, tuned only against the supplied hand-written questions; it is not broadly calibrated.
- Measurement script and latest real-model output: `scripts/project_chat_check.py` and
  `docs/app_measurements/2026-12-07_project_chat/chat_check_final_v4.json`.

**Tests (MEASURED)**
- `pytest tests\test_project_mode`: **63 passed** in 10.37 s.
- `python -m pytest -q`: **848 passed, 1 warning** in 254.91 s (the existing statsmodels warning).
- Web: `npm test`: **41 passed**; `npx tsc -b`: passed.

**Real-model review (MEASURED, laptop-a, `qwen2.5-coder:7b`; client elapsed; ten hand-written questions, not a benchmark)**

| Project | Question | Elapsed | Result |
|---|---|---:|---|
| EIH | How does Project mode decide which files to index? | 65,855 ms | Citation checks passed mechanically, but the cited `project_mode/indexer.py` chunks did not support the file-selection rules in the answer. Unsupported; do not count as correct. |
| EIH | How does the chat gate detect small talk? | 43,753 ms | Relevant citations to `apps/api/chat_gate.py` and the global chat caller; manually reviewed as supported. |
| EIH | Where is `build_module_map` defined? | 127 ms | Exact symbol-index result and citation to `project_mode/modules.py:103`; correct. |
| EIH | What would I need to change to add a new chat page? | 111,596 ms | Draft withheld; change validator rejected `ChatPage.tsx` as not indexed. |
| EIH | How are project chat answers streamed to the browser? | 61,139 ms | Citation resolved to the project-chat streaming route; manually reviewed as supported. |
| Fixture | How does login work? | 21,979 ms | Citations resolved to `app/auth.py` and `app/routes.py`; manually reviewed as supported. |
| Fixture | How are passwords hashed? | 18,818 ms | Draft withheld because its named file did not match its citation source. |
| Fixture | Where is `get_user` called? | 31 ms | Exact symbol-index definition, call sites, and import citations; correct. |
| Fixture | What would I need to change to add password reset? | 14,454 ms | Draft withheld because its named file did not match its citation source. |
| Fixture | How does registration work? | 14,511 ms | Citations resolved to `app/routes.py` and `app/auth.py`; manually reviewed as supported. |

Citation file reads succeeded for the returned citations, but this alone does not establish semantic support; the
unsupported EIH indexing answer is recorded above. The fallback cases remain unresolved.

**Next / blocked**: stop here as requested. Phase 2 still needs user direction on the unsupported answer and fallback
cases before it can be called complete. Do not start Phase 3.

---

## 2026-12-06 — Project mode, Phase 1: open and index a project · branch `feat/project-mode-index`

**App only (new product area "Project mode", WORK_PLAN C58).** No change to Systems A-E, experiments/, benchmark/,
retrieval/, configs/retrieval.yaml, the research fields of configs/inference.yaml (only the new `app.projects` block),
the OKF navigator, okf_bundles/eih_research, `eih_knowledge_v2`, Neo4j or any research data. `/chat` is unchanged.
Changes written by an AI coding agent, Claude Opus 5.5. Details: `docs/app_measurements/2026-12-06_project_index/`.

**Done**
- `project_mode/` (new package): `scanner` (`.gitignore` + new `.eihignore`, nested too; skips `.git`, `node_modules`,
  `.venv*`, any folder with `pyvenv.cfg`, `__pycache__`, `dist`, `build`, caches; binaries; files > 1 MB; JSON/YAML/XML/TOML
  > 100 KB as data; lock files, minified bundles), `symbols` (Python `ast`; tree-sitter WASM definitions for JS/TS/Java/Go/
  Rust/C/C++ when Node is present; regex otherwise, incl. calls and imports), `store` (per-project SQLite: files with mtime +
  SHA-256, symbols, refs, imports), `modules` (module map: folders/packages, files, top symbols, resolved import edges,
  external deps), `vectors` (only `eih_project_<id>` collections; any other name is refused), `indexer` (full and
  incremental; reuses `UniversalChunker` and `BGEEmbeddingModel` unchanged), `registry`, `watcher` (watchdog, 1.5 s
  debounce; a changed `.gitignore`/`.eihignore` rescans), `manager`, `gpu` (one temperature read per embedding flush, pause
  above 85 C; never power).
- API `apps/api/routers/projects.py`: `POST/GET /projects`, `GET/DELETE /projects/{id}`, `GET /projects/{id}/map`,
  `POST /projects/{id}/reindex` (`{"full": true}` rebuilds), plus `GET /projects/{id}/symbols/{name}` (defined / called /
  used / imported). The API resumes projects at start (catches up on changes made while closed) and stops watchers on exit.
- Storage: embedded local Qdrant + SQLite under git-ignored `data/user_projects/`, so Project mode needs no Docker.
  The user's folder is only read (tested: bytes and mtimes identical after indexing and after delete).
- Config: `app.projects.model: qwen2.5-coder:7b` is the one model setting (used from Phase 2); plus `data_dir`,
  `qdrant_mode`, `max_file_bytes`, `max_data_file_bytes`, `watch`. `watchdog` added to requirements.txt (6.0.0 installed).
- `.eihignore` in the repo root keeps `benchmark/data/` (incl. the held-out split), `experiments/results/`,
  `docs/app_measurements/` and `okf_bundles/` out of the copilot's index.
- Fixture project `tests/fixtures/project_mode/sample_project/` (Python package, JS client, docs; never collected by pytest).

**Found and fixed during the real check**: the first index of this repo (run 1) included `benchmark/data/` (incl.
`splits_v1.0.json`) and 91 JSON result files (41% of chunks). That index was deleted at once; no model or chat read it.
Hence `.eihignore` and the data-file limit, plus a test that scans this repo and finds no `benchmark/data/` path.

**Measured (MEASURED, laptop-a, BGE-small on cuda:0, embedded Qdrant, tree-sitter on; GPU 49 C before, 70 C after)**

| | |
|---|---|
| EIH repo: files / lines / chunks | 403 / 75,064 / 5,461 |
| symbols / references / imports | 3,097 (2,875 AST, 209 tree-sitter, 11 regex) / 31,687 / 2,475 |
| modules / module edges / file edges | 85 / 241 / 1,062 |
| full index | **41.62 s** (parse+chunk 8.94, embed 25.87, write 6.32; BGE load 7.83 s once, not included) |
| re-index, nothing changed | **0.22 s** |
| re-index one file (17 chunks) | **0.29 s** |
| live API, fixture: open -> ready | 1.47 s; a new file searchable 1.64 s after saving, a deleted file gone after 1.58 s |

Speed-ups were measured along the way (full index 181.7 s -> 92.4 s -> 41.6 s): fewer data files; no delete for files
that were never indexed; SQLite WAL in the embedded Qdrant (3,000 points 24.1 s -> 1.08 s, all present after reopen);
one embedding call per flush. Symbol lookup checked by hand: `get_user` defined `app/db.py:14`, called at
`app/auth.py:22` (`login`) and `app/routes.py:17` (`handle_register`): correct.

**Tests**
- `tests/test_project_mode/`: **24 passed** (scanner rules, `.eihignore`, Python/JS/Go/Java/Rust symbols, tree-sitter merge,
  import resolution, full + incremental + path updates, mtime-only change skipped by hash, collection isolation incl. a
  fake `eih_knowledge_v2`, module map, delete keeps other projects and backups, real watchdog, API, temperature guard,
  embedded store survives reopen, real tree-sitter service).
- Full suite `python -m pytest`: **809 passed**, 0 failed, 0 skipped, 1 warning (existing statsmodels ConvergenceWarning) in 228.49 s.

**Next**: Phase 2 (`feat/project-mode-chat`): `/projects` web page and project chat. **Blocked**: nothing.

---

## 2026-12-06 — Repeated-answer bug + off-topic guard · branch `feat/app-offtopic-guard`

**App path only.** No change to Systems A-E, experiments/, benchmark/, retrieval/, configs/retrieval.yaml, the
research fields of configs/inference.yaml (only `app.chat` changed), the navigator's behaviour, knowledge/okf/agent.py,
okf_bundles/eih_research or research data. No test-split task or benchmark question was used. Changes written by an
AI coding agent, Claude Opus 5.5. Details and raw files: `docs/app_measurements/2026-12-06_offtopic_guard/`.

**Bug: real cause** (stored conversation `84850c1a…`): "what if  i want to understand the whole sdlc process give
me a pdf" was stored as mode **question** ("sdlc" is a topic word), so the follow-up guess was wrong. Its retrieval
found nothing relevant (top code 0.50, Sphinx deploying.rst), and the router sent the previous Flask Q+A as history
with **every** question, so the 7B copied that answer. Its `[code:1]`/`[code:2]` then pointed at the new, unrelated
chunks and passed the citation check. The UI showed what the server stored (not a stale view).

**Done**
- New questions are answered **without** earlier turns. A follow-up is ≤ 6 words (`followup_max_words` 8 -> 6), or
  starts with "continue / elaborate / expand / go on / keep going / carry on / tell me more" at any length.
  A follow-up gets the previous question and answer **quoted** in its prompt ("already shown; do NOT repeat"),
  not as turns, plus code evidence the previous answer did not have.
  `previous_question` skips out-of-scope turns ("continue" after "gajar ka halwa" follows the Flask question).
- **Scope guard** (`app.chat.scope_guard`, `scope_okf_min_score` 0.64, `scope_code_min_score` 0.65): before
  any model call, in scope = top OKF seed score ≥ 0.64 or top code score ≥ 0.65. Otherwise there is no model
  call and a fixed reply ("I can only answer questions about the indexed code … Try: …"), mode `out_of_scope`.
  `force: true` skips the check. The code search of the check is reused by the answer. Thresholds come from 10
  hand-written questions only (on-topic OKF 0.719–0.821 vs off-topic 0.449–0.569; code 0.825–0.888 for the 4
  library questions vs ≤ 0.475); `scripts/app_scope_probe.py`. Defaults in code keep the guard off.
- `notices` on every answer: `no_files` (asked for a PDF / file / email: "EIH only answers here in the chat: it
  can't create files … or send email"; the model is told to answer only the knowledge part); `no_sources` (no valid
  citation: "No source found in the indexed code; this may be from the model's general knowledge."); `repeated`
  (a follow-up ≥ 0.8 similar to the previous answer).
- Web: notices under the answer, an **Ask anyway** button on out-of-scope replies (resends with `force: true`), and
  the Trace shows `mode: question / follow-up / smalltalk / out_of_scope` and the scope-check scores.
- `scripts/app_chat_offtopic_check.py`: the 5-message check in one conversation (20 s gap, one NVML temperature read
  per message, pause above 85 °C).

**Measured (MEASURED, laptop-a, API copy on 8010, 7B `dae161e27b0e…`, GPU 49–52 °C; final run `run4_FINAL.json`)**

| message | mode | time to answer | notes |
|---|---|---|---|
| How does Flask dispatch a request to a view function? | question | 5.88 s (first text 3.68 s) | code:1, code:2 |
| what if  i want to understand the whole sdlc process give me a pdf | out_of_scope | 0.72 s | 0 tokens; OKF 0.631 / code 0.501; notice no_files |
| how to make gajar ka halwa | out_of_scope | 0.28 s | 0 tokens; OKF 0.589 / code 0.456 |
| continue | followup (of the Flask question) | 4.29 s (first text 1.94 s) | notice **repeated** (similarity 0.844) |
| hi | smalltalk | 0.04 s | |

- **Not fully fixed: "continue" still mostly repeats** on this 7B. Old shape (previous answer as a turn):
  identical (1.000, runs 1–2, even with new chunks). Quoted shape: 0.178 in one direct call, but 0.844 through the
  API (runs 3–4): the navigator brief still holds the `flask/views.py` concept. Now flagged with the `repeated`
  notice instead of being shown as new.
- The bug message itself is now out of scope (OKF 0.631, just under 0.64). It is not an EIH topic in the index, and
  "Ask anyway" is offered.

**Tests**
- `.venv311\Scripts\python.exe -m pytest tests\test_api tests\test_knowledge`: **290 passed**, 0 failed (128.54 s).
  New: 11 gate test functions, 2 parametrized (incl. the exact bug message, the file-request regex both ways, thresholds, notices, repeat
  detection), 7 API tests (no history for a new question, out of scope without a model call, Ask anyway, one code
  search, continue after out-of-scope, no_sources, new chunks for continue).
- web: `npm test` **38 passed** (2 new: Ask anyway resends `force: true`, the mode in the Trace, notices), `npx tsc -b`
  clean, `npm run lint` 0 errors (the 3 old warnings). Note: vitest fails to start when run from a lowercase `c:\`
  path in Git Bash; run it from `C:\…`.

**Next**: make follow-ups add new content reliably (e.g. let a follow-up's navigator skip the concepts the previous
answer used); decide whether to lower `scope_okf_min_score` for broad SDLC questions (needs more hand-written
questions, not the benchmark). **Blocked**: nothing.

---

## 2026-12-06 — App chat speed + Trace close button · branch `feat/app-chat-speed`

**App path only.** No change to Systems A-E, experiments/, benchmark/, retrieval/, configs/retrieval.yaml, the
research fields of configs/inference.yaml (provider, fixed_model, fallback_model, routing_ladder, options,
max_output_tokens, keep_alive), the navigator's behaviour, okf_bundles/eih_research or research data.
knowledge/okf/agent.py: two ADDITIVE options, off by default. No test-split task or benchmark question was used.
Changes written by an AI coding agent, Claude Opus 5.5.

**Done**
- **UI**: the "Hide trace" toolbar button is gone. The Trace close ✕ is a 32x32 px button (`.trace-close`) with a
  hover and focus style (checked in Chromium: 32x32 box). When the Trace is closed, a small "▤ Trace" button in the
  toolbar reopens it. The choice is still remembered (`eih.chat.traceOpen`).
- **`configs/inference.yaml` `app:`** (read by `app_config()`; a missing key = the old behaviour):
  `app.chat` chat_model qwen2.5-coder:7b, navigate true, navigator_model `same` (= the chat model), propose_updates
  false, k 5, code_k 4, keep_alive 60m, warm_model_on_start true; `app.api.prefer_ipv4_localhost` true.
- **Router**: navigate / propose_updates / k / code_k / model_id default to None and are filled from the app
  config; a client value still wins. Every answer carries `app_settings` (what ran and where each value came
  from), and the Trace shows "ran with <model> · navigator on (<model>) · proposals off".
- **Stream order**: `... delta, checking, answer, proposals`. `checking` is sent when the text is complete, so
  "Checking citations" ticks on time. `answer` no longer waits for proposals (`proposals_pending: true`). The gap
  call runs after it, and `proposals` brings the result, which is also stored with the answer
  (`ConversationStore.update_meta`). Agent: `answer_stream(defer_proposals=False, checking_event=False)`.
  POST /chat is unchanged (proposals inside the answer).
- **Warm model at start**: `services.warm_chat_model()` loads the chat model with the chat's own num_ctx/num_gpu
  and the app keep_alive (the app's provider only; the research keep_alive 30m is unchanged). It shows in
  `warm_state.chat_model` and in a new `/status` card `chat_model` (model, loaded now, warm state, keep_alive,
  navigator, proposals).
- **IPv4-first `localhost`** (`apps/api/net.py`, API process only): Ollama/Qdrant/Neo4j listen on 127.0.0.1 only,
  and every new Python connection to `localhost` waited for `::1` to fail first.
- Web: `propose_updates` is sent only once the person ticks the Advanced checkbox (new key
  `eih.chat.proposeUpdates`; until then the server default applies). `checking` and `proposals` events handled.
- `scripts/app_chat_timing.py`: times the 3 questions over /chat/stream (one NVML temperature read per question,
  20 s gap, pause above 85 °C).

**Measured (MEASURED, laptop-a, API on 8010 with a copy of okf_bundles; the 8000 API was stopped)**: full table
and raw files in `docs/app_measurements/2026-12-06_chat_speed/`.
- Before (master): first text 24.5–25.4 s, answer 33.6–35.0 s. **Model swap confirmed**: on every question the
  1.5B navigator was loaded (3.9–4.2 s), then the 7B reloaded (6.1–6.4 s); `/api/ps` showed only the 7B before and
  after. Proposals 7.3–8.6 s before `answer`.
- `localhost` vs 127.0.0.1, new connection: 2,407 vs 283 ms. Warm-up Qdrant scroll: 124 s -> 4.8 s.
- **After (new default: 7B navigates + answers, proposals off, IPv4-first): first text 2.0–4.1 s, answer
  3.7–6.0 s**, no model loads during questions. Warm-up load of the 7B at start: 7.9 s, 100 % on the GPU.
- Navigator off: first text 1.1–1.5 s, answer 3.3–3.7 s (`app.chat.navigate: false`). Not chosen: the navigator
  meets the goal and its walk stays visible in the trace.
- 3B as chat model (it also navigates): answer 5.8–9.0 s (incl. a 4.6 s load replacing the 7B), 3 navigator calls.
  Q1 cited `[code:2]` correctly; Q2 and Q3 had **no citations**. Not the default.
- Quality caveat (3 questions only): the 7B navigator gives smaller prompts (3.4–4.6K vs 6.9–9.3K tokens) and
  shorter answers. On Q3 the new answers say pytest collects files that "end with .py" (wrong; master's answer
  was right).

**Tests**
- `.venv311\Scripts\python.exe -m pytest tests\test_api tests\test_knowledge`: **260 passed**, 0 failed (129.62 s).
  New: 3 agent tests (defaults unchanged, deferred order, no proposals event when off), 7 API tests (config fill,
  client wins, old defaults, stream order + stored proposals, warm-up options, keep_alive, warm only when
  configured), 3 config/net tests.
- web: `npm test` **36 passed** (trace close/toggle tests rewritten, a test for `checking`/`proposals`, Advanced
  test updated plus a new one), `npx tsc -b` clean, `npm run lint` 0 errors (the 3 old warnings).

**Next**: a few more app questions to check the 7B-navigator answers against master (Q3 got worse). **Blocked**:
nothing.

---

## 2026-12-06 — Web chat polish (progress, trace, citations, errors, layout, history) · branch `feat/web-chat-polish`

**App path only.** No change to Systems A-E, experiments/, benchmark/, retrieval/, configs/retrieval.yaml,
configs/inference.yaml, the OKF navigator, knowledge/okf/agent.py, okf_bundles/eih_research or any research data.
No test-split task or benchmark question was used. Changes written by an AI coding agent, Claude Opus 5.5.

**Done**
- **Progress while waiting**: stage list with ticks driven only by the existing SSE events (conversation ->
  navigation -> context -> delta -> answer): Understanding question, Searching knowledge, Reading code evidence,
  Writing answer, Checking citations; elapsed-seconds counter; typing cursor; when done "answered in X s · first
  text after Y s" from browser timings (kept after the stored conversation reloads). Stop button while busy.
  **Limit:** the server sends no event between the last delta and `answer`, so "Checking citations" ticks with
  `answer`; the proposal call in that gap (9.46 s in the live run below) shows as "Writing answer".
- **Trace**: Show/Hide toggle (localStorage `eih.chat.traceOpen`, closed by default under 1400 px); collapsible
  Sources used, Code evidence, Navigation walk (closed), Measurements (closed), Proposals; one note "Knowledge
  concepts are machine-generated and not yet human-verified" instead of an Unverified badge per row; cited sources
  marked "cited", uncited dimmed; long paths shortened in the middle with a tooltip; no horizontal scrollbar.
- **Header**: "human: your-id" removed; "Reviewer name" (same localStorage key `eih.reviewer`) on the Review page,
  the Knowledge editor and the stale panel. Chat needs no name.
- **Clickable citations**: [code:N] / [okf:id] (the server's own pattern) render as chips; invalid ones red. Code
  chip -> repo, path:lines and the snippet with line numbers + Copy via new READ-ONLY
  `GET /chat/evidence/code/{chunk_id}` (`services.code_chunk`: one Qdrant point lookup by the existing uuid5 id in
  `settings.vector_store.collection_name`, no writes, no embedding; 404 / 503). OKF chip -> title, type, first 40
  lines via api.concept() and an "Open in Knowledge" link. `api.codeChunk`, `api.renameConversation` added.
- **Errors**: 503 -> box naming the service and the fix (Ollama: start it; Qdrant/Neo4j: `docker compose up -d`;
  model: `ollama pull`); API down (dev proxy 5xx without JSON, or a network error) -> "API not reachable on port
  8000, is the API window running?"; Stop -> "Stopped"; stream error -> message + Retry.
- **Layout**: centred 860 px column, bubbles, welcome + 6 starter questions, answers as GFM Markdown, code blocks
  with language label + Copy, Copy answer, sticky input (Enter sends, Shift+Enter new line, grows to 6 lines),
  "Advanced" popover with the two checkboxes (defaults on, remembered).
- **History**: search (`?q=`), inline rename (PATCH), delete with confirm (DELETE), one-line titles, relative time,
  active chat highlighted. **Responsive**: Trace is a drawer at <= 1100 px, History a drawer behind a menu button
  at <= 800 px.
- Item 9 (status/pipeline cards): skipped; the Status page already shows coloured OK/DOWN cards.
- Bug found by the new tests and fixed before commit: the Markdown renderers were recreated on every render, so
  every chip/code block remounted 4x a second while streaming (now module-level).

**Tests**
- `.venv311\Scripts\python.exe -m pytest tests	est_api`: **101 passed**, 0 failed (485.55 s) (new
  `tests/test_api/test_code_evidence_api.py`, 3 tests, in-memory Qdrant: returns the chunk, writes nothing, only GET,
  404, 503).
- web: `npm test` **34 passed** (15 new in `src/test/chat-polish.test.tsx`; 2 existing tests updated to the new
  Trace and bubble structure), `npx tsc -b` clean, `npm run lint` 0 errors (the 3 old warnings in other files).

**Measured (MEASURED, laptop-a, separate API instance on port 8010 with a copy of the app state, Vite on 5180)**
- One starter question ("How does Flask dispatch a request to a view function?"), qwen2.5-coder:7b (digest
  dae161e27b0e…), code evidence and proposals on: browser "answered in 42.5 s · first text after 30.4 s"; server
  latency 39,132.8 ms (okf_retrieval 14,678.0 · code_retrieval 4,153.0 · generation 10,837.7 · proposals 9,464.1 ms),
  6,878 in / 364 out tokens, citations code:1 and okf:code/flask/src/flask/helpers.py, 0 invalid.
- Horizontal overflow (document and every element that scrolls sideways), Playwright Chromium: none at 1366x768,
  1093x614 (1366 at 125 %), 911x512 (1366 at 150 %), 1920x1080, 1536x864, 1280x720 and 400x800, with Trace and
  History drawers open. Screenshots are outside git.

**Next**: optionally an additive `generated` SSE event (needs a one-line change in knowledge/okf/agent.py) so
"Checking citations" can start when the text is complete. **Blocked**: nothing.

---

## 2026-12-06 — App chat: new conversations, message order, greetings, follow-ups · branch `fix/app-chat-conversation`

**App path only.** No change to Systems A-E, experiments/, benchmark/, retrieval/, configs/retrieval.yaml, the
research fields of configs/inference.yaml, the navigator, okf_bundles/eih_research or any research data. No
test-split task or benchmark question was used. Changes written by an AI coding agent, Claude Opus 5.5.

**Done**
- **New conversation showed nothing until refresh** (web/src/pages/ChatPage.tsx): the effect with deps
  `[conversationId, conv.data, busy]` ran `setTurns([])` on /chat whenever `busy` changed, so sending wiped the
  pending question/answer. Now turns are cleared only on a real conversation switch (not the /chat -> /chat/<id>
  move made by our own stream), the server copy is applied only when new server data arrives and never while
  streaming; on the `conversation` SSE event the chat is added to History at once and the URL is updated without
  clearing; after `answer` the conversation is refetched.
- **Message order** ("hi bro", "continue", "hi bro", then both answers). Root cause, checked in the stored data
  (`GET /conversations/554a5ea4…`): the server stores a question when it is asked and the answer when it
  finishes, ordered by time. "hi bro" (09:40:10) was sent while "continue" was still being answered (answer
  09:40:28): a stopped stream keeps running on the server, and a refresh/second tab can send again. Fixes:
  answers store `reply_to` = their question and are listed right after it (additive SQLite column, old rows keep
  time order); the page cannot send while busy (synchronous guard, so a fast double Enter sends once; Enter
  while busy keeps the text). The two old conversations keep their old order (no `reply_to` on old rows).
- **Greetings skip retrieval**: new `apps/api/chat_gate.py` (word lists + length, no LLM). Small talk gets an
  instant fixed reply (coverage: Flask, FastAPI, Requests, pytest, Pylint, Sphinx, EIH + 3 example questions),
  mode "smalltalk", 0 tokens, same SSE shape, stored like any message, needs no Ollama. Messages may now be 1
  character ("hi").
- **Follow-ups** ("continue", "why?", "example?", "explain that", ...): retrieval/navigation use the previous real
  question + the message through an ADDITIVE `retrieval_query: Optional[str] = None` on `OKFAgent.prepare /
  answer / answer_stream` (None = unchanged behaviour); the model gets the last 6 messages and is asked to
  continue / explain its previous answer; the Trace shows "follow-up of: <question>".
- App settings in a new `app:` section of configs/inference.yaml, read by new `core.inference.app_config()`
  ("application only, never used by Systems A-E"). **Note:** the experiment manifest hashes the whole file
  (`inference_config_sha256`), so that hash changes although no research field changed.

**Tests**
- `python -m pytest tests\test_api tests\test_knowledge`: **244 passed**, 0 failed, 0 skipped (618 s). With an extra `-q` (addopts already has `-q`) pytest prints no summary line, only dots; exit code 0.
- web: `npm test` 19 passed (4 new chat tests; all 4 fail on master's ChatPage), `npx tsc -b` clean,
  `npm run lint` 0 errors (3 old warnings in other files).
- vitest must be started from `C:\...`: from a lower-case `c:\` working directory it loads twice and every
  file fails with "failed to find the current suite".

**Measured (MEASURED, laptop-a, API instance with a copy of the app state, 20 s between questions, GPU 43-46 C)**
One new conversation, qwen2.5-coder:7b (digest dae161e2…), use_code on, proposals off:

| message | mode | tokens in/out | server latency |
|---|---|---|---|
| hi bro | smalltalk | 0/0 | 18.6 ms |
| How does Flask dispatch a request to a view function? | question | 3,505/58 | 28.4 s |
| continue | followup (of the Flask question) | 3,613/51 | 22.3 s |
| thanks | smalltalk | 0/0 | 438.9 ms |

Stored order after reload: user, assistant ×4, each answer with `reply_to`. Observed: the "continue" answer
mostly restated the first answer instead of continuing it (model output quality; not tuned). After that run
"thanks" was changed to reply "You're welcome!" instead of "Hi!".

**Next**: restart the API (the running one is old code and its 6-value INSERT fails once the new column exists);
check the chat in the browser; Avaneesh reviews the PR.

---

## 2026-12-04 — C57: R6 corrected proposals queued (`r6-fixes-01`) · branch `review/r6-fix-proposals`

**The corrected proposals were drafted by an AI coding agent, Claude Opus 5.5 (`claude-opus-5-5`), from the
human reviewers' own R5 and audit-fix notes and failed checks only. Only people approve or reject them.**
No system was run, no result was read, no existing decision or note was changed, and no test-split task was
opened. The M1 key, the M1 rating files and the uncommitted navigation labels were not touched (label task
ids were counted with the tool, to check that none of the 6 applied tasks had a label: none did).

**Done**
- The 20 R5 dev/val tasks are the 20 audit-fix tasks, so "44 R5 + 14 held" = 44 tasks (20 dev/val, 24 test).
- `benchmark/data/review/proposals/r6-corrections-2026-12-04.json`: 19 corrections (v1.3), each starting from
  the task's v1.2 proposal, bound to its content hash, and changing only what a note flagged. 16 are corrected;
  3 are re-reviews with no text change (dev-028, req-002, test-038: the applied v1.2 already does what the R5
  notes asked). Every evidence span was re-read from the pinned checkout.
- Queued `r6-fixes-01` with the new `review.py queue-corrections`: 19 items (13 dev, 6 val), blind,
  `reviews_required: 2`, Sanvi Bhardwaj and Aayan Mehrotra, 19 items each, own seeded order (seed 42),
  priority 13. Avaneesh is the requester and is refused (his decision, 2026-12-04).
- Tool: `ReviewBatch.order_seed` (per-reviewer order); `audit-apply` writes the fix's version (1.3).
  Checked on a copy of the real queue: 2 approvals → `audit-apply` → version 1.3, hold released.
- Docs: WORK_PLAN C57, PROJECT_REPORT §12 (R6 disclosure), REVIEW_GUIDE_BENCHMARK (R6 section),
  AUDIT_R5_GUIDE (version note).
- Tests: 6 new (2 in `test_review.py`, 4 in `test_nav_labels.py`); full suite **692 passed, 1 failed, 1 skipped** (26 min 24 s). The failure, `test_trace_v1.py::test_retrieval_systems_trace_live_retrieval[E]`, was a Neo4j authentication error: this worktree (`eih-master`) has no `.env`. With the main checkout's `.env` loaded, `tests/test_api/test_trace_v1.py` gives **7 passed**.

**Measured**: nothing (no run).

**Next**: Sanvi and Aayan decide `r6-fixes-01` (blind); then `audit-apply` for each approved fix.

**Blocked (Avaneesh to decide)**: `ops-054` (the notes ask for the Pydantic requirement before 0.100.0; the
pinned corpus does not have it: narrow the question or drop the task); the 24 test tasks (a person drafts
the corrections from the notes; who drafts, and fix or drop for the 8 with a reject). While R6 is open, 20
dev/val tasks are held from navigation labelling (the 14, plus the 6 applied in C56, now under review again).

---

## 2026-12-04 — C56: R5 decisions merged, 6 audit fixes applied · branch `review/r5-merge-audit-apply`

**Done**
- Validated `sanvi_bhardwaj.jsonl` (64 decisions) and `aayan_mehrotra.jsonl` (45) from `C:\EIH_share\incoming\`
  (JSONL, reviewer = file, item_sha = current item, no duplicates): no problems. Copied byte-identical
  (sha256 checked) next to `avaneesh_kumar_verma.jsonl` (44). No decision was edited.
- Every blind item has 3 reviews: calibration-01 10/10, r5-independent-01 10/10, test-correctness-01..04 6/6 each.
- `audit-apply` for the 6 approved fixes (dev-023, dev-026, dev-028, req-002, req-010, test-038; approved by
  Sanvi). Only those 6 tasks changed in `meib_phase1_tasks.json`; no test-split task touched. nav-report:
  22 labellable, 14 held (their fixes got `fix`: need v1.3 proposals).
- PROJECT_REPORT §12 disclosure and WORK_PLAN C56.

**Measured (DERIVED from the decision files)**
- R5 Fleiss' kappa: dev/val −0.044 (20 tasks), test −0.125 (24). Unanimous 13/20 and 16/24. No task approved by all three.

**Next**: corrected v1.3 proposals for the 14 `fix` audit items; fix or replace the 44 pilot tasks (none passed R5).

**Blocked**: nothing.

---

## 2026-12-02 — C55: M1 raters (ASK_ME K3 = b) · branch `fix/m1-raters-k3`

**Done**
- Checked first: 0 ratings in git (no `benchmark/data/review/ratings/` on any branch or in history).
- New `RatingStore.reassign_rater` + `review.py reassign-rater` (refused once the old rater has a rating,
  or if the new rater already shares a unit; dry run; history in the batch's `rater_history`).
- Ran it on `m1-rating-01`: Aryan Gupta's 28 slots -> Aayan Mehrotra. Verified: only the 56 name strings
  changed plus `rater_history`; answers, blind ids, `key_sha256` and `key_verified_at` unchanged.
  Raters now Avaneesh 27, Sanvi 25, Aayan 28; pairs Aayan+Avaneesh 15, Aayan+Sanvi 13, Avaneesh+Sanvi 12.
- `PAIRS` and `raters` (reviewers.yaml) updated; rating files named by id when a person has one
  (`mehrotra.jsonl`, never `aayan.jsonl`).
- Docs: ASK_ME K3 -> Decided, WORK_PLAN C55, M1_PROTOCOL, REVIEW_GUIDE_BENCHMARK, PROJECT_REPORT §12,
  EXPERIMENT_PLAN threat 5, SCHEDULE.
- Tests: 4 new in `test_rating.py`; full suite **684 passed, 0 failed** (21 min 50 s).

**Next**: raters start `rate-next` (Aayan as `mehrotra`); reviewers do R5 dev/val first.

---

## 2026-12-02 (after midnight) — C54: audit-hold gaps closed, reviewer team changed · branch `fix/audit-hold-gaps`

From master `75f42a7` (PR #33 merged). No review decision, label, rating or task changed. Avaneesh's untracked
navigation-label file in this checkout was not opened, changed or committed.

**Checked first:** 0 review decisions in git, on any branch or in history (no `decisions/` folder), so none for R5;
0 M1 ratings.

**A. Tool gaps**
- **Evidence hash:** every queued navigation task stores `evidence_sha256`.
  - `nav-refresh` now also updates citations, but only while the task is unlabelled.
  - A task whose question, answer or citations differ from the task file is held, so `nav-next` never serves it.
  - Run on the real queue: refreshed 0 tasks and stored 36 evidence hashes. Nothing else in `queue.json` changed.
    Before and after: 20 held, 16 open, same per-reviewer counts, same bundle hash.
- **`review.py audit-apply <task> --applied-by <name> [--dry-run]`** (new `benchmark/audit_fixes.py`):
  - writes the approved fix into `meib_phase1_tasks.json` exactly as approved, in the file's own byte format;
  - records `audit_fix_history`: approvers, approval time, applied by/at, superseded proposals, previous values;
  - then refreshes the queue for that task;
  - refuses an unapproved fix, a test-split task, an already applied fix, or a labelled task;
  - leaves `human_approved_by` for R5;
  - an approved evidence-only fix now stays held until applied.
- **Supersede:** the highest fix version governs a task's hold, so an approved `-fix-v1.3` releases a hold left by a
  `fix` decision on v1.2. History is kept.

**B. Team** (team decision)
- `reviewers.yaml`:
  - reviewers: Avaneesh, Sanvi, Aayan Mehrotra (id `mehrotra`; his first name is not accepted);
  - `former_reviewers`: Aryan Gupta;
  - separate M1 `raters`: unchanged.
- New `review.py reassign-batch`: refused once a blind batch has a decision; history goes to `assignment_history`.
  All 12 batch files have byte-identical items.
- Assignments:
  - R5 (6 batches): Avaneesh, Sanvi, Aayan;
  - `audit-fixes-01`: Sanvi, Aayan;
  - drafts: r1-01 Sanvi/Aayan, r1-02 Avaneesh/Aayan, r1-03 all three (Aayan requested it, so he is barred from it);
  - `labels-L1` and navigation labels: unchanged.
- ASK_ME: 2026-12-02 decision recorded; new open **K3**. Aryan rates 28 of 40 M1 answers; options (a) keep him,
  (b) Aayan takes his slots (recommended), (c) Avaneesh + Sanvi take them.
- Docs: WORK_PLAN C54 (+ row 10b), PROJECT_REPORT §12, EXPERIMENT_PLAN threat 5, AUDIT_R5_GUIDE (rewritten for the
  new team and `audit-apply`), AUDIT_FIXES_01_CHANGES, REVIEW_GUIDE, REVIEW_GUIDE_BENCHMARK, M1_PROTOCOL, SCHEDULE.

**Tests**: `python -m pytest` **680 passed, 0 failed** (1 warning: the existing statsmodels ConvergenceWarning;
21 min 0 s; `.env` exported, Docker and Ollama up). There are 11 new tests:
- 6 in `test_nav_labels.py`: evidence-only fix, stale citations, backfill, audit-apply refusals, labelled refusal,
  supersede;
- 5 in `test_review.py`: ids/former/raters, history kept, reassign-batch blind/non-blind, requester and
  second-approver rules.

Two existing tests were updated for the new rules. One run was blocked once by Windows Application Control on torch's
`shm.dll` (transient; it passed on rerun).

**Next**:
- Avaneesh decides K3 (done 2026-12-02: b, C55);
- reviewers do R5 dev/val first, then Sanvi/Aayan decide `audit-fixes-01`;
- Avaneesh runs `audit-apply` per approved fix.

**Blocked**: the 20 held tasks wait for the fix decisions; M1 rating assignment waits for K3.

---

## 2026-12-02 (late night) — audit fixes + R5: reviewer guide, nothing decided · branch `docs/audit-r5-guide`

From master `e1d9bc2` (PR #32 merged). Docs only: no task, decision, label or queue changed. The commands were
checked on a scratch copy of `benchmark/data/review` (`--root`), which was then deleted. Avaneesh's untracked
navigation-label file in this checkout was not opened or touched.

**Done**
- `docs/AUDIT_R5_GUIDE.md`: Windows cmd steps for the R5 batches and `audit-fixes-01`, the effect of each decision
  on the navigation-label hold, sending decisions back, lead steps, and the 70 drafts (ids and labels only).
- `docs/AUDIT_FIXES_01_CHANGES.md`: old vs new for all 20 fixes, generated from the queue and the task file (dev/val
  only). Reviewers are told to open it only after their R5 decisions on the same tasks.

**Found (real counts)**
- Decisions in git: 0 on every batch (`report`: 44 in_blind_review, 126 pending).
- `audit-fixes-01`: 20 dev/val fixes, one decision each by Sanvi or Aryan. Avaneesh is refused because he requested
  them. 9 change the question or answer (open only after the fix is applied to the task file and `nav-refresh`); 11
  change only the evidence (open on approval). A reject opens the task with the original text; a fix decision keeps
  it held.
- R5: 44 tasks × 3 blind decisions = 132 (44 each). The 20 R5 dev/val tasks are exactly the 20 held tasks. R5 does
  not affect the holds.
- Drafts: 70, 0 decisions. Up to 98 decisions if all are approved (28 would land in test and need a second
  approval; DERIVED, C52).
- **Two tool gaps, open for Avaneesh:**
  - after an evidence-only approval, `nav-next` still shows the old citations, and `nav-refresh` does not update
    them (the task hash covers only the question and answer);
  - a `fix` decision on an audit fix keeps the task held even after a later corrected fix is approved.

**Tests**: not run (docs only).

**Next**:
- reviewers do R5 `calibration-01` / `r5-independent-01` first, then Sanvi/Aryan decide `audit-fixes-01`;
- decide the two gaps before the 11 evidence-only tasks are labelled.

**Blocked**: the 20 held navigation-label tasks wait for the 20 fix decisions (Sanvi/Aryan).

---

## 2026-12-02 (night) — C53a: navigation labels by Sanvi and Avaneesh on every task; plain Windows guide · branch `chore/nav-labels-two-reviewers`

From up-to-date master `c987c3e` (PR #31 merged). No enrichment or experiment run, no label recorded.

**Done**
- **Checked first:** 0 of 72 labels recorded (`nav-report`), no `nav_labels/labels/` folder, no timers.
- **Reassigned** with the new `review.py nav-reassign --reviewers Sanvi,Avaneesh` (refused once any label exists
  or the bundle hash changed):
  - all 36 tasks are labelled by Sanvi Bhardwaj and Avaneesh Kumar Verma (36 each, 72 in total);
  - Aryan Gupta does not label (he has been informed);
  - the queue records `agreement_statistic: cohen_kappa` and keeps the previous seed-42 assignment of every task in
    `reassignments`.
- **Agreement:** `nav-kappa` now leads with Cohen's kappa over all tasks; Fleiss' kappa and Jaccard are printed alongside.
- **Unchanged (compared before/after):** queue id and build time; bundle sha256:3e63221f… / 542 concepts; task text,
  candidates and task hashes; holds (the same 20 ids); labellable now (the same 16 ids, 16 for each labeller).
- **Recorded** as a clarification of Q3 in ASK_ME and WORK_PLAN C53a (+ §3 row 10b).
- **Paper disclosure** (`PROJECT_REPORT.md` §12, `EXPERIMENT_PLAN.md` threat 5): one labeller is the system's developer
  and labels blind to system output.
- **New `review.py nav-progress --reviewer <name>`:** shows your own counts only, and checks the bundle hash.
- **`docs/REVIEW_GUIDE.md` rewritten** as a step-by-step for Windows cmd for non-developers:
  - setup, nav-next / nav-label with an example, progress, backup, hand-back (git branch or file), blindness rules,
    troubleshooting;
  - the old benchmark-checking and M1-rating guide was moved unchanged to `docs/REVIEW_GUIDE_BENCHMARK.md`
    (references updated).
- **New `requirements-review.txt`** (pydantic, pydantic-settings, pyyaml, python-dotenv, loguru, psutil). A fresh
  venv first failed on `loguru`, then `psutil`, so both were added.
- **Bundle hand-over copy:** `C:\EIH_share\eih_research_3e63221f.zip` (561,326 bytes, file sha256 33cfb4da…). The
  bundle is gitignored and had no other copy.
- **Guide checked end to end in `cmd.exe`** on a throwaway fresh clone (Python 3.11.9, new `.venv`,
  `requirements-review.txt`, `tar -xf` of the zip):
  - `nav-progress` gave "Bundle OK", 0 of 36, open 16, on hold 20; `nav-next` showed eih-phase1-code-011;
  - `nav-label` recorded, after which progress showed 1 of 36 and open 15;
  - a held task was refused; Aryan got "No navigation labels left";
  - the label file is not gitignored;
  - the clone was then deleted (its throwaway label with it).

**Tests**: `python -m pytest` **669 passed, 0 failed** (1 warning: the existing statsmodels ConvergenceWarning; 22 min
22 s; main checkout's `.env` exported, Docker Qdrant/Neo4j and Ollama 0.35.1 up). 3 new tests in `test_nav_labels.py`:
- reassignment keeps everything but the reviewers (holds included);
- reassignment is refused after a label or with a wrong roster;
- Cohen headline over all tasks.

After the suite the queue was unchanged: 0/36, 16 open, 20 held.

**Next**:
- merge this PR;
- give Sanvi GitHub access and the zip;
- both label the 16 open tasks (`docs/REVIEW_GUIDE.md`);
- audit fixes for the 20 held tasks reviewed → applied → `nav-refresh`;
- labels handed over only when both have finished all 36.

**Blocked**:
- the 20 held tasks wait for `audit-fixes-01`;
- until this PR is merged, master still has the old three-reviewer queue, so labelling starts after the merge;
- still open: the stale uncommitted `reviewers.yaml` in the main checkout.

---

## 2026-12-02 (late) — C53: research bundle frozen, navigation-label queue built · branch `chore/freeze-research-bundle`

PR 4 (C52) was merged as #30; this branch starts from master `3442d75`. No enrichment or experiment run, no label
recorded, nothing synced.

**Done**
- **Bundle frozen:** `python -m scripts.okf_produce snapshot --bundle eih_research` →
  `experiments/results/okf/2026-12-02/bundle_snapshot_eih_research.json` (the tool's name for non-app bundles).
  - content hash **sha256:3e63221fe58119c9dd6c298f3ebfcbf3fa8cc18b6b869b1a3a93811139a02bcc**, **542 concepts**
    (536 Python Module, 6 Repository), all `eih_okf_producer`, all unverified;
  - machine laptop-a, EIH commit 3442d75;
  - this **equals the expected hash and count**, so there was nothing to stop for. The producer-only check passed.
- **Queue built** with `review.py nav-build` → `benchmark/data/review/nav_labels/queue.json`,
  against that bundle hash:
  - 36 tasks (24 dev, 12 val; 18 Flask, 18 FastAPI), 72 labels;
  - 24 per reviewer (Sanvi Bhardwaj, Aryan Gupta, Avaneesh Kumar Verma);
  - 12 tasks per pair: Aryan + Sanvi 12, Avaneesh + Sanvi 12, Aryan + Avaneesh 12;
  - `nav-report` coverage complete: 0 dev/val tasks missing, 0 changed.
- **Hold for open audit fixes** (Avaneesh's rule, enforced in the tool):
  - `NavLabelStore.holds()`: a task with an audit fix (`<task_id>-fix-*`) is held while the fix is pending, and
    after approval until the queue has the fixed text;
  - `nav-next` skips held tasks, `nav-label` refuses them, `nav-report` shows `held` and `labellable_now`;
  - `review.py nav-refresh` takes an applied fix into the queue, only while the task has no label; a rejected fix
    releases the hold.
- **Held: 20 tasks.** All 20 fixes in `audit-fixes-01` are pending, and the same 20 are the lead_researcher tasks in
  the pending R5 re-review: eih-phase1-code-015, code-016, code-017, dev-021, dev-023, dev-026, dev-028, dev-030,
  ops-054, ops-058, ops-059, req-002, req-005, req-008, req-010, rev-043, rev-046, rev-047, test-034, test-038.
- **Labellable now: 16 tasks** (32 labels: Sanvi 13, Avaneesh 10, Aryan 9): eih-phase1-code-011, code-014, code-018,
  dev-025, ops-051, ops-052, ops-053, req-003, req-009, rev-044, rev-045, rev-048, test-032, test-033, test-035,
  test-037.
- One-page reviewer guide in `docs/REVIEW_GUIDE.md`: commands, what a needed concept is, blindness rules. It replaces
  the longer C52 section.
- WORK_PLAN C53 and §3 row 10b updated.
- Tests: 2 new in `test_nav_labels.py` (pending fix held → approved fix held until refresh → refresh → labellable;
  rejected fix releases the hold; a labelled task is never refreshed).

**Tests**: `python -m pytest` **666 passed, 0 skipped, 0 failed** (1 warning: the existing statsmodels
ConvergenceWarning; 20 min 32 s; main checkout's `.env` exported, Docker and Ollama 0.35.1 up). Research data before and
after: `eih_knowledge_v2` 53,905, `:Entity` 37,066 / 58,982, `eih_okf` 2,807, `eih_research` sha256:3e63221f… / 542
(unchanged). The queue file is byte-identical before and after the suite. No web change, so `npm test` was not rerun.

**Next**: reviewers label the 16 open tasks (`nav-next`). The audit fixes for the 20 held tasks are reviewed; approved
fixes are applied to `meib_phase1_tasks.json`, then `nav-refresh`, then labelled. No E+OKF run before all labels are in.

**Blocked**: the 20 held tasks wait for `audit-fixes-01`. Still open for Avaneesh: the stale uncommitted `reviewers.yaml`
in the main checkout.

---

## 2026-12-02 (review follow-up) — C52: why 36 tasks, extendable queue, N1 decided · branch `feat/okf-nav-labels`

Avaneesh asked before merging PR 4 why the queue has only 36 tasks (Flask/FastAPI only). No experiment or
enrichment run, no queue built, no label recorded.

**Inventory of every dev/val candidate (real counts from the repository files):**

| Group | Repos | Count | Status | In the queue? Filter that applies |
|---|---|---|---|---|
| Pilot dev/val (`splits_v1.0.json`) | Flask 18, FastAPI 18 | 36 (24 dev, 12 val) | all carry `human_approved_by` (16 Avaneesh, 20 lead_researcher); the 20 are in the pending R5 re-review; 20 audit fixes pending | **yes, all 36** |
| Pilot test | Flask 12, FastAPI 12 | 24 | held out | no: split (test is never labelled) |
| New drafted tasks (`draft-r1-01..03`) | Flask 12, FastAPI 11, Requests 12, pytest 11, Sphinx 12, Pylint 12 | 70 | **all pending**: 0 reviewer decisions, no `split_assignments.json` | no: **not approved yet**, so no split yet (assigned at first approval, C30) |
| Skipped at drafting (`skipped-r1.json`) | FastAPI 1, pytest 1 | 2 | never became tasks | no: not tasks |

There is **no repository filter**: the bundle covers all six repositories, and the only filter is the split. Every
run, E+OKF included, takes dev/val from `splits_v1.0.json`, which holds only the Flask/FastAPI pilot. So there are no
approved dev/val tasks from pytest, Pylint, etc., and nothing was missing from the queue. If all 70 drafts were approved,
exactly 42 would land in dev/val (31 dev, 11 val; per repo: Flask 8, FastAPI 6, Requests 7, pytest 8, Sphinx 8,
Pylint 5) and 28 in test. These counts are DERIVED from the seeded slot order; rejections lower them.

**Done**
- Extendable queue: `load_dev_val(..., review_store=)` = pilot dev/val + every new task approved into dev/val
  (`benchmark.drafting.approved_tasks`). `review.py nav-extend [--dry-run]` adds dev/val tasks not yet queued:
  - same bundle hash required (refused if the bundle changed);
  - pairs keep reviewer and pair loads balanced (seed `42:<round>`);
  - queued tasks, their reviewers and earlier labels are never changed (`save_extension` refuses that).
- Each queued task records `source` (v1.0 / eih-swe-v2), `task_sha256` (repository, question, answer) and `added_in`.
- `nav-report` adds coverage: dev/val tasks not yet queued, queued tasks no longer dev/val, and queued tasks whose
  question or answer changed since queueing (e.g. an approved audit fix).
- **N1 decided (Avaneesh):** union of the two labels = primary reference, intersection = sensitivity analysis, both
  reported (`reference_sets`, `precision_recall`, `review.py nav-reference`). ASK_ME Decided also records the Q3
  scope: all dev/val tasks E+OKF runs on, including tasks approved later.
- Docs: WORK_PLAN C52 (inventory, extension, N1), EXPERIMENT_PLAN, REVIEW_GUIDE (growth to up to 78 tasks / 156
  labels; 16–26 reviewer-hours ESTIMATED if all 42 join), PR template (label count and coverage).
- Tests: 4 new in `test_nav_labels.py` (15 in the file now):
  - approved new dev/val tasks are included; pending drafts and tasks approved into test are not;
  - the extension stays balanced, leaves queued tasks and earlier labels untouched, and refuses changes;
  - the extension is refused after a bundle change, and a changed task is reported;
  - union/intersection reference sets and precision/recall are correct.

**Tests**: `python -m pytest` **664 passed, 0 skipped, 0 failed** (1 warning: the existing statsmodels
ConvergenceWarning; 20 min 26 s; main checkout's `.env` exported into the environment, Docker and Ollama 0.35.1 up).
Research data before and after the suite: `eih_knowledge_v2` 53,905, `:Entity` 37,066 / 58,982, `eih_okf` 2,807,
`eih_research` sha256:3e63221f… / 542 concepts (unchanged). Web (no web change since the last commit): `npm test` 3 of 3
runs passed 15 of 15.

**Next**: after the merge: freeze the producer-only bundle, `nav-build` (36 tasks today), label. Whenever new tasks are
approved into dev/val: `nav-extend` and label them, all before any E+OKF run.

**Blocked**: nothing. Still open for Avaneesh: the stale uncommitted `reviewers.yaml` in the main checkout.

---

## 2026-12-02 — C52: navigation-label queue, approve/reject-only research review · branch `feat/okf-nav-labels`

PR 4 of 4 (RQ9). PR 3 (C51) was merged as #29; this branch starts from that master (`a4b06aa`). Systems A–E and
`system_e_routed` untouched. No experiment run, no enrichment run, no label recorded, no queue built, nothing synced.

**Reviewer names (task A of 2026-12-02): nothing committed.** The main checkout had an uncommitted
`benchmark/data/review/reviewers.yaml` (on `feat/tree-sitter-chunking`) with Avaneesh Kumar Verma, *Sanvi Bharadwaj*,
*Aayan Mehrotra*, *Radhesh Anand Tiwari*. This does not match ASK_ME R3 (Sanvi Bhardwaj, Aryan Gupta, Avaneesh Kumar
Verma), and master has had exactly the R3 names since `b302aaf` (2026-11-25). So no `chore/reviewer-full-names` PR was
made. The uncommitted change was left in place, untouched (a patch copy is kept outside the repository). Avaneesh decides
whether to discard it.

**Done**
- `benchmark/nav_labels.py` + `review.py nav-build | nav-next | nav-label | nav-report | nav-kappa`: queue of **all**
  dev/val tasks, two independent labels per task from two of the three reviewers (seed 42, round-robin over the three
  reviewer pairs). Labels are tied to the producer-only `eih_research` bundle hash. A label made against another hash is
  refused, and so is any label while the bundle on disk differs from the queue's hash. The queue build refuses a bundle
  that is not code-only or not producer-only. One label per reviewer per task. `nav-kappa` refuses until all tasks have
  both labels, then reports over all tasks: Fleiss' kappa over (task, concept) units, Cohen's kappa per pair, mean Jaccard.
  Reviewers see the task (question, reference answer, cited files) and the repository's concepts, never navigation output.
- ASK_ME Q3 **clarification (not a new decision)**, also in WORK_PLAN C52: "two reviewers per task, all tasks", so the
  agreement set is all tasks, with no separate subset. EXPERIMENT_PLAN updated to match.
- New open item ASK_ME **N1**: how the two labels form the reference set for precision/recall (recommended: union, with
  the intersection as a sensitivity analysis). Needed before the analysis, not before labelling.
- Research enrichment review is **approve/reject only**: `KnowledgeWorkspace.approve_reject_only` (on for `eih_research`
  and `eih_research_*`) refuses approve-with-edits (frontmatter, body or both), direct human edits and direct creation.
  The API returns 400 and each refusal is audited as `edit_refused`. Plain approve, batch approve and reject still work,
  and the app bundle `eih` keeps editing. The web UI hides "Edit before approving", "Edit" and "New concept" for these
  bundles (`approve_reject_only` in `/okf/bundles`).
- Docs: `docs/REVIEW_GUIDE.md` (navigation labels, enrichment approve/reject only), `docs/okf.md`, WORK_PLAN C52 and
  §3 row 10b, PR template (bundle hash, approve/reject-only test, label count).
- Tests: `tests/test_benchmark/test_nav_labels.py` (11) and `tests/test_knowledge/test_okf_research_review.py` (14,
  covering every edit path in the library and the API); 2 web tests (research bundle: no edit button; app bundle: edit
  button kept).

**Counted (real, from the files; nothing run):** dev/val = **36 tasks** (24 dev, 12 val; 18 `pallets/flask`, 18
`fastapi/fastapi`) in `splits_v1.0.json`. `nav-build --dry-run`: 72 labels, **24 per reviewer**, **12 tasks per pair**,
bundle `eih_research` sha256:3e63221fe58119c9dd6c298f3ebfcbf3fa8cc18b6b869b1a3a93811139a02bcc, 542 concepts; 25 candidate
concepts per Flask task and 47 per FastAPI task. **Labelling time ESTIMATED** (not measured): 6–10 min per label, so
2.4–4 h per reviewer and 7–12 reviewer-hours in total. To be reset from `nav-report` minutes after the first day.

**Tests**: `python -m pytest` **660 passed, 0 skipped, 0 failed** (exit 0). Warnings: the existing statsmodels
ConvergenceWarning in `test_stats.py`, plus 2 PytestConfigWarnings caused by passing `-p no:logging` this time. The main
checkout's `.env` was exported into the environment (not copied); Docker and Ollama 0.35.1 were up.
Research data before and after the suite: `eih_knowledge_v2` 53,905 points, `:Entity` 37,066 nodes / 58,982 edges,
`eih_okf` 2,807, `eih_research` sha256:3e63221f… / 542 concepts (all unchanged).
Web (Node 26.13.1, vitest 5.1.1), `npm test`:
- 3 rounds alternating master and branch: branch 6 of 6 runs passed 15 of 15; master 6 of 6 passed 13 of 13.
- Earlier back-to-back runs in the `web/` folder: 1 of 10 passed 15 of 15. The other 9 collected no tests ("failed to
  find the current suite" at line 22, before any test code: the known collection problem).
- `npx vitest run --pool=vmThreads`: 14 passed, 1 failed (the existing SSE test).
- `tsc -b` clean.

**Next**: Avaneesh reviews and merges PR 4 (C52). Then: freeze the producer-only research bundle, run `review.py
nav-build` once against it, and label all 36 tasks before any E+OKF run. Answer ASK_ME N1 before precision/recall.

**Blocked**: nothing. Open for Avaneesh: N1; what to do with the stale uncommitted `reviewers.yaml` in the main checkout.

---

## 2026-12-01 (review follow-up) — C51: control on both arms, matched k, whole-block flag · branch `feat/okf-ablation-harness`

Avaneesh's changes before merging PR 3, on the same branch. Systems A–E and `system_e_routed` untouched (prompt
fixture test unchanged). No experiment run, no enrichment run, no bundle frozen, nothing synced.

**Done**
- **Control on both arms**: producer-only and enriched each get a navigation-off control over their own bundle;
  tested for both (`test_control_runs_on_both_arms_with_the_navigated_k_per_task_and_trial[producer_only|enriched]`).
- **Matched k**: for each task and trial the control takes the top *k* of the same lexical search, *k* = the concept
  count of the navigated run of the same arm for that task and trial. Read at freeze time
  (`okf_manifest freeze --navigation off --navigated-run <run dir>`) from the navigated job-queue run's `run.json`,
  `plan.jsonl` and `results.jsonl`: same arm, bundle hash, concept count, navigator and budget required, every
  `system_e_okf` unit finished with a k. Stored in the manifest (`okf.matched_k`, `okf.matched_k_source` with the
  sha256 of `results.jsonl`). Refusals: freezing without a navigated run, from the other arm, from a navigation-off
  run, or from an unfinished run; preflight when matched k is missing or the records changed or are gone;
  `job_queue run` before the first unit if a planned unit has no k; a single trial before its measurement window.
  So navigated runs come first. The top-8 `max_concepts` mode is kept only as a documented fallback outside RQ9.
- **k in every E+OKF trial**: `okf_k`, `okf_k_mode` (`navigated` / `matched` / `max_concepts`), `okf_k_target`.
  Tested: control k equals navigated k for each trial (the two trials have different k, 2 units per arm).
- **Whole-block flag**: every enrichment citation tag record has `whole_block` (the range is exactly one block or
  excerpt as shown) and `sentence_kept`; the run report has `citation_widths` (`citation_width_metrics`: accepted
  count, min/q1/median/q3/max, counts per width, whole-block count and share). Unit = distinct accepted citations per
  concept. Checked against the existing 2026-12-01 dry-run reports (pre-C51, recomputed from `spans_shown`): it gives
  `blocks_20` 71 accepted / 38 whole-block / median 7, `blocks_5` 33 / 15, `c50_20` 60 / 30, `after` 20 / 1, the same
  as the dry-run README. (Read from existing files; nothing was run.)
- Fixed: the §2f command block pushed in `0032e2e` had `\r` in place of `\rq9_…` (broken lines); rewritten.
- Docs: `docs/okf.md` §2c, §2f (matched k, both arms, what the control receives); `EXPERIMENT_PLAN.md` (control,
  metrics); WORK_PLAN C51. Tests: harness file now 27 tests (navigated runs go through the real `JobQueue`);
  3 new enrichment tests; the existing `width_rejections` test now expects the two new tag fields.

**Measured**: nothing (code and tests only).

**Tests**: `python -m pytest` **635 passed, 0 skipped, 0 failed** (1 warning: the existing statsmodels ConvergenceWarning in `test_stats.py`; 20 min 42 s; main checkout's `.env` loaded, Docker and Ollama 0.35.1 up).
Research data before and after the suite: `eih_knowledge_v2` 53,905 points, `:Entity` 37,066 nodes / 58,982 edges, `eih_okf` 2,807 (unchanged). Web (no web change, Node 26.13.1, vitest 5.1.1): `npm test`
4 runs, 4 of 4 passed 13 of 13; `npx vitest run --pool=vmThreads` 12 passed, 1 failed (the existing SSE test).

**Next**: Avaneesh reviews and merges PR 3 (C51). PR 4 (C52) only when he says so.

**Blocked**: nothing. The open points of the entry below are settled: the control runs on both arms; k is matched;
the whole-block share is computed automatically.

---

## 2026-12-01 (late night) — RQ9 ablation harness and navigation-off control (C51) · branch `feat/okf-ablation-harness`

PR 3 of 4 (ASK_ME Q2 = (a)). C50a was merged as PR #28. Systems A–E and `system_e_routed` are untouched (the
pre-C45 prompt fixture test still passes unchanged). No experiment run, no enrichment run, no bundle frozen, nothing synced.

**Done**
- C50a follow-up (Avaneesh, 2026-12-01): the citation cap **stays at 40 lines**. Recorded in WORK_PLAN C50a and
  `docs/okf.md` §2c as a known limitation: "a citation often means somewhere in this ≤40-line block (38 of 71 in
  the 20-concept dry run); human approve/reject is the check that the block supports the sentence". For RQ9 the
  distribution of cited-range widths and the share of whole-block citations are now metrics (`EXPERIMENT_PLAN.md`).
  Also written down: the temperature pause runs only between model calls, never during one.
- `ExperimentManifest.create_okf_research(arm, bundle, navigation=…)` + `python -m scripts.okf_manifest freeze`:
  one manifest per configuration, all `system_e_okf` (no new id): **producer-only** (`eih_research`), **enriched**
  (own directory, e.g. `eih_research_enriched`), **navigation off** (`okf.navigation: false`, either arm). Each stores
  its own `okf.bundle_sha256`; the existing preflight refuses a changed bundle. Freezing refuses a bundle that is not
  code-only, and an enriched bundle unless it is the producer-only bundle plus approved, unedited enrichment only
  (records the producer hash and the enriched-concept count). Never overwrites a frozen file.
- Navigation-off control: `OKFNavigator.search_only` — top `max_concepts` (8) hits of the same lexical search that
  seeds navigation, same `brief()` renderer, same per-concept limit, same block and place in the prompt; no
  `index.md`, no model call, no links. What it receives and what still differs: `docs/okf.md` §2f.
- Trial records of E+OKF now carry `okf_brief_chars` / `okf_brief_sha256` (left out of other systems' records), so
  the brief-size difference between navigated and control is measured.
- `job_queue run`: a real `system_e_okf` run now needs `--manifest` with an RQ9 manifest (never frozen on the fly).
- New `OKFIdentity` fields are left out of the manifest hash while unset: earlier manifests keep their hash (tested).
- Tests: `tests/test_experiments/test_okf_ablation_harness.py` (20): the three configurations (manifests, wiring,
  prompts), refusal on a changed bundle for each of the three (preflight and `run_split`), freeze refusals (not
  code-only; enriched with a reviewer edit, without approval, by another actor, extra/missing concept, nothing
  enriched), job-queue refusal, CLI, hash compatibility.
- Docs: `docs/okf.md` §2b, §2c, §2f, §3; `EXPERIMENT_PLAN.md` (harness, control, metrics); WORK_PLAN C50a, C51, §3
  row 10b; PR template (web tests, research-data check, A–E / RQ9 checklist).

**Measured**: nothing (code and tests only).

**Tests**: `python -m pytest` **625 passed, 0 skipped, 0 failed** (1 warning: the existing statsmodels ConvergenceWarning in `test_stats.py`; 21 min 40 s; main checkout's `.env` loaded, Docker and Ollama 0.35.1 up).
Research data before and after the suite: `eih_knowledge_v2` 53,905 points, `:Entity` 37,066 nodes / 58,982 edges, `eih_okf` 2,807 (unchanged). Web (no web change, Node 26.13.1, vitest 5.1.1): `npm test` 6 runs,
the first 2 collected no tests (the known problem), the next 4 passed 13 of 13; `npx vitest run --pool=vmThreads`
12 passed, 1 failed (the existing SSE test).

**Next**: Avaneesh reviews and merges C51. PR 4 (C52: navigation-label queue, approve/reject-only review) only when
he says so.

**Blocked**: nothing. Open for Avaneesh: (1) which bundle the navigation-off control runs with (the flag works on
either arm; the plan says "the same frozen bundle"); (2) the control takes up to 8 concepts while a navigated walk
may stop earlier, so brief size can differ (recorded per trial; matching it per task would make the control depend
on the navigated run); (3) whole-block share is defined as a metric but not yet computed automatically (the enrichment
tag records have no "whole block" flag yet; to add with the enrichment run).

---

## 2026-12-01 (night) — citation pass in 40-line blocks, 20-concept dry run (C50a) · branch `fix/okf-citation-blocks`

Follow-up to C50 (merged as PR #27). App feature; Systems A–E, `system_e_routed`, `system_e_okf` and the harness are untouched.
No real enrichment, no E+OKF run, nothing synced.

**Done**
- `knowledge/okf/enrichment.py`: pass 2 shows the module source (code and docstring excerpts) in blocks of at most 40 lines,
  each with its own `[src:…#La-Lb]` header (`code_blocks()`). Cap unchanged at 40; wider citations still rejected, not split.
  Budget cuts, splits, then counts (headers counted). Citations across two adjacent shown blocks are accepted. An empty
  module is skipped instead of crashing prompt building (found in the run below).
- Tests: block headers correct, last block shorter, none wider than the cap, contiguous cover; cite prompt shows the blocks;
  cross-block citation accepted while the cap still rejects; the token budget holds with the headers (fake counter, and the
  real Qwen tokenizer on `fastapi/applications.py`); empty module skipped without a model call.
- `scripts/okf_dryrun_sample.py` (seeded, stratified sample); the dry-run driver takes `--bundle`/`--concepts-file` and
  records the code commit. The 20-concept list was committed (`7b221ee`) before any run used it.
- Docs: dry-run README (C50a section), `docs/okf.md` §2c, WORK_PLAN C50a.

**Measured (real Ollama output, app not research)**: Docker and Ollama 0.35.1 up; `qwen2.5-coder:7b` digest
`dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364` in every run.
- Sample: 216 eligible thin modules in `eih_research` minus the 5 used before; strata 0–23 / 25–97 / 100–223 / 228–4,432 lines;
  5 each, seed 42 (pylint 11, pytest 4, fastapi 4, flask 1).
- 5 concepts, C50 `after` → C50a `blocks_5`: overflows 0 → 0; widest accepted citation 14 → 40 lines; invalid-citation rate
  0.250 → 0.000 (sentences), 0.442 → 0.000 (tags); kept 36 → 55 of 76; status 3 dry_run + 2 nothing_kept → 5 dry_run.
- 20 concepts, C50 `c50_20` (run at `7b221ee`, before the change) → C50a `blocks_20`: overflows 0 → 0 (1 prompt trimmed in each);
  widest accepted 39 → 40; invalid-citation rate 0.073 → 0.016 (sentences), 0.173 → 0.038 (tags); kept 133 → 147 of 247; status
  17 dry_run + 2 nothing_kept + 1 failed (empty-module crash) → 19 dry_run + 1 skipped.
- Caveat: 38 of 71 accepted citations in `blocks_20` (15 of 33 in `blocks_5`) are a whole copied block, many exactly 40 lines:
  capped, not line-precise. 75 of 247 sentences are still dropped for having no citation.
- GPU: `blocks_5` peak 84.93 °C, no pause. `c50_20` peak **86.82 °C**, 19 samples > 85 °C, **11 pauses**; `blocks_20` peak
  **85.27 °C**, 1 sample > 85 °C, **1 pause**. Each pause followed a concept whose peak was over 85 °C (a pause cannot happen
  inside a model call); by the check the GPU was already at 54.7–60.5 °C, so each lasted 0.2 s. Nothing over 90 °C, no repeat.
  No energy reported (temperature polling ran alongside).

**Tests**: `python -m pytest` 605 passed, 0 skipped, 0 failed (20 min 32 s; real `.env` in the process, Docker and Ollama up).
Research data before and after the suite: `eih_knowledge_v2` 53,905 points, `:Entity` 37,066 nodes / 58,982 edges, `eih_okf`
2,807 (unchanged). Web (unchanged): `npm test` 4 of 4
runs 13 passed (13); `npx vitest run --pool=vmThreads` 12 passed, 1 failed (the existing SSE test).

**Next**: Avaneesh reviews and merges C50a; PR 3 (C51) only when he says so.

**Blocked**: nothing. Open for Avaneesh: citations are often whole 40-line blocks; whether that precision is enough for
"enriched" text in ablation 2, or whether to cap lower, is his call (nothing changed here).

---

## 2026-12-01 (evening) — RQ9 research bundle, enrichment token budget, citation width cap (C50) · branch `feat/okf-research-bundle`

PR 2 of 4 (ASK_ME Q4, Q6). App feature: Systems A–E, `system_e_routed`, `system_e_okf` and the harness are untouched.
No E+OKF run, no real enrichment, nothing synced to Qdrant or Neo4j.

**Done**
- `okf_produce produce --source code-only` (`knowledge/okf/producer.py`): research bundle `okf_bundles/eih_research` from
  wave-1 code only (no EIH docs, no API contract); refuses docs and refuses to mix into another bundle. Built live
  (`--no-sync`): 542 concepts (536 Python Module, 6 Repository), conformant, 0 broken links, 3,435 edges; a grep of
  the tree for EIH text found nothing.
- Enrichment token budget (`knowledge/okf/enrichment.py`): both prompts counted with the real tokenizer, prompt + 2,048
  ≤ 12,288; excerpts cut to fit; citations only inside what was shown; uncountable/unfittable → failed, no call.
- Cited-range width cap (default 40 lines, `EIH_OKF_ENRICHMENT_MAX_CITATION_LINES` / `--max-citation-lines`): wider tags
  rejected (not split), each in the run report `width_rejections`, the audit record and the log.
- Dry-run tooling `scripts/okf_dryrun_thermal.py`, `scripts/okf_dryrun_compare.py`; docs `docs/okf.md` §2c, §2e, §4; WORK_PLAN C50.

**Measured (real Ollama output, app not research)**: `experiments/results/okf/enrichment_dryrun/2026-12-01/README.md`.
Docker and Ollama 0.35.1 up; `qwen2.5-coder:7b` digest `dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364`.
Same 5 concepts as run `54d2c1ab2c4b`, one at a time, GPU temperature logged every 5 s.
- Overflows 1 → 0: `fastapi/applications.py` was refused (11,995 + 2,048 > 12,288); now trimmed 12,024 → 10,230 tokens
  (excerpts cut to 254 lines) and completes. Counted tokens = Ollama `prompt_eval_count` in all 10 prompts.
- Accepted citation widths: max 400 → 14 lines; accepted citations wider than 40 lines: 5 → 0.
- Invalid-citation rate: 0.000 → 0.250 of checked sentences (19 of 76); 0.442 of tags (19 of 43). All 19 are width
  rejections: the model copied the whole code-excerpt header (18 × `#L1-L400`, 1 × `#L1-L69`) although told "at most 40".
  `people/app/main.py` now keeps 0 sentences, `_compat.py` only related-concept items; on the four modules that completed
  before, kept sentences fell 36 → 21.
- Temperatures: `before` peak 83.99 °C, `after` peak 84.70 °C, never above 85 °C, so no pause; software thermal slowdown
  in 5 and 11 samples. **An earlier `before` run had a faulty gate (start-only check): it reached 87.33 °C (14 samples
  > 85 °C) and did not pause.** It is kept as `before_ungated` and the run was repeated with the gate fixed.
- No energy reported (temperature polling ran alongside, so NVML energy would be observer-affected).
- Run-to-run variation, identical code, temp 0 / seed 42: `people/app/main.py` kept 11 vs 7 sentences.

**Tests**: `python -m pytest` 600 passed, 0 skipped, 0 failed (20 min 57 s; real `.env` loaded into the process, Docker and
Ollama up). Research data after the suite: `eih_knowledge_v2` 53,905 points, `:Entity` 37,066 nodes / 58,982 edges, `eih_okf`
2,807 (unchanged). Web (no web change): `npm test` 4 runs, 2 collected no tests and 2 passed 13 of 13 (vitest 5.1.1 / Node
26.13.1, the known problem); `npx vitest run --pool=vmThreads` 12 passed, 1 failed (the existing SSE `ReadableStream` test).

**Next**: decide how to get narrow citations (see Blocked), then PR 3 (C51, `feat/okf-ablation-harness`).

**Blocked / for Avaneesh**: the width cap filters correctly, but the 7B ignores the width instruction, so the cap costs
yield. Option (not built): offer the module source to pass 2 in blocks of at most 40 lines, each with its own header, so a
copied header is already narrow. Needs your OK before any real enrichment run.

---

## 2026-12-01 — RQ9 approved as exploratory, decisions recorded, docs only (C49) · branch `docs/rq9-decisions`

PR 1 of 4 (C49 → C52). **Docs only: nothing was run** (no tests, no producer, no model, no experiment). No new
numbers. `docs/original_plan.md` is not edited.

**Done**
- `ASK_ME.md`: Q1–Q6 moved to "Decided" (2026-12-01), decided by Aryan Gupta (guide) and Avaneesh Kumar Verma.
  Q1 = (a) exploratory, dev/val first, reported apart from A–E, test split once at the end; Q2 = (a) two manifests,
  no new system id, **navigation-off control is run**; Q3 = all dev/val tasks labelled, two of three reviewers per
  task, blind, before any E+OKF run, against the frozen hash, with a double-labelled agreement set; Q4 = (b)
  research bundle from wave-1 code only; Q5 = approve/reject only; Q6 = budget and citation width fixed first.
  The RQ9 section now reads "None open".
- `EXPERIMENT_PLAN.md`: heading is now "RQ9 (approved 2026-12-01, exploratory)"; added the navigation-off control,
  all-dev/val labelling, the code-only research bundle, the two-manifest harness and the Q6 prerequisites.
  **Threats to validity unchanged** (byte-identical; checked by script).
- `docs/WORK_PLAN.md`: C49 in the change register; D18 decided; step 10b updated with the C50–C52 prerequisites.
- Paper docs: `docs/PROJECT_REPORT.md` §3 and `docs/RQ_READINESS.md` say RQ9 was added after the plan was frozen.
  `docs/okf.md` pointer updated.

**Tests**: not run (docs only, no code changed).

**Next**: PR 2 (C50, `feat/okf-research-bundle`): code-only research bundle, citation token budget, cited-range
width cap, then the 5-module dry run with real Ollama output.

**Blocked**: nothing. No E+OKF run until C50–C52 are merged, the bundle is frozen and labelling is done.

---

## 2026-11-29 (late night) — RQ9 research-plan proposal, docs only (C48) · branch `docs/okf-research-plan`

Part 5 of the OKF task. **Docs only: nothing was run** (no tests, no producer, no model, no experiment), as
asked. `docs/original_plan.md` is not edited. No numbers are new: the only figures quoted come from the
2026-11-29 enrichment dry-run already logged below.

**Done**
- `EXPERIMENT_PLAN.md`: new section "PROPOSED, not approved: RQ9". It covers the question, E → E+OKF on dev/val
  first in one manifest frozen with the OKF identity (test split once, at the end, only if accepted),
  producer-only → enriched bundle (harness support not built), primary outcome `grounded_success` plus
  `quality_constrained_success` and CO₂e per successful task, OKF metrics (navigation precision/recall against
  human-marked concepts, invalid-citation rate, prompt tokens, navigation share of energy/latency, fallback
  rate), RQ3 and RQ5 links, statistics, freeze procedure, and threats. The threats include the dry-run
  findings: 3 of 4 modules cited only their own source (`#L1-L400`), `fastapi/applications.py` exceeded
  `num_ctx`, and the GPU reached 85–88 °C with thermal slowdown.
- `ASK_ME.md` Q1–Q6 (RQ9; harness for ablation 2; navigation labels; research bundle without EIH docs;
  approve/reject-only review; fix the context budget and citation width before a real enrichment run).
- `docs/okf_spec_coverage.md`: Avaneesh's decision (2026-11-29). Inline `[src:…]` citations and repo-relative
  `sources` paths stay, recorded as **known deviations** with reasons. They are no longer listed as "not implemented".
- WORK_PLAN: C48, step 10b, open decision D18; C47's open points marked as decided. `docs/okf.md` §2b pointer.
- Read-only check: a text search of the 11 project documents the bundle mirrors found no benchmark task ids or
  split references (one `task_id` field name in `docs/quality_verification.md`).

**Tests**: not run (docs-only change, run nothing as instructed). The last full run was 589 passed, 0 skipped,
0 failed on `feat/okf-spec-coverage` (C47); this branch changes no code.

**Next**: Avaneesh answers ASK_ME Q1, and takes RQ9 to the guide. Nothing about RQ9 runs before both agree.

**Blocked**: RQ9 awaits Avaneesh's and the guide's decision.

---

## 2026-11-29 (night) — OKF spec coverage, indexes, visualizer, snapshot, staleness (C47) · branch `feat/okf-spec-coverage`

Part 4 of the OKF task. App feature only: Systems A–E, `system_e_routed` and their prompts are unchanged. The only
harness change is an extra E+OKF preflight check (below). No experiment, ingestion or research run.

**Enrichment dry-run first (Avaneesh's OK, app output, not research evidence, nothing filed)**:
`python -m scripts.okf_produce enrich --bundle eih --dry-run --limit 5`, run `54d2c1ab2c4b`, `qwen2.5-coder:7b`
digest `dae161e2…`, laptop-a, 3 min 24 s. Checker, kept / dropped sentences per module:
fastapi `.github/actions/comment-docs-preview-in-pr/app/main.py` 9 / 10, `.github/actions/notify-translations/app/main.py`
10 / 6, `.github/actions/people/app/main.py` 11 / 3, `fastapi/_compat.py` 10 / 1; `fastapi/applications.py` **failed**
(cite prompt 12,087 tokens + 2,048 output > num_ctx 12,288, refused before the call, not truncated). Every dropped
sentence was "no citation" (many are bare labels such as `**Inputs:**`). Most kept sentences cite the module's own source
(three of four cite only `#L1-L400`) rather than the repository's docs. GPU reached 85–88 °C with thermal slowdown. Run
report: `okf_bundles/.eih_state/eih/enrichment_runs/2026-11-29_54d2c1ab2c4b.json`. No proposals (`proposal_id` null for all).

**Done**
- `docs/okf_spec_coverage.md`: every OKF v0.2 section / MUST / SHOULD (spec re-read at source, upstream `okf/SPEC.md`
  commit `62432a0`) → file + test, or "not implemented" and why. 48 cited test names, all checked to exist.
- Missing MUST fixed, §10.3: agent proposals cannot create an Attested Computation or change its contract keys
  (`runtime`, `parameters`, `computation`, `executor`, `attester`) or its `# Computation` section (`collaboration.py`).
- Defect fixed: `OKFDocument.parse` used `str.splitlines()`, which rewrote U+2028/U+2029, NEL and form feed inside concept
  text into line breaks; it now splits on `\r\n`/`\r`/`\n` only.
- Progressive disclosure: index lines are the description, else the body's first sentence. The producer's fallback for
  a module without a docstring now names what it defines (`… Defines 2 classes (A, B) and 1 function (f).`), and the
  enrichment selector still treats it as "no description". Directory lines give count, types and a few entries.
  `conformance()` reports `index_gaps`, soft guidance only. Google's samples link directories as `tables/index.md`, and the check accepts that.
- log.md: every producer run is now logged, also a no-op run (`**Check**: … wrote 0 concepts`). Approvals and human
  edits already were. **Enrichment runs do not write log.md** (Avaneesh's decision, 2026-11-29, recorded in the coverage doc), tested.
- `python -m scripts.okf_produce visualize` (one self-contained HTML file, CSP `default-src 'none'`, escaped JSON,
  `textContent` only), `snapshot` (→ `experiments/results/okf/<date>/bundle_snapshot.json`, versioned, never overwrites
  another hash), `stale` (+ `GET /okf/bundles/{bundle}/stale`, Knowledge page overview, `POST …/stale/{id}/refresh` filing
  a proposal as `eih_okf_refresh/0.1`, no model, only for Project Documents copied from one file).
- E+OKF preflight now refuses a run unless a snapshot with the manifest's bundle hash exists, and names that snapshot file.
- Docs: `docs/okf.md` §2d, commands, conformance; WORK_PLAN C47 and step 24a.

**Measured / live checks (app, not research)**: producer re-run on `eih`: 555 concepts (319 written, 236 unchanged, 0
skipped), conformant, 0 index gaps in 90 directories, 7 unresolved links (6 in README's repo-relative links + the
`/tables/orders.md` example in `docs/okf.md`, which is now mirrored), 3,435 edges; `eih_okf` re-synced (2,807 points, 555
`:OKFConcept`). Snapshot committed: `sha256:dc60304189b4fc01acfa22513def2f2734b07254506a697fdf04bfac519108c0`, 555 concepts.
Visualizer on `eih`: 1,538,087 bytes, run in jsdom (search, click, detail) with no script errors and no requests. Stale
report: 0 (just produced). `eih_knowledge_v2` 53,905 points; graph 37,066 nodes / 58,982 edges, before and after (unchanged).

**Tests**: `python -m pytest` **589 passed, 0 skipped, 0 failed** (19 min 47 s; Qdrant, Neo4j, Ollama up; main checkout's
`.env` loaded via python-dotenv). New: 17 in `tests/test_knowledge/test_okf_spec_coverage.py`, 1 enrichment log test, 1 API
stale test; the E+OKF preflight test now also checks the snapshot requirement. Web: `tsc -b` clean;
`npx vitest run --pool=vmThreads` 12 passed, 1 failed (the existing SSE test, `ReadableStream` undefined in the vm pool);
the new stale-panel test passes. `npm test` collects no tests on Node 26.13.1 (unchanged).

**Next**: Avaneesh reviews and opens the PR. Open decisions in `docs/okf_spec_coverage.md` "Not implemented": footnote-style
per-claim attribution (§5.1) and the EIH-root-relative `sources` paths (§6.2). Then Part 5 (docs only, needs Avaneesh's and
the guide's OK). Enrichment's num_ctx overflow on large modules (applications.py) needs a smaller excerpt budget before a real run.

**Blocked**: the vitest runner on Node 26 (unchanged).

---

## 2026-11-29 (evening) — OKF enrichment agent, proposals only (C46) · branch `feat/okf-enrichment-agent`

Part 3 of the OKF task. App feature only: Systems A–E, `system_e_routed`, `system_e_okf` and the experiment harness
are unchanged. **Enrichment was not run on the real `eih` bundle**: no proposals exist and there are no numbers. No
experiment, ingestion or GPU job.

**Done**
- ASK_ME O1–O4 moved to Decided (Avaneesh accepted the recommendations): O1 = (a), E+OKF is not in the dev/val runs
  until RQ9 is accepted; O2 keep the 7B; O3 the brief stays background; O4 lexical seeds. WORK_PLAN step 10a updated.
- `knowledge/okf/enrichment.py` `OKFEnricher` + `python -m scripts.okf_produce enrich --bundle eih [--types "Python Module"]
  [--limit N] [--concept ID] [--batch-size N] [--dry-run]`. It selects thin producer `Python Module` concepts (fallback
  description or body < 300 chars; skips human/approved/verified text and concepts with a pending enrichment proposal).
  Pass 1 drafts from the concept, its AST facts and the numbered source at the pinned SHA (`git show`). Pass 2 cites
  from the repository's own docs, docstrings and changelog at the same SHA (`git grep`). `CitationChecker` drops every
  sentence without a citation, with a file or range that does not exist at the pinned SHA, outside the excerpts shown, or
  with a link that does not resolve in the bundle. `Sources` and `sources:` are built from the surviving citations only.
- Proposals only: `propose()` as `eih_enrichment/<model>`, checker report and sources as evidence; the bundle is not
  written. After approval the concept has `generated.by: eih_enrichment/…` and `verified` by the human.
  `producer_may_rewrite` (producer.py): the producer rewrites only its own text and never a concept with a `verified`
  entry.
- Model and options from `configs/inference.yaml` (fixed 7B). Tokens and latency per concept and pass. NVML energy per
  batch (counter at start and end only; default batch = 1 concept). Run report in
  `okf_bundles/.eih_state/<bundle>/enrichment_runs/` plus an audit record.
- Contamination guard: tests fail if `enrichment.py` imports or names `benchmark/`, if importing it loads a `benchmark`
  module, or if a run opens a path under it. `PinnedSource` refuses that directory.
- Review page: filter by actor and type, select, batch approve or reject (`POST /okf/bundles/{bundle}/proposals/batch`).
  Each proposal is still conflict-checked and audited on its own. `src` evidence is shown as links.
- Docs: `docs/okf.md` §2c and commands; WORK_PLAN C46 and step 24a.

**Tests**: `python -m pytest` **570 passed, 0 skipped, 0 failed** (20 min; Qdrant, Neo4j, Ollama up; main checkout's `.env`
loaded via python-dotenv). New: 9 in `tests/test_knowledge/test_okf_enrichment.py` (scripted fake model, unit tests only)
and 1 API batch test. Web: `tsc -b` clean. `npx vitest run --pool=vmThreads`: 11 passed, 1 failed (the existing SSE test,
`ReadableStream` undefined in the vm pool). The new batch-review test passes. `npm test` collected no tests (same as before,
vitest 5.1.1 / Node 26). Live check afterwards: `eih_knowledge_v2` 53,905 points, graph 37,066 nodes / 58,982 edges
(unchanged).

**Next**: Avaneesh reviews and opens the PR. Then a first real enrichment run (`--dry-run --limit 5`) only with his OK.
Then Part 4 (`feat/okf-spec-coverage`).

**Blocked**: the vitest runner on Node 26 (unchanged).

---

## 2026-11-29 (later) — System E+OKF built, not run (C45) · branch `feat/system-e-okf`

Part 2 of the OKF task. An extra research system, not a change to A–E. **Not run on any split. No numbers.** No
experiment, ingestion or GPU job. The held-out split was not used: the prompt-identity test reads the dev list only.

**Done**
- `SystemID.SYSTEM_E_OKF = "system_e_okf"`: System E's pipeline and limits plus an OKF navigation brief
  between the question and the retrieved evidence. The task is navigated once, before attempt 0, and the
  brief is reused on every escalation. The brief is background, without `[okf:…]` tags, because E's gate
  scores citations against the chunks.
- **A–E unchanged, proven:** `tests/test_experiments/prompt_capture.py` replays one dev task
  (`eih-phase1-code-014`) through A–E and `system_e_routed` (stubbed retrieval, recording fake model). The
  capture taken on master `f61a58f` is committed as `tests/test_experiments/fixtures/prompts_before_c45.json`.
  All 12 requests on this branch are byte-identical to it. The default manifest hash is unchanged
  (`4adaaedb8462b641` without `.env` on both commits; with `.env` it is checked against the old formula), and
  other systems' raw records gain no fields.
- Manifest `okf` identity (only with `create_default(okf_bundle=...)`): bundle, `bundle_sha256`
  (`OKFBundle.content_hash()`, sorted concept files), concept count, navigator model (the fixed 7B) and its
  digest (frozen with `live=True`), budget, seed search (lexical). `okf_preflight()` refuses a changed bundle
  or model.
- Trial fields `okf_navigation_*` (mode, concepts, calls, tokens, ms, per-call energy, digest). Navigator
  tokens are also inside `input_tokens` / `output_tokens`. Its energy is inside the whole-trial NVML
  window, and its model loads go with the cold starts.
- Wired into the runner, `scripts/job_queue.py` (`--systems system_e_okf`, `--okf-bundle`; not in the default
  list), `analysis.py` (`E -> E+OKF`), and the trace adapter (`_SYSTEM_IDS["E+OKF"]`). Pipeline page option
  "E+OKF". Trace contract **1.1.0**: optional `okf_navigation` in the request (system E only) and in the
  trace, which is a minor change, whereas a new `SystemId` value would be a major one per `docs/API_CONTRACT.md`
  §1. OpenAPI export and example regenerated.
- Docs: `docs/okf.md` §2b, `docs/API_CONTRACT.md`, WORK_PLAN C45 + step 10a, ASK_ME O1–O4.

**Tests**: `python -m pytest` 560 passed, 0 skipped, 0 failed (Qdrant, Neo4j, Ollama up; main checkout's
`.env` loaded). A first full run had 12 failures in retrieval tests: the prompt harness's retrieval stubs
leaked into later tests. Fixed (monkeypatch scope, restored after `capture()`) before this count. Web:
`tsc -b` clean. `npx vitest run --pool=vmThreads`: 10 passed, 1 failed (the existing SSE test,
`ReadableStream` undefined in the vm pool). `npm test`: 1 of 4 runs collected and passed 11 of 11; 3 collected
no tests (vitest 5.1.1 / Node 26.13.1, same as before). Live check after the tests: 53,905 points,
37,066 nodes / 58,982 edges (unchanged).

**Next**: Avaneesh answers ASK_ME O1–O4 (run E+OKF on dev/val or not; navigator model; brief citable; seeds).
Then Part 3 (`feat/okf-enrichment-agent`).

**Blocked**: running E+OKF waits on O1 (and the RQ9 plan item, Part 5).

---

## 2026-11-29 — OKF navigator in the chat agent (C44) · branch `feat/okf-navigator`

Part 1 of the OKF navigation task. App feature only: Systems A–E, `system_e_routed` and the experiment harness are
unchanged. No experiment, research run or ingestion.

**Done**
- `knowledge/okf/navigator.py` `OKFNavigator.navigate(prompt, NavBudget)`: root `index.md` → directory indexes →
  concepts → their links, with a strict JSON-only prompt to the navigator model. Seeded by the existing search
  (`agent.search_hits`, factored out of `discover()` without changing its behaviour). Every returned id is checked
  against the offered options, `validate_concept_id` and `bundle.get`, and rejected ids are listed with the reason.
  Result: concepts with reasons and depth, the path walked, per-call tokens and ms, the model digest and a knowledge
  brief. Invalid JSON twice or a failed call → `discover()` with `mode="fallback"` and the reason.
- `OKFAgent(navigator=...)`: `prepare()` uses the brief; citations, the citation check and gap proposals are
  unchanged, and a citation to a concept not in the brief is invalid. `settings.okf.navigator_model` = the small
  routing tier from `configs/inference.yaml`.
- `/chat` and `/chat/stream` return `okf_navigation` (stream event `navigation` before `context`) and
  `measurements.navigation`; `"navigate": false` restores the old path. Chat page: collapsible "Knowledge used" panel
  (`web/src/components/NavigationPanel.tsx`), bundle text rendered as plain text.
- Two fixes found in live use on the `eih` bundle: "enough" in the same reply that opens a directory is ignored,
  because the model has not seen that directory's entries yet; a search hit the model opened listed "search" twice.
- Docs: `docs/okf.md` §2 diagram and new §2a Navigation; WORK_PLAN C44 and step 24a.

**Measured (app output, not research evidence; laptop-a)**: live chat on the `eih` bundle, navigator
`qwen2.5-coder:1.5b` (`d7372fd8…0a668`), answer model `qwen2.5-coder:7b` (`dae161e2…f4364`), semantic seeds, no code
evidence, no proposals.
- "Which repositories does the knowledge base cover, and what is each one for?": root `index.md` → `repositories/`
  → `repositories/{fastapi,flask,requests,pylint}`, plus 3 search seeds; 2 navigator calls (8.08 s cold, 0.41 s),
  927 in / 54 out tokens, 7 valid citations, 0 invalid. `max_open` = 4 left out 2 of the 6 repositories.
- "How does Flask dispatch a request to a view function?": the 1.5B chose 4 of the 5 offered search hits and said
  "enough" in round 1, so it never opened an index here. Wall time about 30 s per question; about 22 s of that is
  the seed search loading the embedding model in a fresh process.

**Tests**: `python -m pytest` 545 passed, 0 skipped, 0 failed (Qdrant, Neo4j, Ollama up; main checkout's `.env`
loaded, `.corpus_cache` linked, `tools/treesitter` installed). Web: `npm test` (default forks pool) collects **no
tests** on this machine (Node 26.13.1, vitest 5.1.1), on master too. `npx vitest run --pool=vmThreads`: 8 passed,
1 failed; the failure is the existing SSE test (`ReadableStream` is undefined in the vm pool). The two new panel
tests pass. `tsc -b` is clean.

**Next**: Avaneesh reviews and opens the PR; after merge, Part 2 (`feat/system-e-okf`).

**Blocked**: the vitest runner on Node 26 (see Tests); not changed here.

---

## 2026-11-28 — Local merges, M1 key accepted (C43), D10 branch clean-up · `master` (local only, not pushed)

Working local-first: merged locally into `master`, nothing pushed. No experiment, model call, GPU job or ingestion.

**Done**
- Local `master` fast-forwarded to `origin/master` (21a91c9; `docs/askme-decisions-2026-11-25` had already been
  merged on GitHub as PR #20). Then merged locally: `feat/tree-sitter-chunking` (C34; doc conflicts in WORK_PLAN,
  ASK_ME and PROGRESS-A resolved by keeping both sides) and `fix/review-three-reviewers` (C42; clean). Merge
  commits, no rebase needed.
- C43 (ASK_ME K1 = b, K2): `scripts/recover_rating_key.py --accept-method-a` wrote the `m1-rating-01` key once to
  `C:/EIH_keys/` (outside the repo; sha256 equals the stored `key_sha256`; contents never printed). 5 of 40
  answers are word-for-word identical across two systems (attribution arbitrary, ratings unaffected).
- Key holder: Abdon William Luiz (not a rater, not on the team). Disclosure and hand-off in `docs/M1_PROTOCOL.md`,
  `docs/REVIEW_GUIDE.md`, `docs/PROJECT_REPORT.md` §12.
- D10: 15 local branches merged into `master` deleted (`git branch -d`). Kept: `master`, `chore/git-sync-guard`
  (not merged), `feat/tree-sitter-chunking` (merged, but checked out in the main checkout, which has uncommitted
  work). Remote branches untouched.

**Tests**: `python -m pytest` 524 passed, 0 skipped, 0 failed (Qdrant, Neo4j, Ollama up). After the tree-sitter merge 506 passed; after the C42 merge 522 passed; all 0 failed, 0 skipped.

**Next**: hand the key file to the key holder, delete every local copy, and the key holder runs
`review.py verify-key --batch m1-rating-01` once; then ratings first (R1). Push `master` when Avaneesh says so.

**Blocked**: blind ratings until `verify-key` has run.

---

## 2026-11-25 (later) — Three-reviewer review tooling, old names removed, M1 key recovery attempt · branch `fix/review-three-reviewers`

Branched from `origin/docs/askme-decisions-2026-11-25` (b302aaf, not yet merged); rebase onto `master`
after that PR merges. WORK_PLAN C42. No experiment, model call, GPU job or ingestion.

**Done**
- `benchmark/review.py`: optional batch field `reviews_required` (never lowers the split default). Blind
  batches: served to every assigned reviewer until N decisions are in, one decision per person, a fourth
  refused; outcome hidden in the CLI and `report` (`in_blind_review`); `kappa` refused until complete.
  Set to 3 on `calibration-01`, `r5-independent-01`, `test-correctness-01..04` (item hashes unchanged).
- R5 coverage: 44 of 44 pilot tasks have 3 independent slots (calibration-01 10, r5-independent-01 10,
  test-correctness-01..04 6 each); none added.
- `REQUESTERS` / `PAIRS` = Avaneesh Kumar Verma, Sanvi Bhardwaj, Aryan Gupta; test against `reviewers.yaml`.
  Test fixtures use the three names. No "Bharadwaj" in the branch.
- `scripts/recover_rating_key.py`: **NO MATCH** for `m1-rating-01` under the recovery rule. A (seeded
  re-sampling, pool 147) reproduced the stored sha256; B (content) unique on 35 of 40, 5 answers are
  identical text from two systems; A agrees with B on 35/35 and is among B's candidates on 5/5. Nothing
  written. Rating guard: `review.py verify-key` stamps `key_verified_at`; rating refused until set.
- Docs: REVIEW_GUIDE (blind rules, verify-key), M1_PROTOCOL (recovery note), ASK_ME K1/K2, WORK_PLAN C42.

**Tests**: `python -m pytest`: 506 passed, 0 skipped, 0 failed (Qdrant, Neo4j, Ollama up; the 2 `.corpus_cache` tests run with the cache linked).

**Next**: team answers K1 (rebuild `m1-rating-02` or accept A's key) and K2 (key holder, ideally not a
rater). Then the R1 order of work can start (ratings first).

**Blocked**: blind ratings (K1/K2); D10 branch deletion (waits for approval).

---

## 2026-11-25 — Team answers to all open ASK_ME items (docs, config, review queue only) · branch `docs/askme-decisions-2026-11-25`

Decided by CODE RAD for the team, with Avaneesh. No experiment, model, GPU job, ingestion or graph build was run.

**Done**
- ASK_ME: G1, G2, R1, R3, R5, L2, F2, P2, D10, D13, C-9/C-10 moved to Decided (2026-11-25); old Decided entries
  unchanged; T16 left as it is here (decided on `feat/tree-sitter-chunking`).
- Change register C35–C41 (C34 is used on `feat/tree-sitter-chunking`): G2 skip, reviewers (R1/R3), R5 re-review,
  Fresh ~150 (reverses C27), Mode P sample (supersedes D6/C28), D13 counts, [9]/[10] removed.
- Reviewers = Sanvi Bhardwaj, Aryan Gupta, Avaneesh Kumar Verma; every queue/rating slot of Aayan or Radhesh reassigned
  (seed 42). No decision or rating existed yet, so nothing was superseded. Disclosure (supervisor reviewer, developer
  reviewer, jointly drafted pilot tasks) in `docs/PROJECT_REPORT.md` §12 and `docs/REVIEW_GUIDE.md`.
- New queue batch `r5-independent-01` (10 pilot dev/val tasks, all three reviewers); `calibration-01` and
  `test-correctness-01..04` assigned to all three; test pass priority 30 → 15.
- `docs/MODE_P_SAMPLE.md` (seed 42, 50 per set; no official list in the repo, so nothing sampled yet).
- Paper text: 26 repositories / 8 languages, 22 task types + `unknown`; [9]/[10] removed, references renumbered.

**Tests**: `python -m pytest` 490 passed, 0 failed, 0 skipped (Qdrant, Neo4j and Ollama running; live collections unchanged).

**Next**: R5 re-review batch (`calibration-01`, `r5-independent-01`, test pass), after the small `next_item` change
that lets a third reviewer get test-split items (C37); approval of the D10 branch-deletion list.
**Blocked**: D10 deletion (waits for approval); blind ratings need the `m1-rating-01` key, which was in
`C:/EIH_backups` and lost with the SSD (C32): recover it (seeded rebuild, checked against `key_sha256`) or rebuild the batch;
`benchmark/drafting.py` `REQUESTERS` and `benchmark/rating.py` `PAIRS` still list the removed names (code follow-up).

---

## 2026-11-23 (late night) — Step 16: tree-sitter chunking, waves 2+ only (C34) · branch `feat/tree-sitter-chunking`

Branched from `fix/post-ssd-recovery` (not yet merged), so this branch contains that work too.

**Decided**: T16 option (a) (Avaneesh): tree-sitter only for waves 2–4. Windows Smart App Control (enforced)
blocked the native `tree_sitter` Python DLL; Avaneesh chose the WebAssembly route, so Smart App Control stays on.

**Done**
- `tools/treesitter/`: web-tree-sitter 0.27.2 + official grammar .wasm (java 0.23.5, go 0.25.0, rust 0.24.0,
  javascript 0.25.0, typescript/tsx 0.23.2, c 0.24.1, cpp 0.23.4), installed with `--ignore-scripts` (no native build).
- `ingestion/processors/syntax_chunker.py` + opt-in `CodeAwareChunker(syntax=...)`; `ingest_corpus` picks the chunker
  per wave and records it per repository; `scripts/chunking_fingerprint.py`, `scripts/chunking_report.py`.
- Native Python tree-sitter packages uninstalled again (unusable under Smart App Control).

**Measured**
- Wave 1 fingerprint before and after (and re-run for determinism): 53,905 chunks, sha256 `d5c5e2f6…` —
  IDENTICAL. The frozen corpus, manifest and dev/val results are unaffected.
- Real repositories (clones only, nothing indexed): 0 chunks above 512 tokens, 0 uncovered lines.
  Tree-sitter units: gson 3,938/3,944, gin 1,400/1,406, cobra 750/751, serde 2,517/2,517, zstd C 5,612/6,428
  (76 files kept despite local parse errors), zstd C++ 125/125, express 380/607 (102 files have no definitions).
- First version mislabelled "no definitions" as "parse error" and missed CommonJS `x.y = function` and
  `#ifdef`-wrapped C; fixed (zstd C 20% → 87%, express 54% → 63% tree-sitter units).

- Tests: Python **506 passed, 0 failed, 0 skipped** (16 new syntax-chunker tests).

**Next**: step 17 needs a decision before indexing waves 2–4: they must not go into `eih_knowledge_v2`
(the manifest binds 53,905 points); recommended a separate collection per added wave set.

---

## 2026-11-23 (night) — Driver 621.01 re-check finished, Pipeline page, end-to-end tests · branch `fix/post-ssd-recovery`

**Done**
- One machine only (Avaneesh, 2026-11-23): present-tense two-laptop wording removed from `.env.example`,
  `core/config.py`, `docs/API_CONTRACT.md`, `docs/RETRIEVAL_LABELS.md`. `machine_id` stays `laptop-a`
  (stamped into every result and the manifest; renaming it would break comparisons). History unchanged.
- Web: **Pipeline** page (System A–E trace via `/v1/trace/stream`, stage by stage; untrusted text plain).
- Playwright end-to-end tests (`web/e2e`, real API + UI on ports 8010/5180, isolated OKF root and
  collection `eih_okf_e2e`, cleaned up after): status, browsing Google's acme_retail bundle, a human edit
  with attribution, and an agent proposal approved in the browser.
- `test_api_ingest_and_retrieve_file` left a collection `eih_api_test_coll` in the live Qdrant after every
  run; it now deletes it (the leftover held 1 test chunk; removed).

**Measured (driver 621.01, new files under `experiments/results/phase1/machine_A/driver_621.01/`)**
- Idle with **no** CUDA context: 9.2 W (P0), was 27–31 W on 617.14. Power polling at 50 ms: 64.2 W.
- Long-context probe, 7B forced on GPU, encoders resident: 12K peak 5,908 MiB, warm 13.5 s, 756 J;
  16K saturated VRAM, 17.3 s, 930 J; 20K pages to RAM: 87.3 s, 3,361 J, prefill 242 tok/s. Same pattern
  as 617.14 (5,906 MiB / 12.7 s / 763 J; 90.4 s / 3,215 J at 20K): the C4 run settings stand.
- Tests: web unit 7 passed; end-to-end 5 passed; Python 490 passed, 0 failed, 0 skipped (rerun at this commit).

**Next**: WORK_PLAN step 16 (tree-sitter chunking) must leave the frozen wave-1 chunking byte-identical:
plan = new languages only, wave-1 re-chunk compared chunk by chunk before anything is merged.
**Blocked on Avaneesh**: step 6 label review, C29 blind ratings (M1 key lost), ASK_ME items (R3, R5, L2, F2,
P2, D10, D13, C-9/C-10), review of the pending OKF proposal, review of this branch.

---

## 2026-11-23 (later) — Ollama + models, API, web app, `/v1/trace`, live OKF workflow · branch `fix/post-ssd-recovery`

**Done**
- Ollama **0.35.1** installed (installer sha256 = GitHub's published digest). Its tray app auto-downloaded
  0.40.17 and its own server would not start, so auto-update is off, the staged update is set aside, and
  the server runs as `ollama serve` (`scripts/start_eih.ps1`). Models pulled; **all three digests and byte
  sizes equal the CLAUDE.md pins** (1.5B/3B/7B, Q4_K_M).
- Compose ports bound to 127.0.0.1 (SRS S5); containers recreated, data unchanged.
- API: `/okf/*`, `/chat` + `/chat/stream` + `/conversations` (SQLite), `/status`, a `/ready` that really
  checks, `/results`, and the frozen contract **`/v1/trace` + `/v1/trace/stream`** (built by the research
  harness's own `M5BenchmarkRunner`; per-attempt data via a new optional `on_attempt` hook in
  `QualityAwareRAGPipeline.execute`, default None, harness unchanged). Graph router: no silent in-memory
  fallback. HF offline mode for the app.
- Web app `web/` (Node 26.13.1): Chat, Knowledge (OKF explorer/editor), Review, Results, Status.

**Measured (live, 7B, all MEASURED unless stated)**
- First chat after start: 178.5 s, of which 133 s BM25 indexing → background warm-up added (144 s, once).
  Warm: 17.1 s (5,656 in / 76 out tokens, 268.9 J GPU) and 36.2 s (891.9 J) per answer; 7B 100% in VRAM
  at num_ctx 12,288; decode 16.5 tok/s, prefill 226 tok/s.
- Citations: with format rules only in the system prompt the 7B cited nothing (1/1); with the rules after
  the question, 3/3 answers cited, 0 invalid citations. Gap proposals: 0 when asked in the same call (2/2);
  with a separate focused call the 7B filed 1 valid proposal (and 2 correctly rejected: concepts it had
  not read). That proposal is **pending, not approved**: approval is Avaneesh's.
- Driver 621.01 NVML observer probe (new file, Oct file untouched): idle with CUDA context 5.0 W; power
  polling +7..+13 W; counter polling every 50 ms 404 W → "never poll" rule holds.
- Tests: **490 passed, 0 failed, 0 skipped** (Python, incl. live Qdrant/Neo4j/Ollama tests); web 7 passed.

**Next**: Avaneesh reviews the branch (and the pending proposal); finish the driver-621.01 re-check
(no-context idle baseline, long-context probe to a new file); then WORK_PLAN step 6 review → step 7.
**Blocked on Avaneesh**: step 6 label review; C29 blind human ratings (M1 key was lost with `C:\EIH_backups`).

---

## 2026-11-22/23 — Post-SSD recovery (C32) and OKF layer, part 1 (C33) · branch `fix/post-ssd-recovery`

**Done (recovery)**
- Audit: Git 2.56.1, Python 3.11.9 `.venv311` (pip check clean), torch 2.6.0+cu124 CUDA OK, Docker 29.9.3 /
  Compose v5.7.1 were already reinstalled. NVIDIA driver is now **621.01** (rules were measured on 617.14).
- Neo4j was "unhealthy": its healthcheck had the compose default password baked in at container creation
  while the server uses the `.env` one. Volume backed up to `C:\EIH_backups\neo4j_data_2026-11-22_pre-healthcheck-fix.tgz`,
  container recreated (volume untouched); healthy. Python driver 6.2.0 ↔ server 5.18.1 verified.
- `qdrant-client` 1.19.0 → **1.15.1** (matches server 1.15.1; the client warned they were incompatible).
- Corpus re-ingested from `.corpus_cache` (all 6 repos clean at the registry's pinned SHAs):
  **53,905 chunks = 53,905 points** in `eih_knowledge_v2` (flask 1,615 · fastapi 20,353 · requests 1,036 ·
  pytest 7,731 · sphinx 10,701 · pylint 12,469). The old local `ingestion_report.json` (gitignored) was
  overwritten; it had the same totals.
- Graph rebuilt (`scripts.build_graph --wave 1 --reset` on an empty DB): **37,066 nodes / 58,982 edges**,
  every label and relationship count identical to the 2026-10-05 build; 0 indexed files without a node.
  `graph_build_wave1.json` re-written (only provenance + timings differ).
- Node.js **v26.13.1** LTS + npm 11.20.0 (zip, SHA-256 verified, per-user install).
- Ollama **0.35.1** (the version the pinned digests were recorded with): GitHub's release CDN gives
  ~45 KB/s per connection; downloading in 32 verified segments. Models not pulled yet.

**Done (OKF, app feature only — Systems A–E unchanged)**
- Spec studied at source: Google's OKF is **v0.2** (supersedes v0.1; reads v0.1 via §13 fallbacks).
- `knowledge/okf/`: `document` (parse/serialize/validate/trust tiers/staleness), `bundle` (discovery, links,
  conformance, search, index/log), `collaboration` (agent proposals → human approve/reject/edit, optimistic
  concurrency, audit), `producer` (deterministic bundle from wave-1 code, API contract, docs), `sync`
  (Qdrant `eih_okf` + Neo4j `:OKFConcept`), `agent` (grounded answers, link following, citation check,
  gap proposals). `scripts/okf_produce.py`.
- Isolation fix: `Neo4jGraphStore.count_edges()` counts `(:Entity)-[]->(:Entity)` and `clear()` deletes only
  `:Entity`; identical numbers on the research graph (58,982 = 58,982), and the OKF projection can no
  longer change the manifest's graph identity or be wiped by a graph rebuild.
- Bundle `okf_bundles/eih`: 554 concepts, conformant, 3,194 links; `eih_okf` 2,707 points; 528 OKF→File
  bridges. Research counts after the projection: 53,905 / 37,066 / 58,982 (unchanged).
- Google's 4 sample bundles (53 concepts) consume conformant, 0 broken links, round-trip stable.

**Measured / tests**: full suite before OKF tests 467 run → 464 passed, 0 failed, 3 skipped (all "Ollama not
reachable"). OKF tests: 41 (32 spec + collaboration, 6 producer/sync incl. 1 live Qdrant/Neo4j integration test, 3 agent).

**Next**: install Ollama 0.35.1, pull the 3 models and check digests; OKF + chat API routes; `/v1/trace`;
frontend; re-check measurement rules on driver 621.01.
**Blocked**: nothing (download speed only).

---

## 2026-10-06 (evening) — Lock and deadlines removed (C30, C31)

- C30: the 12 Oct hash lock is removed (`lock_sets` and `draft_tasks.py lock` deleted). The seeded
  split, run-once and no tuning on held-out sets stay.
- C31: every deadline removed from the plan docs (SCHEDULE is now an order of work; README,
  ROADMAP, WORK_PLAN, DATASET_PLAN, EXPERIMENT_PLAN, CLAUDE.md, REVIEW_GUIDE). G1 and D3 closed;
  new questions F2 (Fresh back to ~150) and P2 (Mode P scope) in ASK_ME.
- Tests: 435 passed.

**Next** — Step 4 (RQ6) after "go".

---

## 2026-10-06 (later) — Step 3: drafting tool, review queue, M1 rating batch, power check

Decisions recorded (ASK_ME Decided; WORK_PLAN C27–C29).

**3a: drafting tool** (`benchmark/drafting.py`, `scripts/draft_tasks.py`)
- Seeded span sampling; drafts FAIL on missing or out-of-file lines; batches with a rotating requester.
- 40/20/40 split assigned at first approval (a test slot needs a second reviewer).
- Task fingerprints. (`lock_sets` was removed afterwards: C30, no hash lock.)
- Round 1: 70 drafts (6 repos × 6 stages, every claim checked in code, 0 validation failures; 2 spans
  skipped with reasons). Two drafts expose real pinned-code defects: Requests `multiple_domains`, and
  Pylint `visit_try` missing `no-else-raise`.

**3b / 3c: queue by priority**
- calibration (10);
- L1 labels (36);
- audit-fix proposals (20; requester excluded);
- test correctness (24 × 2, rotating pairs);
- drafts (70);
- M1 blind rating batch: 40 answers, 2 raters each, key outside git, protocol pre-registered
  (`docs/M1_PROTOCOL.md`) before any rating.

**3d: power check.** Binary per-stage tests are not detectable at any reachable size; RQ4 energy saving
below MDE. Routing tier from the classifier = from labels on 16/24 dev, 6/12 val.

**3e:** lock dry run (empty: nothing approved yet); the lock covers the pilot files.

**Fixes found on the way:** reviewer CLI forced to UTF-8 (Windows), GPU-hours field in the daily report.

**Review counts today:** 0 decisions (queue just opened). GPU used: 3.7 h (2c run).

**Next** — Step 4 after "go"; drafting rounds continue daily; the M1 selection runs once ratings are in.

---

## 2026-10-06 — Step 2: preflight, approved decisions, confounds on dev/val, freeze

Branch `master-fix`, fast-forwarded to master `58bf4ab` (PR #18).

**Preflight** — clean.
- Graph = build record + exactly the 2 test nodes and 1 edge.
- Working tree: only `docs/SRS.pdf` (untracked).
- Benchmark files unchanged since v1.1; only test IDs were read.

**Approved decisions applied**
- A3: graph backed up (`C:/EIH_backups/…`), 2 nodes and 1 edge deleted; the graph equals its build
  record; the test suite leaves it unchanged.
- A1 / C23: D = C + graph on every task.
- A2 / C24: success = correct AND cites labelled evidence.
- D12: 24 test tasks queued (4 batches, rotating pairs). Found by task ID only: 4 have evidence that
  cannot be shown.
- Found: results JSON was git-ignored, so the 5 Oct Mode R/energy JSON was never committed. Now versioned.

**Step 2**
- 2a / C25: classifier rules from dev only. All four fields right: dev 3 → 12 of 24, val 1 → 2 of 12.
- 2b / C26: fused-only cut-off at 0.25; zero-evidence tasks 0 for every system.
- 2c: probes. Variation comes from the cache/load state and `num_predict` (V1). 3-trial run: 648 units,
  all ok.
- 2d: `docs/BENCHMARK_AUDIT.md`. 7 of the 20 tasks not yet corrected have answer or question problems;
  11 of 36 overall.
- 2e: `docs/FROZEN_CONFIG.md`, manifest `95e5a587c9d60e7a`. The limit is not raised (T1).

**Key measured results (dev/val, descriptive)**
- Token F1 0.235–0.260 for all systems; 0/648 trials at the threshold (M1).
- E refuses 21% with the same unsupported rate as D.

**Next** — Step 3 after "go"; decisions M1, T1, V1 first.

---

## 2026-10-05 (late) — Master prompt Steps 0 + 1: schedule, review queue, measurement validity

Branch `master-fix` (tag `pre-master-fix` = master 68a072d before it).

**Step 0**
- `docs/SCHEDULE.md`: day by day to 20 Oct; GPU budget ≈ 550 GPU-h for Modes R/Q vs ≈ 300
  available, plus Mode P; review need ≈ 135 h vs 84 h. Options are in `ASK_ME.md` (G1, R1).
- Review queue (`benchmark/review.py`, `scripts/review.py`, `docs/REVIEW_GUIDE.md`).
  `calibration-01` (10 dev/val tasks) queued for all four reviewers.
- Found: 9 dev/val tasks cite a doc file with no line numbers (ASK_ME L3).

**Step 1**
- 1a: Mode R metrics plus a run on the 36 dev/val labels (provisional, draft labels). D = C on 33/36
  tasks: the policy picks a graph strategy for only 3 (ASK_ME A1). C/D retrieve nothing on 3 tasks.
- 1b: CO₂e per successful task, including model loads.
- 1c: statistics (`experiments/stats.py`).
- 1d: no invented scores. The 0.50 fills and an unexplained ×1.5 on correctness are removed (C19).
- 1e/1f: citation-span outcome independent of E's gate (C22); blind human-rating subset tools.
- 1g: the manifest binds configs, data files, the collection and the graph (C21). Found: a test had
  written 2 nodes into the live graph. The test is fixed; deletion awaits ASK_ME A3.
  **Real runs are refused until then.**
- 1h: whole-trial NVML energy per trial (C20).
- Measured: retrieval energy per component (B 0.27 J, C 3.07 J, E rung 3 18.87 J net GPU per query;
  cross-encoder 8.72 J).
- `docs/RQ_READINESS.md` written.

**Blocked on Avaneesh:** `ASK_ME.md` (A1, A2, A3, G1, R1–R5, L1, L3, D4, D6, F1, S1, citations).

**Next** — Step 2 (confounds, dev/val only, freeze 9 Oct) after "go".

## 2026-10-05 (night) — Step 3: benchmark corrections (v1.1) and label review sheet

Branch `fix/benchmark-task-corrections` (WORK_PLAN step 6). PR #16 merged before.

**Done** (every change approved by Avaneesh, recorded per task: `human_approved_by`, date, reason)
- 4 tasks corrected against the pinned source: ops-053 (removal was Flask 2.3.0, not 3.0), ops-052
  (replaced a non-existent FastAPI error with the real `Cannot specify Depends in Annotated and default
  value together`, utils.py L368–371), code-014 (`dependency_cache`, not `values`), rev-045 (415/400/500,
  verified by executing Flask 3.0.3 + Werkzeug 3.1.9).
- 12 tasks: cited evidence moved to the verified locations (answers unchanged).
- Benchmark v1.0 → **v1.1** (split assignment unchanged); manifest hash → `149fa6bf2168fd14`.
- Labels rebuilt: 36 labels / 78 evidence spans / 0 open ground-truth issues / 0 spans without a chunk;
  ops-052 no longer flagged. `VERIFIED` record added (only Avaneesh's approvals mark a label verified).
- `docs/RETRIEVAL_LABELS_REVIEW.md`: question, answer and the real text of every labelled span.

**Next** — Avaneesh reviews the 36 labels; step 4: Mode R metrics.

---

## 2026-10-05 (night) — Step 2: own knowledge-graph builder; System D gets graph context

Branch `feat/knowledge-graph-wave1` (WORK_PLAN step 5). PR #15 merged before.

**Found in the existing graph code (master)** — all fixed: file ids embedded the commit so the
retriever never found a seed (0 graph chunks ever); module names via `rstrip(".py")` and `src/` kept,
relative imports ignored (imports never resolved); call targets in another id format, same file only;
"test" substring made all of `src/_pytest/` tests; Neo4j store read only OS env (not `.env`); the
in-memory store invented "Unknown" nodes for dangling edges; expansion walked through the Repository
hub, unordered, and injected chunks did not state the relation; no Git-history layer (plan §6.2).

**Done**
- `knowledge/graph/extractor.py` (repository-level: module map, src layout, relative imports, calls
  incl. methods/self/aliases, TESTS by naming convention, Git history with bulk-commit skip),
  `builder.py` (batched writes, read-back counts, history artifacts — commits/PRs/issues/ADRs/incidents
  ported with the new ids), Neo4j/in-memory `expand` (no hub crossing, all shortest connections) and
  `co_changed` (cosine of shared commits, ≥ 2), retriever ranking (other files first, nearest, then
  TESTS > IMPORTS > CALLS > CONTAINS) with relation-stating chunks, `scripts/build_graph.py`.
- `.corpus_cache` clones were shallow (1 commit each): deepened by 600 commits; HEAD and all files
  unchanged (verified per repo).

**Measured** (`experiments/results/graph_build/machine_A/graph_build_wave1.json`)
- 37,066 nodes (Repository 6, File 7,109, Class 4,071, Function 5,930, Method 9,187, Test 8,193,
  Commit 2,570) / 58,982 edges (CONTAINS 34,490, IMPORTS 5,414, CALLS 11,012, TESTS 1,952, MODIFIES
  6,114), read back from Neo4j = written; 0 dropped edges; 6,919 / 6,919 indexed files have a node;
  24 bulk commits skipped; 19 pylint files unparsable (intentional bad-syntax test data, py3.12 syntax).
- Graph preflight passes. Real query (Flask app context): 4 graph chunks (app.py imports, cli.py,
  app.py↔helpers.py co-changed in 20 commits, reqcontext.rst↔appcontext.rst) in ~277 ms retrieval.
- **Found for calibration (D17):** fused hybrid scores of the 36 dev+val questions are 0.58–0.96;
  with the fixed strategy thresholds 2–5 of 36 get zero evidence (e.g. a FastAPI question: all
  scores ≈ 0.57 < 0.60) — C/D would answer without evidence while B (no threshold) would not.
- Tests: **349 passed**.

**Next** — step 3 (benchmark fixes approved by Avaneesh + labels), then Mode R metrics.

---

## 2026-10-05 (night) — Step 1: chunk fix, re-ingest, Qdrant 1.15.1, line ranges in prompts

Branch `fix/ingestion-chunk-size` (WORK_PLAN step 4). PR #14 (audit) merged before.

**Done**
- Qdrant upgraded 1.13.2 → 1.14.1 → 1.15.1 on the same volume (48,046 points verified each hop;
  now from `docker-compose.yml`, healthy). Backup `C:\EIH_share\eih_knowledge_2026-10-05_qdrant-v1.13.2.snapshot`
  (sha256 `16d6dc42…258e38`, matches the server checksum).
- Chunker rewritten (plan §6.2 structure kept): BGE's own tokenizer, split oversized
  functions/methods/paragraphs/lines, nothing dropped, exact line ranges.
- Re-ingested into `eih_knowledge_v2`; collection name now only from `.env` (was hard-coded in 6 places).
- Retrieved chunks now carry start/end lines: before, the prompt showed no line ranges (no
  `[file:Lx-Ly]` citations possible) and the citation check accepted any cited line.
- Retrieval labels rebuilt against v2.

**Measured**
- Before: 3,485 of 48,046 chunks (7.3%) over BGE's 512 tokens (109 over 2,048).
- After: 53,905 chunks; 0 over 512 (max 512, p50 105, p95 502); 0 files with an uncovered
  non-blank line. Per repo: flask 1,615 · fastapi 20,353 · requests 1,036 · pytest 7,731 ·
  sphinx 10,701 · pylint 12,469 (ingest 311 s total).
- Retrieval check (report §10.3 query): same top-3 files (`docs/reqcontext.rst` L16–29,
  `tests/test_appctx.py` L32–35, `src/flask/ctx.py` L287–307).
- Labels: 36 labels / 76 evidence spans identical; every span still maps to ≥ 1 chunk
  (mean 1.92 → 2.14 chunks per span).
- Tests: **333 passed**.

**Benchmark** — 4 task corrections (ops-052, ops-053, code-014, rev-045) drafted with evidence and
**approved by Avaneesh**; applied in step 3 (`docs/BENCHMARK_FIXES_PROPOSED.md`).

**Next** — step 2: own knowledge-graph builder.

---

## 2026-10-05 (night, final) — restore-original-plan audit (one laptop from now on)

Branch `restore-original-plan` (from `feat/m5-live-calibration`; tag `pre-audit` = state
before). Avaneesh's decision: the whole project on this laptop only (WORK_PLAN C11).

**Done**
- Original plan frozen: `docs/original_plan.md` = the report's Markdown source as first
  committed (b249b2d), checked against the 25/26 Aug PDF text.
- Single config `configs/inference.yaml` for A–E + routing tiers; dead `configs/default.yaml`
  and paid-API models removed.
- Systems C–E now run the real task classifier (were given the answer key since 2026-08-20).
- Plan §9.1 tiers (CO₂e, cost ESTIMATED), CPU energy restored (ESTIMATED), §9.2 latency
  breakdown, truncation flag, untimed warm-up, RQ4 `system_e_routed`.
- Output limit back to the plan's 2,048; two-laptop tooling removed/archived; README title
  and RQ1–RQ8 restored; `docs/CITATION_AUDIT.md`.

**Measured** (laptop-a, dev split only, scratch output — smoke checks, not results)
- 12 units A/B/C × 4 tasks, max_output 1,024: 1 answer truncated at exactly 1,024 (A, task
  010), max prompt 2,002 tokens, no refusals; first retrieval 16–18 s (cold load).
- Same 12 units after the fixes, max_output 2,048: 0 truncated (task 010 completed at 1,134),
  retrieval 31–654 ms, warm-up 46.9 s recorded separately; manifest `42791f0b4216e66f`.
- Classifier vs benchmark labels on the 4 C trials: all 4 fields right on 1 task, 2 of 4 on
  two, 0 of 4 on one.
- Tests: full suite **323 passed**.

**Next** — step 4 (chunk fix + re-ingest), step 5 (own graph builder); decisions D3, D9,
D13–D16 in WORK_PLAN §4.

---

## 2026-10-05 (late night) — Full audit against the original plan + A3 integrity fixes

Branch `feat/m5-live-calibration` (task A3). Requested by Avaneesh: check everything
against the original plan, fix what can be fixed, one plan for both laptops.

**Audit findings**
- Two plans existed: `docs/WORK_PLAN.md` (A) and `docs/PROJECT_PLAN.md` on laptop-b's
  unmerged branch `docs/project-plan` (written in parallel, 01:36). That is the branch
  laptop-b could not merge (conflicts in CLAUDE.md/README). WORK_PLAN had also lost
  original-plan items (400–500 EIH-SWE tasks, licence audit, external Mode R/Q datasets,
  criticality slice, EIH-Fresh, systems studies). **WORK_PLAN rewritten as the single
  plan**: every original-plan and PROJECT_PLAN item kept (A7–A13, B7–B15), change
  register §7 (C1–C10), open decisions §6, ID mapping §8, two-laptop routine §9.
- My own fix `chore/git-sync-guard` c49800e (guard skips when the script is absent) was
  never merged → cherry-picked here `[must-pull]`.
- Laptop-b's F2/F3/F5 (energy labels) were still open; F4 was already resolved by Phase 1b.
- New silent defects in the M5 runner (all fixed, see Done).

**Done** (all verified by a real 4-unit job-queue smoke run on Ollama, dev split, scratch)
- Runner no longer invents numbers: local cost 0.0 had been replaced by gpt-4o-mini
  prices, missing energy/CO₂e by 45 W + 60 W × latency at the UK grid. Missing values now
  fail the trial (recorded as an error by the queue).
- Measured NVML energy, energy tier and max GPU temperature now reach `TrialResult`
  (smoke: 338–2,523 J measured per trial; an escalated System E trial with reranking
  correctly ESTIMATED); `cpu_energy_joules` None instead of TDP × latency.
- System A: no-retrieval prompt (smoke: answered with 482 / 166 tokens instead of
  refusing in ~1.5 s).
- Manifest built from runtime settings: hash `aa733133d041f11c` → **`bc6c83d062f075d9`**
  (7B, temp 0, num_ctx 12,288, 1,024 tokens, 713 g/kWh, 6 pinned repos, $0); job queue
  refuses a manifest/runtime mismatch.
- Systems D/E now get the Neo4j graph store (laptop-b's B3 finding: D equalled C); job
  queue graph preflight refuses D/E until the graph has all 6 repos — on this laptop it
  correctly refuses (0 Repository / 1 File node).
- EnergyEstimator F2/F3/F5 labels fixed. CLAUDE.md current state updated.
- Tests: 14 new; full suite **318 passed**.

**Must pull (Laptop B)** — `.claude/settings.json` (guard fix), `CLAUDE.md`,
`docs/WORK_PLAN.md` (single plan; replaces `docs/PROJECT_PLAN.md`).

**Blocked / for Laptop B** — B7 chunk fix and B1 ops-052/053 before A3's calibration run;
B3 F6 (Repository hub in graph expansion) before merge; B10 API graph store.

**Next**
- [ ] Restore `neo4j.dump` from laptop-b (copy to `C:\EIH_share\`), run graph preflight
- [ ] A3 calibration run on the 12 val tasks once B7 + ops-052/053 land
- [ ] Decisions D1, D3, D4, D9, D10 (WORK_PLAN §6) with Avaneesh

---

## 2026-10-05 (night) — Phase 1b step 7: GPU job queue

Branch `feat/gpu-job-queue` (off `feat/local-inference-routing`; task A2 step 7).

**Done**
- `scripts/job_queue.py`: one unit = (system, task, trial). Exactly-once ledger
  (`results.jsonl`, fsynced; re-running the same `--run-id` resumes, a half-written line
  from a crash re-runs), errors recorded with the exception (never dropped;
  `--retry-errors`), units interleaved and shuffled per trial round (seed 42) so no
  system always runs first/last, the 90 °C discard-cool-repeat rule (temperature read
  between units only), a GPU lock file, and the held-out test split only with
  `--final-test`, once. Writes `run.json` (provenance), `plan.jsonl`, `discarded.jsonl`,
  `summary.json` under `experiments/results/queue/<machine>/<run-id>/`.
- Tests: 11 new; full suite **267 passed**.
- Smoke run (2 dev tasks × baseline_a + system_e × 1 trial, real Ollama/Qdrant, written
  to scratch — not a result): 4/4 ok, resume re-ran 0 units.

**Found (for A3 — runner defects, not queue defects)**
- **System A refuses everything:** `BaselineRAGPipeline` with `skip_retrieval=True` still
  uses the evidence-only SYSTEM_PROMPT, so the 7B answers "INSUFFICIENT EVIDENCE" (~1.5 s,
  47–59 tokens) → A→B would measure a strawman. A needs its own no-evidence prompt.
- **Measured energy never reaches the trial record:** `M5BenchmarkRunner._evaluate_trial`
  sets `gpu_energy_measured_joules=None` and computes `cpu/gpu_energy_joules` as
  45 W / 60 W × latency; the NVML energy from `OllamaProvider` (and its per-call max
  temperature) is dropped. Must be wired before any A–E number counts.

**Next**
- [ ] Step 8: PRs (`feat/local-inference-routing` = step 6, then this branch)
- [ ] A3: fix the two runner defects above, manifest re-freeze, live calibration

---

## 2026-10-05 (evening) — Phase 1b step 6: long-context probe → context budget

Branch `feat/local-inference-routing` (task A2). Script `scripts/phase1_long_context_probe.py`.

**Decision (owner, 2026-10-05):** every model and system runs at **num_ctx 12,288, all
layers on the GPU (`num_gpu 999`), output limit 1,024 tokens** (was 4,096 / 2,048).
Thermal rule for long runs: work up to 90 °C; a condition with a call above 90 °C is
discarded and repeated after cooling to 65 °C.

**Measured** (laptop-a, encoders resident, real-corpus prompts, 1 cold + 2 warm per point)
- Prompt sizes (`long_context_sizes.md`): overhead 236 tokens; formatted chunk p50 117,
  p95 515, p99 903. DERIVED prompt for the widest rung (20–24 chunks): p95 5.5–6.4K,
  p99 7.5–9.0K tokens → fits 12,288 − 1,024.
- 7B all-on-GPU (`long_context_probe.md`): 4K 37.0 tok/s · 8K 35.4 · **12K 34.6 tok/s,
  peak 5,906 / 6,141 MiB, ~763 J/call** · 16K 33.1, VRAM full (6,088) · 20K prefill
  collapses 1,400 → 237 tok/s, 90 s, 3.2 kJ/call · 24K 170 s, 5.4 kJ/call. Ollama still
  reports 100% on GPU at 20K+: the WDDM driver pages to system RAM.
- 7B Ollama default placement: 82% → 64% on GPU as context grows; decode 20.1 → 3.3 tok/s.
- At 12K (`ctx12k_small_models/`): 1.5B 111 tok/s, peak 2,338 MiB; 3B 68.5 tok/s, peak
  3,368 MiB; both 100% on GPU.
- Routing switch 7B → 3B → 1.5B → 7B via the real provider at 12K with ~8.9K-token
  prompts: Ollama evicts the 7B for the smaller models and vice versa; every call 100% on
  GPU, context check headroom ~3,150 tokens.
- Tests: 256 passed (one test updated: all tiers now get `num_gpu 999`).

**Found**
- **81 corpus chunks are > 2,048 tokens, 9 are > 8,192, the largest 67,021** (lockfiles,
  contributor/sponsor lists, `plugin_list.rst`, a 39K-token test file). The prompt guard
  refuses such prompts (no silent truncation), but they must be fixed at ingestion — asked
  Laptop B (see Must pull / Blocked).
- At 24K the Qwen tokenizer counted 23 tokens more than Ollama (exact match up to 20K);
  over-counting is the safe direction for the truncation guard.

**Must pull (Laptop B)** — `core/config.py` max_tokens 2048 → 1024; `configs/models.yaml`
`num_gpu 999` for all three models; `OllamaProvider.DEFAULT_NUM_CTX` 4096 → 12288.

**Blocked / for Laptop B (before A3, ~14 Oct)**
- Re-chunk: cap chunks at ~512 tokens (BGE-small embeds only the first 512) and skip
  lockfiles / generated data; re-ingest, new snapshot in `C:\EIH_share\`, re-check labels.

**Next**
- [ ] Step 7: `scripts/job_queue.py`; Step 8: PR
- [ ] A3: correct and re-freeze the manifest (also stale: `model_max_tokens` 2048)

---

## 2026-10-05 — Phase 1b (steps 1–5 of 8): OllamaProvider, routing, escalation

Branch `feat/local-inference-routing` (task A2 in `docs/WORK_PLAN.md`).

**Done**
- **Decision:** Systems A–E use a fixed `qwen2.5-coder:7b`, all layers on the GPU;
  routing (1.5B→3B→7B) is an added system compared against it (RQ4).
- 7B option A measured (`vram_study_7b_forced_gpu.json`): forcing all layers onto
  the GPU fits and is faster and cheaper (numbers below).
- `OllamaProvider`: temperature 0 + seed 42, exact tokens, cold start measured
  separately, NVML energy per call (MEASURED), cost 0 (DERIVED), model digest,
  and it **refuses prompts that would be silently truncated** (exact Qwen
  tokenizer count matched Ollama 702 = 702).
- **Silent defects fixed:** pipelines and M5 runners fell back to `MockLLMProvider`
  when no OpenAI key was set (the final-test CLI would have run on the mock); the
  manifest's escalation limit never reached the pipeline; the `.env` escalation
  value was never read; `configs/default.yaml` is not loaded at runtime (labelled).
- `TierRouter` wired into `QualityAwareRAGPipeline`; tests assert the `model`
  field of every HTTP request actually sent. Escalation limit 2 → 3 (manifest hash
  `fcdbfa1b825d11e4` → `aa733133d041f11c`).
- Tests: **229 passed** (incl. live Ollama tests on this laptop).

**Measured** (Laptop A, warm n=5, ~1,338 prompt + 128 output tokens, num_ctx 4096)
- 7B default placement (82% on GPU): 22.1 tok/s, 390.1 ± 8.9 J per call
- 7B `num_gpu=999` (100% on GPU): **38.1 tok/s, 306.8 ± 11.8 J per call**, device
  peak 5,342 MiB of 6,141 with the encoders resident; reached 89 °C with hw thermal slowdown

**Must pull (Laptop B)**
- Defaults changed: provider `ollama`, model `qwen2.5-coder:7b`, temperature 0.
- **Edit your `.env`: `EIH_QUALITY_MAX_ESCALATION_ATTEMPTS=3`** (yours says 2, and
  `.env` values are now actually applied).
- Runs without an explicit provider now use the real Ollama; `--provider mock` only for tests.

**Next**
- [ ] Step 6: 20K-token long-context probe → set the context budget (needed before
      any real run: the final escalation rung can exceed num_ctx 4096) — STOP point
- [ ] Step 7: `scripts/job_queue.py`; Step 8: PR
- [ ] A3: correct and re-freeze the manifest (stale: gpt-4o-mini, temp 0.1, UK carbon,
      60 W, OpenAI prices, 2 repos)

---

## 2026-10-05 (later) — Two-laptop git sync guard

Branch `chore/git-sync-guard`.

**Done**
- PR #4 (Phase 1a) merged to `master` (`a29ccfa`).
- `scripts/git_sync_guard.py` + hooks in `.claude/settings.json`: at session start Claude fetches
  and reports what the other laptop merged; code edits are blocked while a must-pull change
  (`[must-pull]` tag or any shared-file change) is missing. 6 end-to-end tests on throwaway repos.
- CLAUDE.md session routine rewritten around the guard; WORK_PLAN §6 updated.

**Must pull** — this change itself is `[must-pull]`: Laptop B must `git pull` on master, then
restart Claude Code (or open `/hooks`) and approve the project hooks when asked.

**Next** — Phase 1b on `feat/local-inference-routing` once the 7B decision is made.

---

## 2026-10-05 — Phase 1a: local inference audit, energy meter, VRAM study

Branch `feat/local-inference` (task A1 in `docs/WORK_PLAN.md`).

**Done**
- Environment audit: RTX 4050 Laptop 6141 MiB, driver 617.14, NVML default power limit
  80 W (max 140 W); torch 2.6.0+cu124; Ollama 0.35.1; qwen2.5-coder 1.5b/3b/7b (all
  Q4_K_M) pinned by digest in `CLAUDE.md`. `.env`: `laptop-a`, CPU 45 W, GPU 60 → 80 W.
- **Bug fixed:** 8 settings groups never read `.env` (only OS env vars) on either laptop —
  TDP, carbon, quality, reranking and graph settings in `.env` were ignored. Now fixed,
  12 regression tests.
- New `NvmlEnergyMeter` (energy counter at start/end only), `experiments/provenance.py`
  (machine_id, GPU, torch/CUDA, Ollama digests, git SHA in every result), `Settings.machine_id`.
- **Measurement finding:** querying the GPU during a measurement perturbs the energy
  counter on this driver (power polling +9–12 W, counter polling +100 W; evidence in
  `experiments/results/phase1/machine_A/nvml_observer_probe.json`). First VRAM-study run
  discarded and re-run with the fixed meter.
- `docs/WORK_PLAN.md` created; README, ROADMAP, CHANGELOG, CLAUDE.md, report updated.

**Measured** (Laptop A, git `215a482`, `experiments/results/phase1/machine_A/vram_study.{json,md}`;
~1,338 prompt + 128 output tokens, num_ctx 4096, temp 0, seed 42; warm n=5, co-resident with encoders)
- 1.5B: 100% on GPU, device peak 1920 MiB, 131 tok/s, **105.7 ± 10.3 J** per call
- 3B: 100% on GPU, device peak 2870 MiB, 76 tok/s, **174.2 ± 10.7 J** per call
- 7B: **82% on GPU** (3992 of 4886 MiB), device peak 4806 MiB, 22 tok/s, **390.1 ± 8.9 J** per call
- Encoders (BGE-small + cross-encoder): +490 MiB device VRAM
- Test suite: 200 passed (Qdrant up) at `8378760`

**Next** (Phase 1b, branch `feat/local-inference-routing`)
- [ ] Decide 7B handling: A) force all layers on GPU (`num_gpu`) and measure, B) A + flash attention, C) accept 82%
- [ ] `OllamaProvider`; routing wired with per-call model-id logging and tests
- [ ] `max_escalation_attempts` 2 → 3 — NB `.env.example` now pins it (show manifest-hash change first)
- [ ] 20K-token long-context probe for the 7B KV cache (large-LLM baseline options)
- [ ] `scripts/job_queue.py`
- [ ] Re-measure reranker energy in batches (report §10.4 figures came from one power sample)

**Blocked / decisions needed**
- 7B handling (above). Large-LLM baseline strategy (dataset spec §7.3). Licence audit (§4.1).

---

## 2026-10-03 — Repository consolidated and shared

**Done**
- Committed ~70 files of uncommitted work from 26 Aug as 8 logical commits on
  `phase-2-intelligence`, to be shared with Laptop B via GitHub.
- Added `.gitattributes` (LF), hardened `.gitignore` (`.corpus_cache/`, snapshots,
  dumps, model weights).
- Test suite: **176 passed, 2 skipped** (the 2 need Docker Qdrant running).
- Added collaboration docs: `CLAUDE.md`, `SETUP_LAPTOP_B.md`, `docs/WORKFLOW.md`.
- Exported Qdrant `eih_knowledge` (48,046 points) to `C:\EIH_share\eih_knowledge.snapshot`
  (169 MB, SHA256 `a5b20b44…cbced7`); restore verified into a clean Qdrant v1.15.1.
  No Neo4j dump: the graph holds only a 2-node test fixture.

**State of the system**
- Implemented: ingestion, BGE embeddings (GPU), Qdrant, BM25 (corpus-backed),
  hybrid retrieval, cross-encoder reranker, knowledge graph, task classifier,
  adaptive retrieval, quality gate + escalation, NVML energy, region-aware CO₂e
  (India, 713 gCO₂e/kWh), M5 evaluation framework.
- Audit fixes: P0-1 (correctness in composite quality) and P0-2 (refusal credit
  capped, UNFOUNDED vs VALID refusal) applied with tests.
- Corpus wave 1 ingested: flask, fastapi, requests, pytest, sphinx, pylint —
  48,046 chunks.

**Not done / next** (superseded by the 2026-10-05 entry above)
- [x] Install Ollama + Qwen2.5-Coder 1.5B / 3B / 7B-Q4 (done 2026-10-04).
- [ ] Wire `routing/` into the pipeline (RQ4).
- [ ] P0-3: re-run validation calibration with a live local LLM; re-freeze manifest.
- [ ] Decide `max_escalation_attempts` 2 → 3 (reranking rung unreachable at 2).
- [x] Record `machine_id` automatically (`experiments/provenance.py`, 2026-10-05).
- [ ] Laptop A's existing `eih-qdrant` container (and its volume data) is still
      Qdrant **v1.13.2**, while `docker-compose.yml` pins v1.15.1. Do NOT run
      `docker compose up` on it blindly (that jumps two minor versions on the stored
      data); use `docker start eih-qdrant` for now, then either upgrade via 1.14.x
      or recreate the volume from `C:\EIH_share\eih_knowledge.snapshot`.
- [ ] First real Mode R / Mode Q run of Systems A–E (dev split only).

**Blocked / decisions needed**
- Large-LLM baseline strategy (dataset spec §7.3).
- Licence audit for external datasets (dataset spec §4.1).
