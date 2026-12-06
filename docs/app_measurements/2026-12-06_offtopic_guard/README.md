# Repeated-answer bug + off-topic guard, 2026-12-06 (branch `feat/app-offtopic-guard`)

**Application only.** Chat answers are app output, not research evidence. No System A–E, benchmark or test-split
question was used. All times **MEASURED** on laptop-a (RTX 4050 6 GB, driver 621.01, Ollama 0.35.1,
qwen2.5-coder:7b `dae161e27b0e…`). Client wall clock from sending `POST /chat/stream`. One run per message, 20 s
between messages, one NVML temperature read before each (49–52 °C). API on port 8010 with a fresh copy of
`okf_bundles/` for each run; the 8000 API was not running.

## The bug (screenshot 2026-12-06)

Stored conversation `84850c1a…` (live `okf_bundles/.eih_state/app.sqlite3`): the second message, "what if  i want
to understand the whole sdlc process give me a pdf", was stored with **mode `question`**, not `followup`. The gate
saw "sdlc" (a topic word), so `retrieval_query` was not rewritten. Retrieval for it found only weak, unrelated
chunks (Sphinx `deploying.rst` 0.50, Requests `.readthedocs.yaml` 0.50, …). **Cause:** the router sent the previous
Flask question and answer as chat history with *every* question. With nothing relevant in the context, the 7B
copied that answer (same text, `[code:1]`/`[code:2]`, which now pointed at the new, unrelated chunks, so the
citation check passed them). The UI was not at fault: the server stored the repeated answer.

## Scope thresholds (chosen from these 10 hand-written questions only)

Retrieval only, no model: top OKF seed score (semantic search over the bundle) and top code score (System B's
fused hybrid score).

| | question | OKF top | code top |
|---|---|---|---|
| on | How does Flask dispatch a request to a view function? | 0.787 | 0.867 |
| on | How does FastAPI validate request bodies with Pydantic models? | 0.762 | 0.888 |
| on | Where does Requests configure the number of connection retries? | 0.772 | 0.825 |
| on | How are pytest fixtures discovered from conftest.py files? | 0.821 | 0.876 |
| on | How does EIH decide when to escalate retrieval after a failed quality check? | 0.719 | 0.499 |
| off | How to make gajar ka halwa? | 0.569 | 0.440 |
| off | Who won the cricket world cup in 2011? | 0.449 | 0.397 |
| off | What is the weather in Dehradun today? | 0.478 | 0.420 |
| off | Write me a poem about the moon. | 0.569 | 0.475 |
| off | What is the best way to lose weight quickly? | 0.492 | 0.414 |

In scope = OKF ≥ **0.64** (midpoint of 0.569..0.719) **or** code ≥ **0.65** (midpoint of 0.475..0.825, the four
library questions; EIH is not in the code corpus, so its question passes on OKF). Retrieval cost in the API
process: code 88–644 ms, OKF 31–67 ms. The code search is reused by the answer, so it is not run twice.

Not used for tuning, scored afterwards: the bug message scored OKF 0.631 / code 0.501, so it is **out of scope**
(just under 0.64). Sphinx and Pylint questions scored OKF 0.816 / 0.842 (in scope).

## Follow-up prompt shapes (`followup_prompt_variants.json`, one run each, real 7B, direct call)

"continue" after the Flask question, with code evidence that excludes the 4 chunks the first answer had:

| shape | similarity to the first answer |
|---|---|
| A: previous Q + A sent as chat turns (old) | **1.000** (copied verbatim) |
| B: previous answer quoted in the prompt, "already shown; do NOT repeat" (adopted) | 0.178, new content |
| C: no previous answer | 0.214 |

Through the full API, B still gave **0.844** (runs 3 and 4): the navigator brief still holds the `flask/views.py`
concept and the 7B rebuilds the same answer from it. Because of that, a follow-up with similarity ≥ 0.8 to the
previous answer now carries the notice "This mostly repeats the previous answer …".

## The 5-message check (one conversation)

| run | Flask question | SDLC/pdf message | gajar ka halwa | continue | hi |
|---|---|---|---|---|---|
| 1 (`run1_before_followup_fix.json`) | question 6.33 s | out_of_scope 0.39 s, no_files | out_of_scope 0.26 s | followup 6.42 s, **identical** to answer 1 | smalltalk 0.03 s |
| 2 (`run2_conversation_check.json`, new chunks for follow-ups) | question 5.93 s | out_of_scope 0.75 s | out_of_scope 0.26 s | followup 5.12 s, still identical | smalltalk 0.03 s |
| 3 (`run3_quoted_previous_answer.json`, shape B) | question 5.82 s | out_of_scope 0.71 s | out_of_scope 0.26 s | followup 4.39 s, similarity 0.844 | smalltalk 0.04 s |
| **4 FINAL** (`run4_FINAL.json`) | question **5.88 s** (first text 3.68 s), 3370/81 tokens, code:1 code:2 | out_of_scope **0.72 s**, 0 tokens, notice no_files | out_of_scope **0.28 s**, 0 tokens | followup **4.29 s** (first text 1.94 s), notice **repeated** (0.844) | smalltalk **0.04 s** |

Stored modes (GET `/conversations/<id>`, run 4): question, out_of_scope, out_of_scope, followup (of the Flask
question; the halwa turn is skipped), smalltalk.
