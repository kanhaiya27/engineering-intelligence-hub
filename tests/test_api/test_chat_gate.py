"""Chat gate (application only, never used by Systems A-E): small talk / follow-up / question."""

from __future__ import annotations

import pytest

from apps.api import chat_gate
from apps.api.chat_gate import classify

Q = "How does Flask dispatch a request to a view function?"
H = [{"role": "user", "content": Q}, {"role": "assistant", "content": "Flask uses dispatch_request [code:1]."}]


@pytest.mark.parametrize("msg", ["hi", "hi bro", "Hello!", "hey there", "thanks", "Thank you so much!", "ok",
                                 "how are you?", "good morning", "bye"])
def test_greetings_and_thanks_are_smalltalk(msg):
    assert classify(msg) == "smalltalk"
    assert classify(msg, H) == "smalltalk"


@pytest.mark.parametrize("msg", ["hi, how does flask routing work?", "hello pytest", "hey, what is EIH?",
                                 "thanks, now how do fixtures work", "hi bro, sphinx?", Q,
                                 "What is LLD?", "so tell me everything about sdlc"])
def test_anything_with_a_library_or_code_word_or_a_real_ask_is_a_question(msg):
    assert classify(msg) == "question"
    assert classify(msg, H) == "question"


@pytest.mark.parametrize("msg", ["continue", "Continue.", "go on", "more", "tell me more", "explain that", "why?",
                                 "example?", "give me an example", "elaborate", "how does that work",
                                 "why is it like that"])
def test_followups_need_an_earlier_question(msg):
    assert classify(msg, H) == "followup"
    assert classify(msg) != "followup"  # nothing to follow: never retrieves for the word "continue"


def test_followup_phrase_without_history_is_answered_as_smalltalk():
    assert classify("continue") == "smalltalk"
    assert classify("continue", [{"role": "user", "content": "hi bro"}, {"role": "assistant", "content": "Hi!"}]) \
        == "smalltalk"


def test_long_messages_are_never_smalltalk_or_followups():
    assert classify("hi " * 20) == "question"
    assert classify("why " + "word " * 12, H) == "question"


def test_previous_question_skips_followups_and_smalltalk():
    h = H + [{"role": "user", "content": "continue"}, {"role": "assistant", "content": "more"},
             {"role": "user", "content": "thanks"}, {"role": "assistant", "content": "Hi!"},
             {"role": "user", "content": "why?"}, {"role": "assistant", "content": "because"}]
    assert chat_gate.previous_question(h) == Q
    assert classify("continue", h) == "followup"
    assert chat_gate.retrieval_query("continue", h) == f"{Q}\ncontinue"
    assert chat_gate.retrieval_query("continue", []) is None


def test_long_runs_of_followups_stay_fast():
    h = H + [{"role": r, "content": "continue" if r == "user" else "x"} for _ in range(200) for r in ("user", "assistant")]
    assert chat_gate.previous_question(h) == Q


def test_followup_prompt_continues_or_answers_about_the_previous_answer():
    assert "continue with NEW information only" in chat_gate.followup_prompt("continue", H)
    p = chat_gate.followup_prompt("why?", H)
    assert Q in p and '"why?"' in p


def test_followup_prompt_quotes_the_previous_answer_as_already_shown():
    p = chat_gate.followup_prompt("continue", H)
    assert 'PREVIOUS ANSWER (already shown to the user; do NOT repeat it' in p and H[1]["content"] in p
    assert "NEW information only" in p
    assert chat_gate.previous_answer(H + OOS) == H[1]["content"]  # the out-of-scope reply is not "the answer"
    assert chat_gate.previous_answer([{"role": "assistant", "content": "[error] boom"}]) is None


def test_smalltalk_reply_lists_coverage_and_three_examples():
    r = chat_gate.SMALLTALK_REPLY
    for lib in ("Flask", "FastAPI", "Requests", "pytest", "Pylint", "Sphinx", "EIH"):
        assert lib in r
    assert r.count("\n- ") == 3


def test_app_config_section_is_read_and_research_loader_ignores_it():
    from core.inference import app_config, load_inference_config
    assert app_config()["chat"]["history_turns"] == 6
    assert not hasattr(load_inference_config(), "app")


