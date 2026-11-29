"""OKF navigator rules (fake LLM: tests the walk, budgets, validation and fallback, not answer quality).

The fake provider's replies are scripted; nothing here is a result or evidence about any model.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, List, Union

import pytest

from generation.base import BaseLLMProvider, GenerationRequest, GenerationResponse
from knowledge.okf.agent import OKFAgent
from knowledge.okf.bundle import OKFBundle
from knowledge.okf.collaboration import KnowledgeWorkspace
from knowledge.okf.navigator import NavBudget, OKFNavigator

EXTERNAL = Path(__file__).parent / "fixtures" / "okf_external"

Reply = Union[str, Callable[[GenerationRequest], str]]


class FakeLLM(BaseLLMProvider):
    """Navigator rounds get `nav` replies in order; answer / gap calls get `answer` / no gaps."""

    def __init__(self, nav: List[Reply], answer: str = "ok"):
        self.nav, self.answer, self.requests = list(nav), answer, []

    @property
    def provider_name(self) -> str:
        return "fake"

    def is_available(self) -> bool:
        return True

    def list_available_models(self):
        return ["qwen2.5-coder:7b", "qwen2.5-coder:1.5b"]

    def generate(self, request: GenerationRequest) -> GenerationResponse:
        self.requests.append(request)
        sp = request.system_prompt or ""
        if sp.startswith("You navigate"):
            r = self.nav.pop(0) if self.nav else '{"open": [], "enough": true}'
            text = r(request) if callable(r) else r
        elif "knowledge_gaps" in sp:
            text = '{"knowledge_gaps": []}'
        else:
            text = self.answer
        return GenerationResponse(text=text, model_id=request.model_id, input_tokens=20, output_tokens=4,
                                  latency_ms=1.0, finish_reason="stop", extra={"model_digest": "fake-digest"})

    @property
    def nav_requests(self):
        return [r for r in self.requests if (r.system_prompt or "").startswith("You navigate")]


def _open(*ids, enough=False) -> str:
    return json.dumps({"open": list(ids), "enough": enough})


def _w(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def ws(tmp_path: Path) -> KnowledgeWorkspace:
    root = tmp_path / "b"
    _w(root / "index.md", "---\nokf_version: \"0.2\"\n---\n\n# Directories\n\n* [auth](auth/) - 2 concepts\n"
                          "* [ops](ops/) - 1 concept\n")
    _w(root / "auth" / "index.md", "# API Endpoint\n\n* [Login](login.md) - Session login.\n\n"
                                   "# Component\n\n* [Tokens](tokens.md) - JWT handling.\n")
    _w(root / "auth" / "login.md", "---\ntype: API Endpoint\ntitle: Login\ndescription: Session login.\n"
                                   "verified: [{by: 'human:ava', at: '2026-11-01'}]\n---\n\n"
                                   "Login issues [tokens](tokens.md).\n")
    _w(root / "auth" / "tokens.md", "---\ntype: Component\ntitle: Tokens\ndescription: JWT handling.\n---\n\n"
                                    "JWT, 15 min expiry. Keys: [signing keys](/security/keys.md).\n")
    _w(root / "security" / "keys.md", "---\ntype: Component\ntitle: Signing keys\nstatus: deprecated\n---\n\n"
                                      "Rotated monthly.\n")
    _w(root / "ops" / "deploy.md", "---\ntype: Playbook\ntitle: Deploy\nstale_after: '2020-01-01T00:00:00Z'\n---\n\nShip it.\n")
    _w(tmp_path / "secret.md", "---\ntype: Note\n---\n\nOUTSIDE THE BUNDLE\n")
    return KnowledgeWorkspace(OKFBundle(root), tmp_path / "state")


def _nav(ws, replies, **kw):
    llm = FakeLLM(replies)
    return OKFNavigator(ws, llm, "qwen2.5-coder:1.5b"), llm


def test_walks_index_then_concept_then_link(ws):
    nav, llm = _nav(ws, [_open("auth/"), _open("auth/login"), _open("auth/tokens"), _open(enough=True)])
    res = nav.navigate("Where are sessions created?", NavBudget(seed_k=0))
    assert res.mode == "navigated"
    assert res.concept_ids == ["auth/login", "auth/tokens"]
    by = {c.concept_id: c for c in res.concepts}
    assert (by["auth/login"].reason, by["auth/login"].depth, by["auth/login"].via) == ("index", 2, "auth/")
    assert (by["auth/tokens"].reason, by["auth/tokens"].depth) == ("link from auth/login", 3)
    walk = [(s.action, s.target) for s in res.steps if s.action != "search"]
    assert walk == [("index", ""), ("index", "auth/"), ("open", "auth/login"), ("link", "auth/tokens")]
    # round 2 offered the auth index; round 3 offered login's link
    assert "- auth/login [CONCEPT] Login" in llm.nav_requests[1].prompt
    assert "(linked from auth/login)" in llm.nav_requests[2].prompt
    assert res.stopped == "max_depth" and len(res.calls) == 3
    assert res.input_tokens == 60 and res.output_tokens == 12 and res.model_digest == "fake-digest"
    assert all(c.ms >= 0 for c in res.calls)


def test_brief_carries_trust_status_staleness_and_instructions(ws):
    nav, _ = _nav(ws, [_open("auth/", "ops/"), _open("auth/login", "ops/deploy"), _open("auth/tokens"),
                       _open("security/keys")])
    res = nav.navigate("deploy login", NavBudget(seed_k=0, max_depth=4))
    assert set(res.concept_ids) == {"auth/login", "ops/deploy", "auth/tokens", "security/keys"}
    b = res.brief
    assert b.startswith("KNOWLEDGE BRIEF (OKF navigation")
    assert "Authoritative (human-reviewed, current): [okf:auth/login]" in b
    assert "DEPRECATED, do not rely on them as current: [okf:security/keys]" in b
    assert "STALE (past stale_after), may be outdated: [okf:ops/deploy]" in b
    assert "### [okf:auth/tokens] Tokens (Component; unverified, status=" in b
    assert "via link from auth/login" in b


def test_enough_stops_early_and_search_seeds_are_kept(ws):
    nav, llm = _nav(ws, [_open(enough=True)])
    res = nav.navigate("deploy playbook", NavBudget(seed_k=1))
    assert len(llm.nav_requests) == 1 and res.stopped == "enough"
    # the first round also offers the search hits, so a wrong index choice can't strand the walk
    assert "- ops/deploy [CONCEPT] Deploy" in llm.nav_requests[0].prompt
    assert "(search hit)" in llm.nav_requests[0].prompt
    assert res.concept_ids == ["ops/deploy"]
    assert res.concepts[0].reason == "search" and res.concepts[0].depth == 0


def test_seed_chosen_by_navigation_keeps_both_reasons(ws):
    nav, _ = _nav(ws, [_open("ops/"), _open("ops/deploy", enough=True)])
    res = nav.navigate("deploy playbook", NavBudget(seed_k=1))
    assert res.concepts[0].concept_id == "ops/deploy"
    assert res.concepts[0].reasons == ["index", "search"]


def test_respects_depth_and_concept_budgets(ws):
    nav, llm = _nav(ws, [_open("auth/"), _open("auth/login")])
    res = nav.navigate("login", NavBudget(max_depth=1, seed_k=0))
    assert len(llm.nav_requests) == 1 and res.concept_ids == [] and res.stopped == "max_depth"

    nav, llm = _nav(ws, [_open("auth/"), _open("auth/login", "auth/tokens"), _open("security/keys")])
    res = nav.navigate("login", NavBudget(max_concepts=1, seed_k=0))
    assert res.concept_ids == ["auth/login"]
    assert {"id": "auth/tokens", "step": "2", "reason": "concept budget reached"} in res.rejected
    assert res.stopped == "max_concepts" and len(llm.nav_requests) == 2

    nav, _ = _nav(ws, [_open("auth/"), _open("auth/login", "auth/tokens")])
    res = nav.navigate("jwt tokens", NavBudget(max_concepts=2, seed_k=1))
    assert len(res.concept_ids) == 2  # navigation + reserved seed never exceed the budget


def test_rejects_ids_outside_the_bundle_and_traversal(ws):
    bad = ["../secret", "../../etc/passwd", "auth/../../secret", "auth/nope", "security/keys", "C:\\x",
           "security/index", 7, "ops/"]
    nav, _ = _nav(ws, [_open(*bad), _open(enough=True)])
    res = nav.navigate("login", NavBudget(seed_k=0, max_open=20))
    reasons = {r["id"]: r["reason"] for r in res.rejected}
    assert reasons["../secret"] == reasons["../../etc/passwd"] == reasons["auth/../../secret"] == "path traversal refused"
    assert reasons["auth/nope"] == "not a concept in this bundle"
    assert reasons["security/keys"] == "concept not among the offered options"  # exists, but only reachable by link
    assert reasons["C:\\x"] == "path traversal refused"
    assert reasons["7"] == "not a string id"
    assert reasons["security/index"] == "directory not among the offered options"
    assert "OUTSIDE THE BUNDLE" not in res.brief
    assert all(cid in ws.bundle.concepts for cid in res.concept_ids)
    assert ("index", "ops/") in [(s.action, s.target) for s in res.steps]  # the valid pick still opened


def test_falls_back_on_invalid_json_twice_and_says_so(ws):
    nav, llm = _nav(ws, ["I think you should open auth", "```json\n{open: auth}\n```"])
    res = nav.navigate("login tokens", NavBudget())
    assert res.mode == "fallback" and res.stopped == "fallback"
    assert "invalid navigator reply" in res.fallback_reason and "twice" in res.fallback_reason
    assert [c.ok for c in res.calls] == [False, False] and len(llm.nav_requests) == 2
    assert res.concept_ids  # search results, not nothing
    assert all(c.reason == "search" for c in res.concepts)
    assert "Navigation failed" in res.brief


def test_one_bad_reply_is_retried(ws):
    nav, _ = _nav(ws, ["sorry", _open("auth/"), _open("auth/login", enough=True)])
    res = nav.navigate("login", NavBudget(seed_k=0))
    assert res.mode == "navigated" and res.concept_ids == ["auth/login"]
    assert [c.ok for c in res.calls] == [False, True, True]


def test_falls_back_when_the_model_call_fails(ws):
    class Boom(FakeLLM):
        def generate(self, request):
            if (request.system_prompt or "").startswith("You navigate"):
                raise ConnectionError("model 'qwen2.5-coder:1.5b' not found")
            return super().generate(request)

    res = OKFNavigator(ws, Boom([]), "qwen2.5-coder:1.5b").navigate("login", NavBudget())
    assert res.mode == "fallback" and "not found" in res.fallback_reason
    assert [c.error[:11] for c in res.calls] == ["call failed", "call failed"]


def test_directory_without_index_is_listed_from_files(ws):
    nav, llm = _nav(ws, [_open("ops/"), _open("ops/deploy", enough=True)])
    res = nav.navigate("deploy", NavBudget(seed_k=0))
    assert res.concept_ids == ["ops/deploy"]
    assert "- ops/deploy [CONCEPT] Deploy" in llm.nav_requests[1].prompt


def _keyword_picker(*words):
    """Opens the first offered id containing each keyword in turn (a scripted stand-in for a model)."""
    order = list(words)

    def pick(req: GenerationRequest) -> str:
        offered = [ln[2:].split(" ", 1)[0] for ln in req.prompt.split("OPTIONS:\n", 1)[1].splitlines()
                   if ln.startswith("- ")]
        while order:
            w = order.pop(0)
            hits = [o for o in offered if w in o]
            if hits:
                return _open(hits[0])
        return _open(enough=True)
    return pick


@pytest.mark.parametrize("bundle,question,words,expected", [
    ("acme_retail", "How is gross margin computed?", ["metrics/", "gross-margin", "legacy"],
     ["metrics/gross-margin", "metrics/gross-margin-legacy"]),
    ("crypto_bitcoin", "What columns does the blocks table have?", ["tables/", "blocks"], ["tables/blocks"]),
])
def test_works_on_googles_sample_bundles(tmp_path, bundle, question, words, expected):
    ws = KnowledgeWorkspace(OKFBundle(EXTERNAL / bundle), tmp_path / "state")
    picker = _keyword_picker(*words)
    nav = OKFNavigator(ws, FakeLLM([picker] * 4), "qwen2.5-coder:1.5b")
    res = nav.navigate(question, NavBudget(seed_k=0))
    assert res.mode == "navigated"
    assert res.concept_ids[: len(expected)] == expected
    assert (res.steps[0].action, res.steps[0].target) == ("index", "")
    if bundle == "acme_retail":
        assert "DEPRECATED" in res.brief and "[okf:metrics/gross-margin-legacy]" in res.brief


# ------------------------------------------------------------------ agent integration

def test_agent_uses_the_brief_and_citations_outside_it_are_invalid(ws):
    answer = "Login issues tokens [okf:auth/login]. Keys rotate [okf:security/keys]."
    llm = FakeLLM([_open("auth/"), _open("auth/login", enough=True)], answer=answer)
    agent = OKFAgent(ws, llm, "qwen2.5-coder:7b", navigator=OKFNavigator(ws, llm, "qwen2.5-coder:1.5b"),
                     nav_budget=NavBudget(seed_k=0))
    res = agent.answer("How does login work?", propose=False)
    assert res.citations == ["okf:auth/login"]
    assert res.invalid_citations == ["okf:security/keys"]  # in the bundle, but not in the brief
    assert [c.concept_id for c in res.concepts] == ["auth/login"]
    assert res.retrieval_mode.startswith("navigated")
    assert res.okf_navigation["concept_ids"] == ["auth/login"]
    assert res.to_dict()["okf_navigation"]["tokens"] == {"input": 40, "output": 8}
    gen = [r for r in llm.requests if r.model_id == "qwen2.5-coder:7b"][0]
    assert gen.messages[-1]["content"].startswith("CONTEXT:\n\nKNOWLEDGE BRIEF")


def test_agent_fallback_is_exactly_discover(ws):
    llm = FakeLLM(["nope", "still nope"])
    agent = OKFAgent(ws, llm, "qwen2.5-coder:7b", navigator=OKFNavigator(ws, llm, "qwen2.5-coder:1.5b"))
    prep = agent.prepare("login", k=1)
    expected, mode = agent.discover("login", k=1)
    assert [(c.concept_id, c.reason) for c in prep["concepts"]] == [(c.concept_id, c.reason) for c in expected]
    assert prep["mode"].startswith(f"fallback: {mode}") and prep["navigation"]["mode"] == "fallback"


def test_agent_without_navigator_is_unchanged(ws):
    llm = FakeLLM([])
    agent = OKFAgent(ws, llm, "qwen2.5-coder:7b")
    prep = agent.prepare("login", k=1)
    assert prep["navigation"] is None and not llm.nav_requests
    assert prep["request"].messages[-1]["content"].startswith("CONTEXT:\n\n### [okf:auth/login]")


def test_stream_emits_navigation_before_context(ws):
    llm = FakeLLM([_open("auth/"), _open("auth/login", enough=True)])
    agent = OKFAgent(ws, llm, "qwen2.5-coder:7b", navigator=OKFNavigator(ws, llm, "qwen2.5-coder:1.5b"))
    kinds = [k for k, _ in agent.answer_stream("login", propose=False)]
    assert kinds[:2] == ["navigation", "context"] and kinds[-1] == "answer"


def test_navigator_model_defaults_to_the_small_tier():
    from core.config import settings
    from core.inference import inference_config

    assert settings.okf.navigator_model == inference_config().routing_ladder["small"]


def test_search_hit_opened_by_the_model_lists_search_once(ws):
    nav, _ = _nav(ws, [_open("ops/deploy", enough=True)])
    res = nav.navigate("deploy playbook", NavBudget(seed_k=1))
    assert res.concepts[0].concept_id == "ops/deploy"
    assert res.concepts[0].reasons == ["search"] and res.concepts[0].depth == 1


def test_enough_is_ignored_in_a_round_that_opens_a_directory(ws):
    nav, llm = _nav(ws, [_open("auth/", enough=True), _open("auth/login", enough=True)])
    res = nav.navigate("login", NavBudget(seed_k=0))
    assert len(llm.nav_requests) == 2 and res.stopped == "enough"
    assert res.concept_ids == ["auth/login"]
