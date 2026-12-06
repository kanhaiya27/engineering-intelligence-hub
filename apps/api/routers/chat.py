"""
Developer chat: OKF-grounded answers with code evidence, conversation history, streaming.

Each answer carries its traceability (concepts used and why, code evidence, citations and
invalid citations, proposals filed) and its measurements with their tier (plan §9.1):
tokens / latency / GPU energy MEASURED (NVML counter, start and end only), CO2e ESTIMATED
from that energy and the configured grid intensity, cost ESTIMATED (0 for local inference).
Chat answers are application output, not research evidence (Systems A-E run in the harness).

Before any retrieval, `apps.api.chat_gate` classifies the message: small talk gets an instant
fixed reply (no retrieval, no model, 0 tokens, mode "smalltalk"); a follow-up ("continue",
"why?") retrieves with the previous question + the message and asks the model to continue /
explain its previous answer (mode "followup", `followup_of` = that question); anything else
is a new question (mode "question"). Every answer is stored with `reply_to` = its question.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, Iterator, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from apps.api import chat_gate, services
from core.config import settings

router = APIRouter(tags=["Chat"])


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)  # "hi" is a valid message (small talk)
    conversation_id: Optional[str] = Field(default=None, max_length=64)
    bundle: Optional[str] = Field(default=None, max_length=64)
    # None = the app default from configs/inference.yaml `app.chat` (core.inference.app_config());
    # a value sent by the client always wins. See _resolve().
    model_id: Optional[str] = Field(default=None, max_length=64)
    use_code: bool = True
    propose_updates: Optional[bool] = None
    k: Optional[int] = Field(default=None, ge=1, le=12)
    hops: int = Field(default=1, ge=0, le=2)
    code_k: Optional[int] = Field(default=None, ge=0, le=8)
    navigate: Optional[bool] = None  # OKF navigator (index -> concept -> link); False = search + link hop only


# Request fields filled from app_config()["chat"] when the client leaves them out.
_CONFIGURED = {"model_id": "chat_model", "navigate": "navigate", "propose_updates": "propose_updates",
               "k": "k", "code_k": "code_k"}


def _resolve(req: ChatRequest) -> Tuple[ChatRequest, Dict[str, Any]]:
    """Fill the unset fields from the app config; returns the filled request and what came from where."""
    from core.inference import app_config

    cfg = app_config()["chat"]
    fallback = {"model_id": settings.model.default_model_id, "navigate": True, "propose_updates": True,
                "k": 5, "code_k": 4}  # the values before the app config existed
    update, source = {}, {}
    for field, key in _CONFIGURED.items():
        if getattr(req, field) is not None:
            source[field] = "client"
            continue
        value = cfg.get(key)
        source[field] = "app_config" if value is not None else "default"
        update[field] = value if value is not None else fallback[field]
    req = req.model_copy(update=update)
    nav_model = None
    if req.navigate:
        nav_model = cfg.get("navigator_model") or settings.okf.navigator_model
        if nav_model == "same":
            nav_model = req.model_id
    settings_used = {"model_id": req.model_id, "navigate": req.navigate, "navigator_model": nav_model,
                     "propose_updates": req.propose_updates, "k": req.k, "code_k": req.code_k,
                     "use_code": req.use_code, "source": source}
    return req, settings_used


def _measurements(ans: Dict[str, Any]) -> Dict[str, Any]:
    from sustainability.carbon.estimator import CarbonEstimator

    extra = ans.get("generation_extra") or {}
    energy_j = extra.get("energy_joules")
    est = CarbonEstimator.from_settings()
    co2 = None if energy_j is None else round(energy_j / 3_600_000.0 * est.carbon_intensity, 6)
    return {
        "latency_ms": ans.get("latency_ms"), "stage_ms": ans.get("stage_ms"),
        "input_tokens": ans.get("input_tokens"), "output_tokens": ans.get("output_tokens"),
        "gpu_energy_joules": energy_j, "energy_reliability": extra.get("energy_reliability"),
        "co2e_grams": co2, "carbon_intensity_gco2_per_kwh": est.carbon_intensity, "carbon_region": est.region,
        "cost_usd": 0.0, "model_id": ans.get("model_id"), "model_digest": extra.get("model_digest"),
        "machine_id": settings.machine_id,
        "navigation": _navigation_measurements(ans.get("okf_navigation")),
        "tiers": {"tokens": "MEASURED", "latency_ms": "MEASURED",
                  "gpu_energy_joules": "MEASURED" if energy_j is not None else "UNAVAILABLE",
                  "co2e_grams": "ESTIMATED" if co2 is not None else "UNAVAILABLE", "cost_usd": "ESTIMATED"},
    }


def _navigation_measurements(nav: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Navigator cost, kept apart from the answer's own tokens (it runs on a different model)."""
    if not nav:
        return None
    energy = nav.get("energy_joules")
    return {"model_id": nav.get("model_id"), "model_digest": nav.get("model_digest"), "mode": nav.get("mode"),
            "input_tokens": nav["tokens"]["input"], "output_tokens": nav["tokens"]["output"],
            "llm_calls": len(nav.get("calls") or []), "ms": nav.get("ms"), "llm_ms": nav.get("llm_ms"),
            "gpu_energy_joules": energy, "tiers": {"tokens": "MEASURED", "ms": "MEASURED",
                                                   "gpu_energy_joules": "MEASURED" if energy is not None
                                                   else "UNAVAILABLE"}}


