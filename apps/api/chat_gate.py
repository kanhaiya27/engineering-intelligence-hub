"""
Chat gate for the EIH application: decides, before any retrieval or model call, whether a
chat message is small talk, a follow-up of the conversation, or a new question.

Application only, never used by Systems A-E (the research harness never calls it).

Rules (word lists + length, no LLM, deterministic):

* A message that names a library, EIH, or a code word (function, route, error, ...) is never
  small talk.
* **followup**: the conversation already has a question, and the message is either SHORT
  (<= app.chat.followup_max_words, 6) and a follow-up phrase ("continue", "go on", "more",
  "why?", "example?", "explain that", ...) or refers back to the last answer ("how does that
  work"), or it starts with an explicit continuation word ("continue ...", "elaborate ...",
  "expand ...", "go on ...") at any length. A longer message with its own topic is a new
  question (2026-12-06: "what if i want to understand the whole sdlc process give me a pdf").
* **smalltalk**: short, and every word is a greeting / thanks / chit-chat word ("hi bro",
  "thanks!", "how are you"). A follow-up phrase with nothing to follow ("continue" as the
  first message) is also answered as small talk instead of searching for the word.
* everything else is a **question**.

Small talk gets an instant fixed reply (no retrieval, no model: 0 tokens). A follow-up is
answered with the conversation: retrieval uses the previous question plus this message, and
the model gets the previous question and answer QUOTED in its prompt (never as earlier turns,
which the 7B copied word for word) and is asked to add only what is new. A new question is answered WITHOUT the earlier turns (bug of 2026-12-06: with the
previous Flask answer in the prompt and no relevant evidence, the model repeated that answer
word for word for an unrelated question).

Also here (application only): the scope check on retrieval scores (`scope_check`, thresholds in
app.chat), the reply for out-of-scope questions, requests EIH cannot do (files, email) and the
note for answers without any valid citation.
"""

from __future__ import annotations

import re
from typing import Dict, List, Literal, Optional

from core.inference import app_config

Kind = Literal["smalltalk", "followup", "question"]
Mode = Literal["smalltalk", "followup", "question", "out_of_scope"]

_WORD_RX = re.compile(r"[a-z0-9_.+#-]+")

# Libraries the EIH corpus covers, EIH itself, and code words. Any of these -> not small talk.
TOPIC_WORDS = frozenset("""
flask fastapi requests request pytest pylint sphinx eih okf werkzeug jinja starlette pydantic uvicorn
python py code function functions class classes method methods module modules package api apis
route routes routing router view views endpoint endpoints decorator decorators fixture fixtures plugin
plugins hook hooks test tests testing lint linter linting docs documentation config configuration
error errors exception exceptions bug bugs traceback stack import imports install dependency
dependencies http https url urls json session sessions retry retries timeout timeouts auth
authentication middleware database sql async await thread threads blueprint blueprints template
templates cli argument arguments parameter parameters variable variables sdlc design architecture
deploy deployment build compile git commit repository repo
""".split())

# Words that make up greetings, thanks and chit-chat.
SMALLTALK_WORDS = frozenset("""
hi hii hiii hello helo hey heya hiya yo sup wassup whatsup howdy greetings namaste hola
bro brother bruh dude buddy man mate sir maam friend fam guys all there everyone
good morning afternoon evening night day gm gn
thanks thank thx ty tysm thankyou thanku cheers appreciated appreciate great awesome nice cool perfect
ok okay k kk okk alright fine sure yes yeah yep yup no nope nah
bye goodbye cya later see soon take care
how are you u r doing whats what's up is it going who what can do this are your name
lol haha hmm hm oh ah wow welcome please pls much so very a lot the
""".split())

