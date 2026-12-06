"""
The EIH knowledge agent: answers from an OKF bundle (plus optional code evidence) and
proposes knowledge updates for a human to review.

Flow (human -> interface -> OKF bundle -> agent -> OKF proposals -> human):

1. **Discover**: with a navigator (``knowledge/okf/navigator.py``, the chat default), walk the
   bundle index.md -> concept -> link and hand over a knowledge brief; otherwise (or when
   navigation fails, reported as ``fallback``) semantic search over the bundle's Qdrant
   projection (lexical search over the files when the vector index is unavailable, reported as
   such, never hidden).
2. **Follow links**: add concepts linked to/from the top hits (OKF §6), labelled with the
   concept they were reached from.
3. **Ground**: concepts go into the prompt with their trust tier, lifecycle status and
   staleness (§5), so the model and the reader both see how far each can be trusted.
   Optional code evidence (the hybrid retriever over the indexed corpus) is added as
   ``[code:n]`` blocks.
4. **Answer with citations**: the model must cite ``[okf:<concept id>]`` / ``[code:<n>]``;
   citations to anything not in the context are reported as invalid, not silently kept.
5. **Gaps**: the model lists missing, outdated or conflicting knowledge as structured
   proposals; each valid one is filed through ``KnowledgeWorkspace.propose`` and waits for a
   human. Nothing the agent writes reaches the bundle without approval.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.logging import get_logger
from generation.base import BaseLLMProvider, GenerationRequest
from knowledge.okf.bundle import OKFPathError, validate_concept_id
from knowledge.okf.collaboration import CollaborationError, KnowledgeWorkspace

logger = get_logger(__name__)

INSUFFICIENT = "INSUFFICIENT EVIDENCE"
_CITE_RX = re.compile(r"\[(okf|code):([^\]\s]+)\]")
_GAPS_RX = re.compile(r"```(?:json)?\s*(\{\s*\"knowledge_gaps\".*?\})\s*```", re.S)

SYSTEM_PROMPT = """You are the EIH knowledge agent for software engineers.
Answer ONLY from the CONTEXT blocks. Every factual sentence must cite its source as
[okf:<concept id>] or [code:<n>] exactly as written in the block header.
Prefer human-reviewed knowledge; say so when you rely on unverified, draft, deprecated or stale concepts.
If the context does not contain the answer, write exactly: INSUFFICIENT EVIDENCE, then say what is missing.
Never invent concept ids, file paths, APIs or numbers."""

# Repeated right after the question: small local models follow format rules far more
# reliably when they are the last thing they read (observed with qwen2.5-coder:7b on
# 2026-11-23: with the rules only in the system prompt the answer had no citations).
ANSWER_FORMAT = """ANSWER FORMAT (required): answer in a few sentences and end EVERY sentence that states a fact
with its source tag copied from a block header, e.g. "Flask stores URL rules in a Werkzeug Map [code:2]."
or "The module defines View [okf:code/flask/src/flask/views.py]."."""

# A second, focused call: with gaps requested in the same call the 7B answered and
# stopped (2 of 2 live questions, 2026-11-23); one job per call is more reliable.
GAPS_PROMPT = """You maintain an engineering knowledge base made of OKF concept documents.
Given the CONTEXT (existing concepts [okf:...] and code evidence [code:n]), the QUESTION and the ANSWER,
list knowledge the base is MISSING or that is WRONG/OUTDATED, but only facts that the [code:n] evidence shows.
Output ONLY one fenced json block, nothing else:
```json
{"knowledge_gaps": [
  {"kind": "create" | "update",
   "concept_id": "<new: folder/name-with-dashes; update: an id exactly as in an [okf:...] header>",
   "type": "<e.g. How-To, Component, Configuration, Explanation>", "title": "...", "description": "<one sentence>",
   "body": "<markdown; cite evidence as [code:<n>]>",
   "rationale": "<why the knowledge base needs this>",
   "conflicts_with": ["<concept ids this contradicts>"]}
]}
```
Use {"knowledge_gaps": []} when nothing is missing."""


def search_hits(workspace, vector_index, question: str, k: int) -> Tuple[List[Tuple[str, Optional[float]]], str]:
    """Top-k concept ids for a question: semantic (Qdrant) or lexical, and which was used.

    Lexical search is used when there is no vector index or it fails; the mode says so.
    Only ids that exist in the bundle are returned.
    """
    bundle, mode, hits = workspace.bundle, "semantic", []
    if vector_index is not None:
        try:
            for h in vector_index.search(question, bundle=workspace.name, limit=k * 3):
                if h["concept_id"] not in [x[0] for x in hits] and bundle.get(h["concept_id"]):
                    hits.append((h["concept_id"], h.get("score")))
        except Exception as exc:  # noqa: BLE001 - degrade visibly
            logger.warning(f"OKF vector search failed, using lexical search: {exc}")
            mode, hits = "lexical (vector index unavailable)", []
    else:
        mode = "lexical"
    if not hits:
        hits = [(c.id, s) for c, s in bundle.search(question, limit=k)]
    return hits[:k], mode


@dataclass
class ContextConcept:
    concept_id: str
    title: str
    type: str
    trust_tier: str
    status: str
    stale: bool
    reason: str  # "search" | "link from <id>"
    score: Optional[float] = None
    content_hash: str = ""


@dataclass
class AgentAnswer:
    question: str
    answer: str
    insufficient_evidence: bool
    citations: List[str]
    invalid_citations: List[str]
    concepts: List[ContextConcept]
    code_evidence: List[Dict[str, Any]]
    proposals: List[Dict[str, Any]]
    rejected_proposals: List[Dict[str, Any]]
    retrieval_mode: str
    model_id: str
    input_tokens: int = 0
    output_tokens: int = 0
    generation_extra: Dict[str, Any] = field(default_factory=dict)  # provider-measured energy etc.
    latency_ms: float = 0.0
    stage_ms: Dict[str, float] = field(default_factory=dict)
    okf_navigation: Optional[Dict[str, Any]] = None  # navigator path, None when not navigated

    def to_dict(self) -> Dict[str, Any]:
        d = dict(self.__dict__)
        d["concepts"] = [c.__dict__ for c in self.concepts]
        return d


class OKFAgent:
    def __init__(
        self,
        workspace: KnowledgeWorkspace,
        llm: BaseLLMProvider,
        model_id: str,
        vector_index=None,
        code_evidence: Optional[Callable[[str, int], List[Dict[str, Any]]]] = None,
        max_concept_chars: int = 2500,
        max_output_tokens: int = 1024,
        navigator=None,
        nav_budget=None,
    ):
        """`navigator`: an `OKFNavigator` that chooses the concepts (None = search + 1 link hop)."""
        self.ws = workspace
        self.navigator = navigator
        self.nav_budget = nav_budget
        self.llm = llm
        self.model_id = model_id
        self.vector_index = vector_index
        self.code_evidence = code_evidence
        self.max_concept_chars = max_concept_chars
        self.max_output_tokens = max_output_tokens

    @property
    def actor(self) -> str:
        from core.config import settings
        safe = re.sub(r"[^A-Za-z0-9_.\-]", "-", self.model_id)
        return f"{settings.okf.agent_actor_prefix}/{safe}"

    # ------------------------------------------------------------------ retrieval

    def discover(self, question: str, k: int = 5, hops: int = 1, max_linked: int = 4):
        bundle = self.ws.bundle
        hits, mode = search_hits(self.ws, self.vector_index, question, k)
        out = [self._ctx(cid, "search", score) for cid, score in hits]
        seen = {c.concept_id for c in out}
        linked = []
        for c in list(out):
            for n in bundle.neighbours(c.concept_id, hops=hops):
                if n not in seen and len(linked) < max_linked:
                    seen.add(n)
                    linked.append(self._ctx(n, f"link from {c.concept_id}", None))
        return out + linked, mode

    def _ctx(self, cid: str, reason: str, score: Optional[float]) -> ContextConcept:
        c = self.ws.bundle.get(cid)
        return ContextConcept(cid, c.title, c.doc.type, c.doc.trust_tier, c.doc.status, c.doc.is_stale(),
                              reason, score, c.doc.content_hash())

    def _context_text(self, concepts: List[ContextConcept], code: List[Dict[str, Any]],
                      brief: Optional[str] = None) -> str:
        blocks = [brief] if brief else []
        for cc in ([] if brief else concepts):
            c = self.ws.bundle.get(cc.concept_id)
            body = c.doc.body
            if len(body) > self.max_concept_chars:
                body = body[: self.max_concept_chars] + "\n[... truncated]"
            flags = [cc.trust_tier, f"status={cc.status}"] + (["STALE"] if cc.stale else [])
            blocks.append(f"### [okf:{cc.concept_id}] {cc.title} ({cc.type}; {', '.join(flags)}; via {cc.reason})\n"
                          f"{c.doc.description}\n\n{body}")
        for i, ch in enumerate(code, 1):
            loc = ch.get("source_path") or "?"
            if ch.get("start_line"):
                loc += f":{ch['start_line']}-{ch.get('end_line', ch['start_line'])}"
            blocks.append(f"### [code:{i}] {ch.get('repository', '')} {loc}\n{ch.get('content', '')}")
        return "\n\n".join(blocks) if blocks else "(no context found)"

    # ------------------------------------------------------------------ answer

    def prepare(self, question: str, k: int = 5, hops: int = 1, code_k: int = 4,
                history: Optional[List[Dict[str, str]]] = None,
                retrieval_query: Optional[str] = None) -> Dict[str, Any]:
        """Retrieval + prompt (everything before the model call).

        `retrieval_query`: text used for navigation, concept search and code evidence instead
        of `question` (the chat application passes the previous question + a follow-up).
        None (the default, and every research caller) = retrieve with `question`, as before.
        """
        t0 = time.perf_counter()
        rq = question if retrieval_query is None else retrieval_query
        nav = None
        if self.navigator is not None:
            concepts, mode, nav = self._navigate(rq, k, hops)
        else:
            concepts, mode = self.discover(rq, k=k, hops=hops)
        t1 = time.perf_counter()
        code = self.code_evidence(rq, code_k) if (self.code_evidence and code_k > 0) else []
        t2 = time.perf_counter()
        context = self._context_text(concepts, code, brief=nav.brief if nav else None)
        messages: List[Dict[str, str]] = []  # the provider prepends system_prompt itself
        for turn in (history or [])[-6:]:
            if turn.get("role") in ("user", "assistant") and turn.get("content"):
                messages.append({"role": turn["role"], "content": turn["content"][:2000]})
        messages.append({"role": "user", "content": f"CONTEXT:\n\n{context}\n\nQUESTION: {question}\n\n{ANSWER_FORMAT}"})
        request = GenerationRequest(prompt=messages[-1]["content"], model_id=self.model_id,
                                    system_prompt=SYSTEM_PROMPT, messages=messages,
                                    max_tokens=self.max_output_tokens, temperature=0.0)
        return {"question": question, "concepts": concepts, "mode": mode, "code": code, "request": request,
                "navigation": nav.to_dict() if nav else None, "t0": t0, "stage_ms": {"okf_retrieval": round((t1 - t0) * 1000, 1),
                                       "code_retrieval": round((t2 - t1) * 1000, 1)}, "t_gen": t2}

    def finalize(self, prep: Dict[str, Any], text: str, input_tokens: int, output_tokens: int,
                 extra: Optional[Dict[str, Any]] = None, propose: bool = True) -> AgentAnswer:
        """Citation check + proposals on the model output."""
        t3 = time.perf_counter()
        concepts, code, question = prep["concepts"], prep["code"], prep["question"]
        _, answer_text = self._split_gaps(text or "")  # a stray json block is never shown as answer
        ctx_ids = {c.concept_id for c in concepts}
        cited, invalid = [], []
        for kind, ref in _CITE_RX.findall(answer_text):
            ok = ref in ctx_ids if kind == "okf" else (ref.isdigit() and 1 <= int(ref) <= len(code))
            (cited if ok else invalid).append(f"{kind}:{ref}")
        proposals, rejected, gap_tokens = [], [], (0, 0)
        if propose:
            gaps, gap_tokens = self._find_gaps(prep, answer_text)
            proposals, rejected = self._file_proposals(gaps, question, concepts, code)
        t4 = time.perf_counter()
        stage = dict(prep["stage_ms"], generation=round((t3 - prep["t_gen"]) * 1000, 1),
                     proposals=round((t4 - t3) * 1000, 1))
        return AgentAnswer(
            question=question, answer=answer_text.strip(),
            insufficient_evidence=INSUFFICIENT in answer_text,
            citations=sorted(set(cited)), invalid_citations=sorted(set(invalid)),
            concepts=concepts, code_evidence=[{k: v for k, v in c.items() if k != "content"} | {"n": i}
                                              for i, c in enumerate(code, 1)],
            proposals=proposals, rejected_proposals=rejected, retrieval_mode=prep["mode"], model_id=self.model_id,
            input_tokens=input_tokens + gap_tokens[0], output_tokens=output_tokens + gap_tokens[1],
            generation_extra={k: v for k, v in (extra or {}).items()
                              if isinstance(v, (int, float, str, bool, dict, list, type(None)))},
            latency_ms=round((t4 - prep["t0"]) * 1000, 1), stage_ms=stage,
            okf_navigation=prep.get("navigation"),
        )

    def _navigate(self, question: str, k: int, hops: int):
        """Concepts chosen by the navigator; its fallback is exactly `discover()`."""
        from knowledge.okf.navigator import NavBudget

        def fallback():
            cs, m = self.discover(question, k=k, hops=hops)
            return [(c.concept_id, c.reason, c.score) for c in cs], m

        budget = self.nav_budget or NavBudget(max_concept_chars=self.max_concept_chars)
        nav = self.navigator.navigate(question, budget, fallback=fallback)
        concepts = [ContextConcept(c.concept_id, c.title, c.type, c.trust_tier, c.status, c.stale,
                                   "; ".join(c.reasons), c.score, c.content_hash) for c in nav.concepts]
        mode = (f"navigated (seed search: {nav.seed_mode})" if nav.mode == "navigated"
                else f"fallback: {nav.seed_mode} (navigation failed: {nav.fallback_reason})")
        return concepts, mode, nav

    def answer(self, question: str, k: int = 5, hops: int = 1, code_k: int = 4,
               propose: bool = True, history: Optional[List[Dict[str, str]]] = None,
               retrieval_query: Optional[str] = None) -> AgentAnswer:
        prep = self.prepare(question, k=k, hops=hops, code_k=code_k, history=history,
                            retrieval_query=retrieval_query)
        resp = self.llm.generate(prep["request"])
        return self.finalize(prep, resp.text, resp.input_tokens, resp.output_tokens, resp.extra, propose)

    def answer_stream(self, question: str, k: int = 5, hops: int = 1, code_k: int = 4,
                      propose: bool = True, history: Optional[List[Dict[str, str]]] = None,
                      retrieval_query: Optional[str] = None, defer_proposals: bool = False,
                      checking_event: bool = False):
        """Yields ("navigation", {...}) when navigated, ("context", {...}), ("delta", text)..., ("answer", ...).

        Additive options for the chat application (both off by default = the behaviour above):
        `checking_event` yields ("checking", {}) when the model output is complete, before the
        citation check. `defer_proposals` (with `propose`) yields the answer without proposals
        first and then ("proposals", {...}) from the same gap call, so proposals never delay it.
        """
        if defer_proposals and propose:
            yield from self._stream_deferred(question, k, hops, code_k, history, retrieval_query, checking_event)
            return
        yield from self._stream(question, k, hops, code_k, propose, history, retrieval_query, checking_event)

    def _stream_deferred(self, question, k, hops, code_k, history, retrieval_query, checking_event):
        prep: Dict[str, Any] = {}
        final_text = ""
        for kind, payload in self._stream(question, k, hops, code_k, False, history, retrieval_query,
                                          checking_event, prep_out=prep):
            if kind == "answer":
                final_text = prep.get("_text", "")
            yield kind, payload
        t0 = time.perf_counter()
        _, answer_text = self._split_gaps(final_text or "")
        gaps, gap_tokens = self._find_gaps(prep, answer_text)
        filed, rejected = self._file_proposals(gaps, prep["question"], prep["concepts"], prep["code"])
        yield "proposals", {"proposals": filed, "rejected_proposals": rejected,
                            "input_tokens": gap_tokens[0], "output_tokens": gap_tokens[1],
                            "ms": round((time.perf_counter() - t0) * 1000, 1)}

    def _stream(self, question, k, hops, code_k, propose, history, retrieval_query, checking_event,
                prep_out: Optional[Dict[str, Any]] = None):
        prep = self.prepare(question, k=k, hops=hops, code_k=code_k, history=history,
                            retrieval_query=retrieval_query)
        if prep_out is not None:
            prep_out.update(prep)
        if prep.get("navigation") is not None:
            yield "navigation", prep["navigation"]
        yield "context", {"concepts": [c.__dict__ for c in prep["concepts"]], "retrieval_mode": prep["mode"],
                          "code_evidence": [{k: v for k, v in c.items() if k != "content"} | {"n": i}
                                            for i, c in enumerate(prep["code"], 1)],
                          "stage_ms": prep["stage_ms"]}
        if not hasattr(self.llm, "stream_chat"):
            resp = self.llm.generate(prep["request"])
            yield "delta", resp.text
            if prep_out is not None:
                prep_out["_text"] = resp.text
            if checking_event:
                yield "checking", {}
            yield "answer", self.finalize(prep, resp.text, resp.input_tokens, resp.output_tokens, resp.extra, propose)
            return
        for ev in self.llm.stream_chat(prep["request"]):
            if "delta" in ev:
                yield "delta", ev["delta"]
            elif ev.get("done"):
                extra = {k: v for k, v in ev.items() if k not in ("done", "text")}
                if prep_out is not None:
                    prep_out["_text"] = ev["text"]
                if checking_event:
                    yield "checking", {}
                yield "answer", self.finalize(prep, ev["text"], ev["input_tokens"], ev["output_tokens"],
                                              extra, propose)

    def _find_gaps(self, prep: Dict[str, Any], answer_text: str):
        """Focused second call: only the knowledge-gap list, from the same context."""
        req = prep["request"]
        context = req.messages[-1]["content"].split("\n\nQUESTION: ", 1)[0]
        msg = f"{context}\n\nQUESTION: {prep['question']}\n\nANSWER:\n{answer_text}\n\nList the knowledge gaps now."
        resp = self.llm.generate(GenerationRequest(prompt=msg, model_id=self.model_id, system_prompt=GAPS_PROMPT,
                                                   messages=[{"role": "user", "content": msg}],
                                                   max_tokens=self.max_output_tokens, temperature=0.0))
        gaps, _ = self._split_gaps(resp.text or "")
        if not gaps and resp.text and resp.text.strip().startswith("{"):
            try:
                gaps = json.loads(resp.text).get("knowledge_gaps") or []
            except (json.JSONDecodeError, AttributeError):
                gaps = [{"_unparseable": resp.text[:500]}]
        return gaps, (resp.input_tokens or 0, resp.output_tokens or 0)

    @staticmethod
    def _split_gaps(text: str):
        m = _GAPS_RX.search(text)
        if not m:
            return [], text
        try:
            gaps = json.loads(m.group(1)).get("knowledge_gaps") or []
        except json.JSONDecodeError:
            gaps = [{"_unparseable": m.group(1)[:500]}]
        return (gaps if isinstance(gaps, list) else []), (text[: m.start()] + text[m.end():])

    def _file_proposals(self, gaps, question, concepts, code):
        filed, rejected = [], []
        ctx = {c.concept_id: c for c in concepts}
        for g in gaps[:5]:
            if not isinstance(g, dict) or "_unparseable" in g:
                rejected.append({"gap": g, "reason": "unparseable gap description"})
                continue
            kind = g.get("kind")
            raw_id = str(g.get("concept_id") or "").strip().strip("[]` ")
            if raw_id.startswith("okf:"):  # the model often copies the citation tag (2026-11-23)
                raw_id = raw_id[4:]
            try:
                cid = validate_concept_id(raw_id)
            except OKFPathError as exc:
                rejected.append({"gap": g, "reason": str(exc)})
                continue
            if kind == "update":
                if cid not in ctx:
                    rejected.append({"gap": g, "reason": "update of a concept the agent did not read"})
                    continue
                cur = self.ws.bundle.get(cid)
                fm = dict(cur.doc.frontmatter)
                for key in ("type", "title", "description"):
                    if g.get(key):
                        fm[key] = g[key]
                base_hash = ctx[cid].content_hash
            elif kind == "create":
                fm = {"type": g.get("type") or "Note", "title": g.get("title") or cid.rsplit("/", 1)[-1]}
                if g.get("description"):
                    fm["description"] = g["description"]
                fm["status"] = "draft"
                base_hash = None
            else:
                rejected.append({"gap": g, "reason": f"unknown kind {kind!r}"})
                continue
            evidence = [{"question": question}] + [{"okf": c} for c in ctx] + [
                {"code": i, "repository": c.get("repository"), "source_path": c.get("source_path"),
                 "start_line": c.get("start_line"), "end_line": c.get("end_line")} for i, c in enumerate(code, 1)]
            conflicts = [c for c in (g.get("conflicts_with") or []) if isinstance(c, str)]
            try:
                p = self.ws.propose(kind=kind, concept_id=cid, frontmatter=fm, body=str(g.get("body") or ""),
                                    rationale=str(g.get("rationale") or ""), actor=self.actor,
                                    base_hash=base_hash, evidence=evidence, conflicts_with=conflicts)
                filed.append(p.to_dict())
            except CollaborationError as exc:
                rejected.append({"gap": g, "reason": str(exc)})
        return filed, rejected