def test_thanks_get_a_welcome_not_a_greeting():
    assert chat_gate.smalltalk_reply("thanks!").startswith("You're welcome!")
    assert chat_gate.smalltalk_reply("hi bro").startswith("Hi!")
    assert "Sphinx" in chat_gate.smalltalk_reply("thank you")


def test_app_chat_defaults_missing_keys_keep_the_old_behaviour(tmp_path):
    from core.inference import load_app_config
    p = tmp_path / "inference.yaml"
    p.write_text("provider: ollama\n", encoding="utf-8")
    chat = load_app_config(p)["chat"]
    assert (chat["chat_model"], chat["navigate"], chat["navigator_model"], chat["propose_updates"], chat["k"],
            chat["code_k"], chat["keep_alive"], chat["warm_model_on_start"]) == (None, True, None, True, 5, 4, None,
                                                                                False)
    p.write_text("app:\n  chat:\n    navigate: false\n    k: 3\n", encoding="utf-8")
    chat = load_app_config(p)["chat"]
    assert chat["navigate"] is False and chat["k"] == 3 and chat["code_k"] == 4


def test_live_app_chat_section_and_research_fields_untouched():
    from core.inference import load_app_config, load_inference_config
    chat = load_app_config()["chat"]
    assert chat["chat_model"] == "qwen2.5-coder:7b" and chat["propose_updates"] is False
    assert (chat["k"], chat["code_k"], chat["keep_alive"], chat["warm_model_on_start"]) == (5, 4, "60m", True)
    research = load_inference_config()
    assert research.keep_alive == "30m" and research.fixed_model == "qwen2.5-coder:7b"
    assert research.routing_ladder["small"] == "qwen2.5-coder:1.5b"


def test_prefer_ipv4_localhost_reorders_only_localhost(monkeypatch):
    import socket

    from apps.api import net
    v6 = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", 80, 0, 0))
    v4 = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 80))
    other = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::2", 80, 0, 0))
    monkeypatch.setattr(net, "_ORIGINAL", lambda host, *a, **k: [v6, v4] if host == "localhost" else [other, v4])
    monkeypatch.setattr(socket, "getaddrinfo", net._ORIGINAL)
    assert net.prefer_ipv4_localhost() and net.prefer_ipv4_localhost()  # idempotent
    assert socket.getaddrinfo("localhost", 80) == [v4, v6]  # IPv4 first, nothing dropped
    assert socket.getaddrinfo("example.org", 80) == [other, v4]  # other hosts unchanged


# --- repeated-answer bug + off-topic guard (2026-12-06, feat/app-offtopic-guard) ---

BUG_MSG = "what if  i want to understand the whole sdlc process give me a pdf"  # exact text of the bug report


def test_the_bug_message_is_a_new_question_not_a_followup():
    assert classify(BUG_MSG, H) == "question"
    assert chat_gate.retrieval_query(BUG_MSG, H) == f"{Q}\n{BUG_MSG}"  # only used for follow-ups
    assert classify("what if i want to understand the whole thing", H) == "question"


def test_followups_are_short_or_start_with_a_continuation_word():
    from core.inference import app_config
    assert app_config()["chat"]["followup_max_words"] == 6
    assert classify("why is that so slow here", H) == "followup"  # 6 words, refers back
    assert classify("why is that so slow for apps", H) == "question"  # 7 words: its own question
    assert classify("continue with the part about how errors are handled there", H) == "followup"
    assert classify("elaborate on the second point you made about views", H) == "followup"
    assert classify("continue with the part about errors") != "followup"  # nothing to follow


def test_followup_prompts_say_do_not_repeat():
    for msg in ("continue", "why?", "explain that"):
        assert "not repeat" in chat_gate.followup_prompt(msg, H).lower()


OOS = [{"role": "user", "content": "how to make gajar ka halwa"},
       {"role": "assistant", "content": "I can only answer ...", "mode": "out_of_scope"}]


def test_previous_question_and_history_skip_out_of_scope_turns():
    h = H + OOS
    assert chat_gate.previous_question(h) == Q
    assert classify("continue", h) == "followup"
    assert chat_gate.retrieval_query("continue", h) == f"{Q}\ncontinue"
    assert chat_gate.previous_question(OOS) is None and classify("continue", OOS) == "smalltalk"


