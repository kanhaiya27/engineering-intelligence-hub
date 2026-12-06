# App chat speed, 2026-12-06 (branch `feat/app-chat-speed`)

**Application only.** Chat answers are app output, not research evidence; no System A–E, benchmark or
test-split question was used. All times **MEASURED** on laptop-a (RTX 4050 6 GB, Ollama 0.35.1), client wall
clock from sending `POST /chat/stream` (`scripts/app_chat_timing.py`), one run per question, 20 s between
questions, GPU 39–53 °C before each question. API on port 8010 with a copy of `okf_bundles/` (the normal API on 8000 was stopped so
only one process held the GPU). Models: qwen2.5-coder:7b `dae161e27b0e…`, :3b `f72c60cabf62…`, :1.5b
`d7372fd82851…`.

Q1 "How does Flask dispatch a request to a view function?" · Q2 "How does FastAPI validate a request body with
Pydantic?" · Q3 "How does pytest discover test files?"

Seconds to the event; nav = navigator LLM calls / navigator ms; tokens = answer call in / out; cold = Ollama
model loads during the question.

| run | Q | conversation | context | first delta | last delta | answer | nav | tokens | citations | cold loads |
|---|---|---|---|---|---|---|---|---|---|---|
| 0 before (master: 1.5B nav, 7B answer, proposals on) | Q1 | 3.5 | 17.3 | 25.4 | 27.2 | 34.5 | 1 / 9.4 | 6852 / 257 | code:1, code:2 | 1.5B 3.9 s + 7B 6.1 s |
| | Q2 | 2.4 | 15.8 | 24.5 | 26.4 | 35.0 | 1 / 9.0 | 8659 / 278 | code:1, code:2 | 1.5B 4.2 s + 7B 6.2 s |
| | Q3 | 2.4 | 15.8 | 25.1 | 25.9 | 33.6 | 1 / 8.6 | 9336 / 192 | code:1 | 1.5B 4.0 s + 7B 6.4 s |
| 1 7B navigates + answers, proposals off | Q1 | 3.4 | 14.9 | 17.1 | 18.9 | 19.0 | 2 / 7.1 | 3370 / 68 | code:1, code:2 | none |
| | Q2 | 2.4 | 13.9 | 16.3 | 18.2 | 18.2 | 2 / 6.8 | 3581 / 71 | code:1 | none |
| | Q3 | 2.4 | 12.2 | 15.1 | 16.8 | 16.8 | 1 / 5.6 | 4631 / 62 | code:1 | none |
| 2 navigator off, proposals off | Q1 | 2.3 | 10.8 | 16.4 | 18.9 | 18.9 | – | 5762 / 88 | code:1, code:2, code:4 | none |
| | Q2 | 2.3 | 10.9 | 16.9 | 19.0 | 19.0 | – | 6549 / 75 | code:1, code:2 | none |
| | Q3 | 2.4 | 11.1 | 17.4 | 19.2 | 19.2 | – | 7173 / 62 | code:1 | none |
| **3 = run 1 + IPv4-first localhost (the new default)** | Q1 | 1.2 | 4.0 | **4.1** | 5.9 | **6.0** | 2 / 2.6 | 3370 / 68 | code:1, code:2 | none |
| | Q2 | 0.3 | 3.0 | **3.2** | 5.0 | **5.1** | 2 / 2.0 | 3581 / 71 | code:1 | none |
| | Q3 | 0.3 | 1.8 | **2.0** | 3.7 | **3.7** | 1 / 1.3 | 4631 / 62 | code:1 | none |
| 4 = run 2 + IPv4-first | Q1 | 0.3 | 0.6 | 1.1 | 3.3 | 3.4 | – | 5762 / 81 | code:1, code:2 | none |
| | Q2 | 0.3 | 0.7 | 1.3 | 3.7 | 3.7 | – | 6549 / 87 | code:1, code:2, code:3 | none |
| | Q3 | 0.3 | 0.9 | 1.5 | 3.3 | 3.3 | – | 7173 / 62 | code:1 | none |
| 5 3B navigates + answers, IPv4-first | Q1 | 0.3 | 6.9 | 7.8 | 9.0 | 9.0 | 3 / 6.4 | 3370 / 86 | code:2, okf:…/flask/views.py | 3B 4.6 s (replaces the 7B) |
| | Q2 | 0.3 | 3.0 | 4.4 | 5.7 | 5.8 | 3 / 2.5 | 4950 / 97 | **none** | none |
| | Q3 | 0.3 | 3.3 | 4.6 | 6.1 | 6.1 | 3 / 2.8 | 4631 / 111 | **none** | none |

Findings:
- **Model swap confirmed.** In run 0, `/api/ps` showed only the 7B before and after every question, but inside
  each question Ollama loaded the 1.5B navigator (3.9–4.2 s, logged "Ollama cold start") and then reloaded the
  7B for the answer (`generation_extra.cold_start` 6.1–6.4 s). The 7B at num_ctx 12,288 uses 5.2 GB of the 6 GB,
  so the two cannot stay loaded together. Proposals (a second 7B call) added 7.3–8.6 s before `answer`.
- **IPv4 vs IPv6 `localhost`.** Ollama, Qdrant and Neo4j listen on 127.0.0.1 only, so a new Python connection to
  `localhost` first waits for `::1` to fail: 2,407 ms vs 283 ms to 127.0.0.1. HTTP clients drop idle connections
  after a few seconds, so every question paid this several times (OKF search 4.1 s, code retrieval 4.3 s, before
  `conversation` 2.4 s). The fix (`app.api.prefer_ipv4_localhost`, API process only) also cut the API's start-up
  warm-up (Qdrant scroll of 53,905 chunks) from 124 s to 4.8 s.
- **Default: 7B for both navigation and answer, proposals off.** It meets the goal (first text 2.0–4.1 s, full
  answer 3.7–6.0 s, from 33.6–35.0 s) and keeps the OKF navigation walk in the trace. Navigator off (run 4) is
  0.9–2.6 s faster still; set `app.chat.navigate: false` to use it. The **3B** is not faster: as navigator it
  needs 3 calls. It also cited nothing in 2 of 3 answers, so it is not the default.
- Quality note (3 questions, not an evaluation): with the 7B navigator the prompts are smaller (3.4–4.6K vs
  6.9–9.3K tokens) and the answers shorter (62–71 vs 192–278 output tokens). On Q3 runs 3 and 4 say pytest looks
  for files that "end with `.py`", which is wrong (the default is `test_*.py` / `*_test.py`); run 0 had it right.

Files: `0_…json` to `5_…json` are the raw outputs of `scripts/app_chat_timing.py` (answers included).