def _agent(req: ChatRequest, used: Dict[str, Any]):
    from knowledge.okf.agent import OKFAgent
    from knowledge.okf.navigator import OKFNavigator

    bundle = req.bundle or settings.okf.default_bundle
    ws = services.workspace(bundle)
    llm = services.llm()
    if not llm.is_available():
        raise services.unavailable("Ollama", f"not reachable at {settings.secrets.local_model_base_url}")
    model = req.model_id  # filled by _resolve()
    if model not in (llm.list_available_models() or []):
        raise services.unavailable("Model", f"'{model}' is not pulled in Ollama")
    try:
        vec = services.vector_index()
    except Exception:  # noqa: BLE001 - the agent reports lexical mode itself
        vec = None
    code = services.code_evidence if req.use_code else None
    # A missing navigator model is not refused here: its call fails and the navigator falls
    # back to search with mode "fallback" and the reason, visible in okf_navigation.
    nav = OKFNavigator(ws, llm, used["navigator_model"], vector_index=vec) if req.navigate else None
    return OKFAgent(ws, llm, model, vector_index=vec, code_evidence=code,
                    max_output_tokens=settings.model.max_tokens, navigator=nav), bundle


def _conversation(req: ChatRequest, bundle: str) -> str:
    store = services.conversations()
    if req.conversation_id:
        if store.get(req.conversation_id) is None:
            raise HTTPException(404, "conversation not found")
        return req.conversation_id
    return store.create(req.question[:80], bundle)["id"]


# Enough earlier messages to find the question a run of follow-ups refers to.
_GATE_HISTORY = 50


class _Turn:
    """What the gate decided for one message, before anything is stored."""

    def __init__(self, req: ChatRequest):
        store = services.conversations()
        if req.conversation_id and store.get(req.conversation_id) is None:
            raise HTTPException(404, "conversation not found")
        full = store.history(req.conversation_id, limit=_GATE_HISTORY) if req.conversation_id else []
        self.t0 = time.perf_counter()
        self.kind = chat_gate.classify(req.question, full)
        self.history = chat_gate.history_window(full)
        self.followup_of = chat_gate.previous_question(full) if self.kind == "followup" else None
        self.model_question = (chat_gate.followup_prompt(req.question, full) if self.kind == "followup"
                               else req.question)
        self.retrieval_query = chat_gate.retrieval_query(req.question, full) if self.kind == "followup" else None
        self.settings: Optional[Dict[str, Any]] = None

    def agent_kwargs(self, req: ChatRequest) -> Dict[str, Any]:
        return {"k": req.k, "hops": req.hops, "code_k": req.code_k if req.use_code else 0,
                "propose": req.propose_updates, "history": self.history, "retrieval_query": self.retrieval_query}

    def finish(self, ans: Dict[str, Any], req: ChatRequest) -> Dict[str, Any]:
        ans["question"] = req.question  # as typed; the model's version is kept beside it
        ans["mode"] = self.kind
        if self.settings is not None:
            ans["app_settings"] = self.settings  # which model / navigator / proposals ran, and from where
        if self.kind == "followup":
            ans["followup_of"] = self.followup_of
            ans["model_question"] = self.model_question
            ans["retrieval_query"] = self.retrieval_query
        ans["measurements"] = _measurements(ans)
        return ans

    def smalltalk(self, req: ChatRequest) -> Dict[str, Any]:
        """The fixed reply: no retrieval, no model, 0 tokens (latency MEASURED, energy not measured)."""
        ans = {"question": req.question, "answer": chat_gate.smalltalk_reply(req.question), "insufficient_evidence": False,
               "citations": [], "invalid_citations": [], "concepts": [], "code_evidence": [], "proposals": [],
               "rejected_proposals": [], "retrieval_mode": "smalltalk (no retrieval)", "model_id": None,
               "input_tokens": 0, "output_tokens": 0, "generation_extra": {},
               "latency_ms": round((time.perf_counter() - self.t0) * 1000, 1), "stage_ms": {},
               "okf_navigation": None}
        return self.finish(ans, req)