# Whole-message follow-up phrases (punctuation stripped, lower case).
FOLLOWUP_PHRASES = frozenset("""
continue|go on|keep going|carry on|more|tell me more|say more|and|and then|then|next|what else|
why|why so|why is that|how so|how come|example|examples|an example|give an example|give me an example|
show an example|show me an example|for example|example please|any example|code example|show code|
show me code|show me the code|explain|explain that|explain this|explain it|explain more|explain further|
elaborate|please elaborate|can you elaborate|elaborate on that|expand|expand on that|go deeper|deeper|
more details|more detail|details|in detail|what do you mean|meaning|clarify|simplify|simpler|
summarize|summarise|summary|tldr|tl dr|again|repeat|go ahead|proceed|yes continue|ok continue|
okay continue|please continue|continue please|more please
""".replace("\n", "").split("|"))

# First words that start a follow-up ("why does it ...", "explain the second part").
FOLLOWUP_STARTS = frozenset("continue elaborate expand explain why example examples more and also".split())
# Explicit continuation openers: a follow-up at any length ("continue with the part about errors").
CONTINUATION_STARTS = ("continue", "elaborate", "expand", "go on", "keep going", "carry on", "tell me more")
# Words that refer back to the previous answer.
BACK_REFS = frozenset("that this it those these them its above previous earlier last same".split())


def _words(message: str) -> List[str]:
    words = (w.strip(".-") for w in _WORD_RX.findall(message.lower().replace("'", "")))
    return [w for w in words if w]  # "Continue." -> "continue"; "os.path" stays one word


def _settings() -> Dict[str, int]:
    return app_config()["chat"]


def _classify(words: List[str], has_previous: bool) -> Kind:
    cfg = _settings()
    if not words:
        return "smalltalk"
    has_topic = any(w in TOPIC_WORDS for w in words)
    short = len(words) <= int(cfg["followup_max_words"])
    phrase = " ".join(words)
    if has_previous and any(phrase == c or phrase.startswith(c + " ") for c in CONTINUATION_STARTS):
        return "followup"  # explicit continuation word, any length
    if short and not has_topic and (phrase in FOLLOWUP_PHRASES or words[0] in FOLLOWUP_STARTS):
        # a follow-up phrase: a follow-up when there is something to follow, else small talk
        return "followup" if has_previous else "smalltalk"
    if has_topic:
        return "question"
    if len(words) <= int(cfg["smalltalk_max_words"]) and all(w in SMALLTALK_WORDS for w in words):
        return "smalltalk"
    if short and has_previous and any(w in BACK_REFS for w in words):
        return "followup"  # short and refers back ("how does that work")
    return "question"


def previous_question(history: Optional[List[Dict[str, str]]]) -> Optional[str]:
    """The last earlier user message that was a real question (follow-ups, small talk and questions
    answered as out of scope skipped: "continue" after "how to make halwa" continues the last real one)."""
    prev: Optional[str] = None
    before: Optional[str] = None  # prev before the last user message, restored if it was out of scope
    for turn in history or []:  # one forward pass, as the conversation happened
        if turn.get("role") == "user":
            before = prev
            if _classify(_words(turn.get("content") or ""), prev is not None) == "question":
                prev = turn.get("content") or ""
        elif turn.get("role") == "assistant" and turn.get("mode") == "out_of_scope":
            prev = before
    return prev


def classify(message: str, history: Optional[List[Dict[str, str]]] = None) -> Kind:
    """"smalltalk" | "followup" | "question" for one chat message, given the earlier messages."""
    return _classify(_words(message), previous_question(history) is not None)


def retrieval_query(message: str, history: Optional[List[Dict[str, str]]]) -> Optional[str]:
    """For a follow-up: the previous question + this message (what retrieval should look for)."""
    prev = previous_question(history)
    return None if prev is None else f"{prev}\n{message}"


def previous_answer(history: Optional[List[Dict[str, str]]]) -> Optional[str]:
    """The last model answer of the conversation (small talk, out-of-scope replies and errors skipped)."""
    for t in reversed(list(history or [])):
        if t.get("role") == "assistant" and t.get("mode") not in ("smalltalk", "out_of_scope") \
                and not (t.get("content") or "").startswith("[error]"):
            return t.get("content") or None
    return None


_PREV_ANSWER_CHARS = 2000


