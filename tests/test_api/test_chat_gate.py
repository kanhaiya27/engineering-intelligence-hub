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
    assert "Continue your previous answer" in chat_gate.followup_prompt("continue", H)
    p = chat_gate.followup_prompt("why?", H)
    assert Q in p and '"why?"' in p


def test_history_window_keeps_the_last_six_messages():
    h = [{"role": "user" if i % 2 == 0 else "assistant", "content": str(i)} for i in range(10)]
    assert [m["content"] for m in chat_gate.history_window(h)] == ["4", "5", "6", "7", "8", "9"]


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
