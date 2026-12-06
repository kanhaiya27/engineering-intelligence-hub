"""
Chat gate for the EIH application: decides, before any retrieval or model call, whether a
chat message is small talk, a follow-up of the conversation, or a new question.

Application only, never used by Systems A-E (the research harness never calls it).

Rules (word lists + length, no LLM, deterministic):

* A message that names a library, EIH, or a code word (function, route, error, ...) is never
  small talk.
* **followup**: the conversation already has a question, and the message is short and is a
  follow-up phrase ("continue", "go on", "more", "why?", "example?", "explain that", ...) or
  refers back to the last answer ("how does that work", "why is it slow").
* **smalltalk**: short, and every word is a greeting / thanks / chit-chat word ("hi bro",
  "thanks!", "how are you"). A follow-up phrase with nothing to follow ("continue" as the
  first message) is also answered as small talk instead of searching for the word.
* everything else is a **question**.

Small talk gets an instant fixed reply (no retrieval, no model: 0 tokens). A follow-up is
answered with the conversation: retrieval uses the previous question plus this message, and
the model sees the last turns and is asked to continue / expand its previous answer.
"""

from __future__ import annotations

import re
from typing import Dict, List, Literal, Optional

from core.inference import app_config

Kind = Literal["smalltalk", "followup", "question"]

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


def _user_messages(history: Optional[List[Dict[str, str]]]) -> List[str]:
    return [t.get("content") or "" for t in (history or []) if t.get("role") == "user"]


def previous_question(history: Optional[List[Dict[str, str]]]) -> Optional[str]:
    """The last earlier user message that was a real question (follow-ups and small talk skipped)."""
    prev: Optional[str] = None
    for msg in _user_messages(history):  # one forward pass, as the conversation happened
        if _classify(_words(msg), prev is not None) == "question":
            prev = msg
    return prev


def classify(message: str, history: Optional[List[Dict[str, str]]] = None) -> Kind:
    """"smalltalk" | "followup" | "question" for one chat message, given the earlier messages."""
    return _classify(_words(message), previous_question(history) is not None)


def retrieval_query(message: str, history: Optional[List[Dict[str, str]]]) -> Optional[str]:
    """For a follow-up: the previous question + this message (what retrieval should look for)."""
    prev = previous_question(history)
    return None if prev is None else f"{prev}\n{message}"


def followup_prompt(message: str, history: Optional[List[Dict[str, str]]]) -> str:
    """The question text the model gets for a follow-up (the stored message stays as typed)."""
    prev = previous_question(history) or ""
    words = _words(message)
    if " ".join(words) in {"continue", "go on", "keep going", "carry on", "more", "next", "go ahead", "proceed",
                            "yes continue", "ok continue", "okay continue", "please continue", "continue please",
                            "more please", "and", "and then", "then"}:
        ask = "Continue your previous answer from where it stopped; do not repeat what you already said."
    else:
        ask = f'The user now asks: "{message.strip()}". Answer that about the previous answer.'
    return f'(Follow-up in this conversation. Earlier question: "{prev}".) {ask}'


def history_window(history: Optional[List[Dict[str, str]]]) -> List[Dict[str, str]]:
    """The last N messages (N = app.chat.history_turns) that a follow-up is answered with."""
    n = int(_settings()["history_turns"])
    return list(history or [])[-n:] if n > 0 else []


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