def followup_prompt(message: str, history: Optional[List[Dict[str, str]]]) -> str:
    """The question text the model gets for a follow-up (the stored message stays as typed).

    The previous answer is QUOTED here, marked as already shown, instead of being sent as an earlier
    assistant turn: with it as a turn, qwen2.5-coder:7b answered "continue" with that answer word for
    word even with new evidence (similarity 1.000); quoted, 0.178 with new citations (MEASURED 2026-12-06,
    docs/app_measurements/2026-12-06_offtopic_guard/followup_prompt_variants.json)."""
    prev = previous_question(history) or ""
    prev_answer = (previous_answer(history) or "")[:_PREV_ANSWER_CHARS]
    words = _words(message)
    if " ".join(words) in {"continue", "go on", "keep going", "carry on", "more", "next", "go ahead", "proceed",
                            "yes continue", "ok continue", "okay continue", "please continue", "continue please",
                            "more please", "and", "and then", "then"}:
        ask = ("Now continue with NEW information only from the CONTEXT: details, steps or code the previous "
               "answer did not cover. If the CONTEXT has nothing new, say in one sentence that the sources have "
               "nothing more.")
    else:
        ask = (f'The user now asks: "{message.strip()}". Answer that about the previous answer, from the CONTEXT; '
               "do not repeat the previous answer, add only what is new.")
    quoted = (f'PREVIOUS ANSWER (already shown to the user; do NOT repeat it or any of its sentences):\n"""\n'
              f'{prev_answer}\n"""\n') if prev_answer else ""
    return f'(Follow-up in this conversation. Earlier question: "{prev}".)\n{quoted}{ask}'


SMALLTALK_REPLY = """Hi! I'm the EIH assistant. I answer engineering questions from the EIH knowledge bundle and the indexed source code, with citations.

**What I cover:** Flask, FastAPI, Requests, pytest, Pylint, Sphinx, and EIH itself.

**Try asking:**
- How does Flask dispatch a request to a view function?
- How does Requests retry a failed connection, and where is the retry count configured?
- How are pytest fixtures discovered from conftest.py?

After an answer you can say "continue", "why?" or "example?" and I'll follow up on it."""


_THANKS = frozenset("thanks thank thx ty tysm thankyou thanku cheers appreciated appreciate".split())


def smalltalk_reply(message: str) -> str:
    """The fixed small-talk reply; thanks get "You're welcome!" instead of a greeting."""
    if any(w in _THANKS for w in _words(message)):
        return SMALLTALK_REPLY.replace("Hi! I'm the EIH assistant.", "You're welcome! I'm the EIH assistant.", 1)
    return SMALLTALK_REPLY


# --------------------------------------------------------------------------- scope guard

def scope_check(okf_top: Optional[float], code_top: Optional[float], okf_semantic: bool = True) -> Dict[str, object]:
    """Did retrieval find anything relevant? Decided on the top retrieval scores, before any model call.

    In scope when the top OKF seed score (semantic search over the bundle) >= app.chat.scope_okf_min_score
    OR the top code-evidence score (System B's fused hybrid score) >= app.chat.scope_code_min_score.
    A score that is unavailable (service down; lexical OKF search, whose scores are on another scale)
    does not count; when neither is available the question is treated as in scope (cannot tell).
    """
    cfg = _settings()
    okf_min, code_min = cfg.get("scope_okf_min_score"), cfg.get("scope_code_min_score")
    okf = okf_top if okf_semantic else None
    checks = []
    if okf is not None and okf_min is not None:
        checks.append(okf >= float(okf_min))
    if code_top is not None and code_min is not None:
        checks.append(code_top >= float(code_min))
    return {"in_scope": any(checks) if checks else True, "decided": bool(checks),
            "okf_top_score": okf_top, "okf_semantic": okf_semantic, "code_top_score": code_top,
            "okf_min_score": okf_min, "code_min_score": code_min}


SCOPE_EXAMPLES = ("How does Flask dispatch a request to a view function?",
                  "How are pytest fixtures discovered from conftest.py?",
                  "How does EIH decide when to escalate retrieval?")