@pytest.mark.parametrize("msg", [BUG_MSG, "make a file", "send email to my boss", "send me an email",
                                 "export it as a pdf", "can you email me this", "explain flask routing and give me a pdf"])
def test_requests_eih_cannot_do_are_recognised(msg):
    assert chat_gate.unsupported_request(msg)


@pytest.mark.parametrize("msg", [Q, "How does Sphinx build PDF output?", "How does Sphinx latex builder produce pdf?",
                                 "how to make a pdf with sphinx", "How do I make a file upload endpoint in FastAPI?",
                                 "how does requests send a file", "give me an example", "continue"])
def test_questions_about_files_in_code_are_not_requests(msg):
    assert not chat_gate.unsupported_request(msg)


def test_scope_check_uses_the_configured_thresholds(monkeypatch):
    cfg = {"scope_okf_min_score": 0.64, "scope_code_min_score": 0.65}
    monkeypatch.setattr(chat_gate, "_settings", lambda: cfg)
    sc = chat_gate.scope_check
    assert sc(0.79, 0.87)["in_scope"] and sc(0.72, 0.50)["in_scope"] and sc(0.50, 0.70)["in_scope"]
    out = sc(0.57, 0.44)  # "how to make gajar ka halwa": MEASURED scores, 2026-12-06
    assert not out["in_scope"] and out["decided"] and out["okf_min_score"] == 0.64
    assert not sc(0.63, 0.50)["in_scope"]  # just below both
    assert sc(None, None)["in_scope"] and not sc(None, None)["decided"]  # cannot tell -> in scope
    assert not sc(0.90, 0.40, okf_semantic=False)["in_scope"]  # lexical scores are another scale: ignored
    assert sc(0.90, None, okf_semantic=False) == {**sc(0.90, None, okf_semantic=False), "in_scope": True,
                                                  "decided": False}


def test_live_scope_thresholds_and_guard_off_by_default(tmp_path):
    from core.inference import load_app_config
    chat = load_app_config()["chat"]
    assert (chat["scope_guard"], chat["scope_okf_min_score"], chat["scope_code_min_score"]) == (True, 0.64, 0.65)
    p = tmp_path / "inference.yaml"
    p.write_text("provider: ollama\n", encoding="utf-8")
    old = load_app_config(p)["chat"]
    assert (old["scope_guard"], old["followup_max_words"]) == (False, 8)  # missing keys = old behaviour


def test_notices_for_file_requests_and_answers_without_sources():
    n = chat_gate.notices
    assert n({"mode": "question", "citations": ["code:1"]}, False) == []
    assert [x["kind"] for x in n({"mode": "question", "citations": []}, False)] == ["no_sources"]
    assert n({"mode": "followup", "citations": []}, False)[0]["text"] == chat_gate.NO_SOURCES_NOTE
    assert n({"mode": "question", "citations": [], "insufficient_evidence": True}, False) == []
    assert n({"mode": "smalltalk", "citations": []}, False) == []
    assert [x["kind"] for x in n({"mode": "out_of_scope", "citations": []}, True)] == ["no_files"]
    assert "can't create files" in chat_gate.NO_FILES_NOTE
    assert chat_gate.OUT_OF_SCOPE_REPLY.startswith(
        "I can only answer questions about the indexed code (Flask, FastAPI, Requests, pytest, Pylint, Sphinx) "
        "and the EIH project. Try: ")


def test_a_followup_that_repeats_the_previous_answer_gets_a_notice():
    first = ("Flask uses URL patterns to match incoming requests to the appropriate view function [code:2]. When a "
             "request is received, Flask invokes the `dispatch_request` method of the corresponding view class [code:1].")
    again = first.replace("Flask uses URL patterns to match", "Flask dispatches a request by matching")
    fresh = "Flask runs before_request functions, the view, then after_request functions [code:3]."
    ans = {"mode": "followup", "answer": again, "citations": ["code:1"]}
    assert [n["kind"] for n in chat_gate.notices(ans, False, first)] == ["repeated"] and ans["repeat_similarity"] >= 0.8
    ans = {"mode": "followup", "answer": fresh, "citations": ["code:3"]}
    assert chat_gate.notices(ans, False, first) == [] and ans["repeat_similarity"] < 0.8
    assert chat_gate.notices({"mode": "question", "answer": first, "citations": ["code:1"]}, False, first) == []