@router.post("/chat")
def chat(req: ChatRequest) -> Dict[str, Any]:
    req, used = _resolve(req)
    turn = _Turn(req)
    if turn.kind == "smalltalk":
        cid = _conversation(req, req.bundle or settings.okf.default_bundle)
        store = services.conversations()
        q = store.add_message(cid, "user", req.question)
        ans = turn.smalltalk(req)
    else:
        agent, bundle = _agent(req, used)  # 503 before anything is stored if a service is down
        turn.settings = used
        cid = _conversation(req, bundle)
        store = services.conversations()
        q = store.add_message(cid, "user", req.question)
        ans = turn.finish(agent.answer(turn.model_question, **turn.agent_kwargs(req)).to_dict(), req)
    msg = store.add_message(cid, "assistant", ans["answer"], meta=ans, reply_to=q["id"])
    return {"conversation_id": cid, "message_id": msg["id"], **ans}


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.post("/chat/stream")
def chat_stream(req: ChatRequest) -> StreamingResponse:
    """Server-sent events: `conversation`, `navigation` (when navigated), `context`, `delta`*, `checking`,
    `answer`, then `proposals` when proposals are on; or `error`.

    `checking` is sent when the model output is complete, before the citation check. Proposals never
    delay the answer: `answer` carries `proposals_pending` and an empty proposal list, the gap call runs
    after it, and `proposals` brings what was filed (also stored with the answer).
    Small talk sends `conversation`, one `delta` and `answer` (mode "smalltalk"), the same shape."""
    req, used = _resolve(req)
    turn = _Turn(req)
    if turn.kind == "smalltalk":
        agent, bundle = None, req.bundle or settings.okf.default_bundle
    else:
        agent, bundle = _agent(req, used)  # 503 before the stream starts if a service is down
        turn.settings = used
    cid = _conversation(req, bundle)
    store = services.conversations()
    q = store.add_message(cid, "user", req.question)

    def events() -> Iterator[str]:
        yield _sse("conversation", {"conversation_id": cid, "bundle": bundle, "user_message_id": q["id"],
                                    "mode": turn.kind, "followup_of": turn.followup_of})
        ans: Dict[str, Any] = {}
        msg: Dict[str, Any] = {}
        try:
            if agent is None:
                ans = turn.smalltalk(req)
                msg = store.add_message(cid, "assistant", ans["answer"], meta=ans, reply_to=q["id"])
                yield _sse("delta", ans["answer"])
                yield _sse("answer", {"conversation_id": cid, "message_id": msg["id"], **ans})
                return
            for kind, payload in agent.answer_stream(turn.model_question, defer_proposals=True,
                                                     checking_event=True, **turn.agent_kwargs(req)):
                if kind == "answer":
                    ans = turn.finish(payload.to_dict(), req)
                    ans["proposals_pending"] = bool(req.propose_updates)
                    msg = store.add_message(cid, "assistant", ans["answer"], meta=ans, reply_to=q["id"])
                    yield _sse("answer", {"conversation_id": cid, "message_id": msg["id"], **ans})
                elif kind == "proposals":
                    ans.update(proposals=payload["proposals"], rejected_proposals=payload["rejected_proposals"],
                               proposals_pending=False,
                               proposals_tokens={"input": payload["input_tokens"], "output": payload["output_tokens"]})
                    ans["stage_ms"] = {**(ans.get("stage_ms") or {}), "proposals": payload["ms"]}
                    store.update_meta(msg["id"], ans)
                    yield _sse("proposals", {"conversation_id": cid, "message_id": msg["id"], **payload})
                else:
                    yield _sse(kind, payload)
        except Exception as exc:  # noqa: BLE001 - surface, never fake an answer
            if agent is not None and msg:  # the answer is stored and sent; only the proposal step failed
                ans.update(proposals_pending=False, proposals_error=str(exc))
                store.update_meta(msg["id"], ans)
                yield _sse("proposals", {"conversation_id": cid, "message_id": msg["id"], "proposals": [],
                                         "rejected_proposals": [], "error": str(exc)})
                return
            store.add_message(cid, "assistant", f"[error] {exc}", meta={"error": str(exc)}, reply_to=q["id"])
            yield _sse("error", {"message": str(exc)})

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/chat/evidence/code/{chunk_id:path}")
def code_evidence_chunk(chunk_id: str) -> Dict[str, Any]:
    """READ-ONLY: one code/doc chunk cited as [code:N], by its chunk_id, from the existing Qdrant
    collection (point lookup; no writes, no embedding, no model). 404 if absent, 503 if Qdrant is down."""
    if not chunk_id or len(chunk_id) > 512:
        raise HTTPException(422, "invalid chunk_id")
    try:
        chunk = services.code_chunk(chunk_id)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - connection refused, missing collection, ...
        raise services.unavailable("Qdrant", exc) from exc
    if chunk is None:
        raise HTTPException(404, "code chunk not found")
    return chunk


@router.get("/conversations")
def list_conversations(q: Optional[str] = None, limit: int = Query(100, ge=1, le=500)) -> List[Dict[str, Any]]:
    return services.conversations().list(limit=limit, query=q)


@router.get("/conversations/{cid}")
def get_conversation(cid: str) -> Dict[str, Any]:
    conv = services.conversations().get(cid)
    if conv is None:
        raise HTTPException(404, "conversation not found")
    return conv


class RenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)


@router.patch("/conversations/{cid}")
def rename_conversation(cid: str, req: RenameRequest) -> Dict[str, Any]:
    if not services.conversations().rename(cid, req.title):
        raise HTTPException(404, "conversation not found")
    return {"id": cid, "title": req.title}


@router.delete("/conversations/{cid}")
def delete_conversation(cid: str) -> Dict[str, Any]:
    if not services.conversations().delete(cid):
        raise HTTPException(404, "conversation not found")
    return {"deleted": cid}