OUT_OF_SCOPE_REPLY = ("I can only answer questions about the indexed code (Flask, FastAPI, Requests, pytest, Pylint, "
                      "Sphinx) and the EIH project. Try: " + " / ".join(f"“{q}”" for q in SCOPE_EXAMPLES))


# --------------------------------------------------------------------------- requests EIH cannot do

_FILE_NOUNS = (r"pdfs?|files?|documents?|docx|word (?:file|document)|pptx?|presentations?|slides?|"
               r"spreadsheets?|excel(?: sheet| file)?|csv|zip")
_UNSUPPORTED_RX = re.compile(
    r"\b(?:give|send|make|create|generate|export|produce|prepare|download|save)\s+(?:me\s+|us\s+)?"
    r"(?:(?:a|an|the|this|that|it|as|into|in)\s+)?(?:" + _FILE_NOUNS + r")\b"
    r"(?!\s*(?:upload|uploads|path|paths|name|names|system|handler|handlers|object|objects|descriptor|response))"
    r"|\b(?:as|in|into)\s+(?:a\s+)?pdf\b(?!\s*(?:builder|output|build))"
    r"|\b(?:send|write|draft)\s+(?:me\s+|them\s+|him\s+|her\s+)?(?:an?\s+)?e-?mail\b"
    r"|\be-?mail\s+(?:it|this|that|me|them)\b", re.I)

NO_FILES_NOTE = ("EIH only answers here in the chat: it can't create files (PDF, documents, slides) or send email. "
                 "You can copy or print this answer instead.")
NO_FILES_PROMPT = ("(The user also asked for a file or an email. EIH cannot create files or send email: answer only "
                   "the knowledge part of the request.)")
NO_SOURCES_NOTE = "No source found in the indexed code; this may be from the model's general knowledge."
REPEATED_NOTE = ("This mostly repeats the previous answer: the sources found may have nothing more on it. "
                 "Try a more specific question.")
# Follow-up vs previous answer (difflib ratio) at or above which the follow-up counts as a repeat. MEASURED
# 2026-12-06 (qwen2.5-coder:7b, "continue" after the Flask question): repeats 1.000 and 0.844, a real
# continuation 0.178 (docs/app_measurements/2026-12-06_offtopic_guard/).
REPEAT_MIN_SIMILARITY = 0.8


def unsupported_request(message: str) -> bool:
    """True when the message asks for something EIH cannot do: make a file (PDF, docx, slides) or send email.
    Not when the match sits in a question about code ("How does Sphinx produce pdf?", "how to make a pdf")."""
    text = message or ""
    for m in _UNSUPPORTED_RX.finditer(text):
        clause = re.split(r"[,.;!?]", text[: m.start()])[-1]
        if not _ASKS_ABOUT_RX.search(clause):
            return True
    return False


_ASKS_ABOUT_RX = re.compile(r"\b(?:how|does|do|did|where|which|why|when)\b", re.I)


def repeat_similarity(answer: str, previous: Optional[str]) -> Optional[float]:
    """How much of a follow-up answer is the previous answer again (0..1; None without a previous answer)."""
    if not previous or not answer:
        return None
    from difflib import SequenceMatcher
    return round(SequenceMatcher(None, previous, answer).ratio(), 3)


def notices(answer: Dict[str, object], unsupported: bool, previous: Optional[str] = None) -> List[Dict[str, str]]:
    """Notes shown under an answer: the request asked for a file / email, a follow-up repeats the previous
    answer, or no valid citation."""
    out: List[Dict[str, str]] = []
    if unsupported:
        out.append({"kind": "no_files", "text": NO_FILES_NOTE})
    if answer.get("mode") == "followup":
        sim = repeat_similarity(str(answer.get("answer") or ""), previous)
        if sim is not None:
            answer["repeat_similarity"] = sim
            if sim >= REPEAT_MIN_SIMILARITY:
                out.append({"kind": "repeated", "text": REPEATED_NOTE})
    if answer.get("mode") in ("question", "followup") and not answer.get("citations")             and not answer.get("insufficient_evidence"):
        out.append({"kind": "no_sources", "text": NO_SOURCES_NOTE})
    return out
