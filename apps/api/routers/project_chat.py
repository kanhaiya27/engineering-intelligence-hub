"""
Project chat API (Project mode, application only; never used by Systems A-E).

  POST /projects/{id}/chat/stream     server-sent events, the same shape as /chat/stream:
                                      conversation, context, delta*, checking, answer | error
  POST /projects/{id}/chat            the same turn, one JSON answer (scripts, tests)
  GET  /projects/{id}/file            lines of an indexed file (the snippet behind a [code:N] chip)
  GET/PATCH/DELETE /projects/{id}/conversations[/{cid}]   this project's chat history

Reuses the /chat gate (apps.api.chat_gate: small talk, follow-ups, notices) and the conversation store;
project conversations live in the project's own data folder, so /chat's history is unchanged.
The model is ``app.projects.model``. Timings in ``latency_ms`` / ``stage_ms`` are MEASURED server-side.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, Iterator, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from apps.api import chat_gate, services
from project_mode import chat as pchat
from project_mode.manager import ProjectError

router = APIRouter(prefix="/projects", tags=["Project mode"])

_GATE_HISTORY = 50
MAX_GENERATION_ATTEMPTS = 1


class ProjectChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    conversation_id: Optional[str] = Field(default=None, max_length=64)
    force: bool = False  # "Ask anyway" after an off-topic reply


class RenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ProjectError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


def _cfg() -> Dict[str, Any]:
    return services.project_manager().cfg


def _focus_symbol(conv: Optional[Dict[str, Any]]) -> Optional[str]:
    """The symbol the last answer was about ("Where is this function called?")."""
    for m in reversed((conv or {}).get("messages") or []):
        meta = m.get("meta") or {}
        if m["role"] == "assistant" and meta.get("focus_symbol"):
            return meta["focus_symbol"]
    return None


def _previous_evidence(conv: Optional[Dict[str, Any]]) -> List[Tuple[str, int]]:
    for m in reversed((conv or {}).get("messages") or []):
        meta = m.get("meta") or {}
        if m["role"] == "assistant" and meta.get("intent") in ("explain", "change"):
            return [(c.get("source_path"), c.get("start_line")) for c in meta.get("code_evidence") or []]
    return []


def _languages(db) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for f in db.all_rows("files"):
        if f["kind"] in ("code", "test"):
            out[f["language"]] = out.get(f["language"], 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


class _ProjectTurn:
    def __init__(self, pid: str, req: ProjectChatRequest):
        self.t0 = time.perf_counter()
        self.stage_ms: Dict[str, float] = {}
        self.generation_attempts = 0
        self._llm_provider = None
        self._model_checked = False
        self.mgr = services.project_manager()
        self.pid = pid
        self.req = req
        self.project = _call(self.mgr.get, pid)
        if not self.project.get("files"):
            raise HTTPException(409, "this project is still being indexed: try again when it is ready")
        self.db = self.mgr.db(pid)
        self.store = self.mgr.conversations(pid)
        conv = None
        if req.conversation_id:
            conv = self.store.get(req.conversation_id)
            if conv is None:
                raise HTTPException(404, "conversation not found")
        self.conv = conv
        full = self.store.history(req.conversation_id, limit=_GATE_HISTORY) if conv else []
        self.full = full
        self.gate = chat_gate.classify(req.question, full)
        if self.gate == "smalltalk" and (pchat.question_symbols(self.db, req.question, limit=1)
                                         or pchat.question_paths(self.db, req.question)):
            self.gate = "question"  # "explain hash_password" names this project's code: not small talk
        self.intent = pchat.detect_intent(req.question, self.gate)
        self.followup = self.gate == "followup" and self.intent.kind in ("explain", "change")
        self.followup_of = chat_gate.previous_question(full) if self.followup else None
        self.model = str(self.mgr.cfg.get("model"))
        self.questions = pchat.sample_questions(self.db)
        self.unsupported = self.intent.kind not in ("smalltalk",) and chat_gate.unsupported_request(req.question)
        if self.intent.kind == "where" and self.intent.pronoun:
            self.intent.name = _focus_symbol(conv)
        self.stage_ms["turn_setup"] = round((time.perf_counter() - self.t0) * 1000, 1)

    # ------------------------------------------------------------------ steps
    def mode(self) -> str:
        if self.intent.kind == "smalltalk":
            return "smalltalk"
        if self.intent.kind == "off_topic":
            return "out_of_scope"
        return "followup" if self.followup else "question"

    def base(self) -> Dict[str, Any]:
        return {"question": self.req.question, "answer": "", "insufficient_evidence": False, "citations": [],
                "invalid_citations": [], "concepts": [], "code_evidence": [], "proposals": [], "rejected_proposals": [],
                "retrieval_mode": "", "model_id": None, "input_tokens": 0, "output_tokens": 0, "generation_extra": {},
                "stage_ms": {}, "okf_navigation": None, "project_id": self.pid, "project_name": self.project["name"],
                "intent": self.intent.kind}

    def finish(self, ans: Dict[str, Any]) -> Dict[str, Any]:
        from apps.api.routers.chat import _measurements
        ans["mode"] = self.mode()
        ans["latency_ms"] = round((time.perf_counter() - self.t0) * 1000, 1)
        stages = {**(ans.get("stage_ms") or {}), **self.stage_ms}
        for name in (
            "model_setup", "model_check", "retrieval", "scope_check", "module_map", "context_build", "generation",
            "validation", "symbol_lookup", "navigator", "proposals", "retries",
        ):
            stages.setdefault(name, 0.0)
        measured_stages = (
            "turn_setup", "model_setup", "model_check", "retrieval", "scope_check", "module_map",
            "context_build", "generation", "validation", "symbol_lookup", "navigator", "proposals", "retries",
        )
        stages["other"] = round(max(
            0.0, ans["latency_ms"] - sum(float(stages.get(name, 0.0)) for name in measured_stages)
        ), 1)
        ans["stage_ms"] = stages
        ans["retry_count"] = max(0, self.generation_attempts - 1)
        ans["generation_attempts"] = self.generation_attempts
        ans["navigator_calls"] = 0
        ans["proposal_calls"] = 0
        if self.followup:
            ans["followup_of"] = self.followup_of
        if ans["mode"] in ("question", "followup") and self.intent.kind in ("explain", "change"):
            ans["notices"] = chat_gate.notices(ans, self.unsupported, chat_gate.previous_answer(self.full) if self.followup else None)
        else:
            ans["notices"] = chat_gate.notices({**ans, "mode": "smalltalk"}, self.unsupported)
        if ans.get("citation_validation"):
            ans["notices"].append({
                "kind": "citation_validation",
                "text": "The generated draft was withheld because its project citations could not be verified.",
            })
        ans["measurements"] = _measurements(ans)
        ans["project_settings"] = {"model_id": self.model, "k": int(self.mgr.cfg.get("chat_k", 8)),
                                   "scope_min_score": self.mgr.cfg.get("scope_min_score")}
        return ans

    def run(self) -> Iterator[Tuple[str, Any]]:
        """("context" | "delta" | "checking" | "answer", payload) events; the caller stores and streams them."""
        kind = self.intent.kind
        if kind == "where":
            yield from self._where()
            return
        if kind in ("smalltalk", "about_eih"):
            yield from self._short(kind)
            return
        # retrieval (explain / change)
        q = self.req.question
        rq = chat_gate.retrieval_query(q, self.full) if self.followup else q
        exclude = set(_previous_evidence(self.conv)) if self.followup else set()
        k = int(self.mgr.cfg.get("chat_k", 8))
        r = pchat.retrieve(self.pid, self.db, self.mgr.vectors(), self.mgr.embedder(), rq or q, k=k, exclude=exclude,
                           max_chars=int(self.mgr.cfg.get("max_context_chars", 20000)))
        self.stage_ms["retrieval"] = r.ms.get("retrieval", 0.0)
        t_scope = time.perf_counter()
        scope = self._scope(r)
        self.stage_ms["scope_check"] = round((time.perf_counter() - t_scope) * 1000, 1)
        if not scope["in_scope"] and not self.req.force:
            self.intent.kind = "off_topic"
            yield from self._short("off_topic", relevance=scope)
            return
        mm_text = None
        if kind == "change":
            from project_mode.modules import build_module_map
            t_module_map = time.perf_counter()
            mm_text = pchat.compact_module_map(build_module_map(self.db))
            self.stage_ms["module_map"] = round((time.perf_counter() - t_module_map) * 1000, 1)
        t_context = time.perf_counter()
        ctx = pchat.context_text(r.chunks, r.symbols, r.callers, mm_text)
        evidence = pchat.evidence_list(r.chunks, self.project["name"])
        self.stage_ms["context_build"] = round((time.perf_counter() - t_context) * 1000, 1)
        yield "context", {"concepts": [], "retrieval_mode": "project: vectors + symbol index", "code_evidence": evidence,
                          "stage_ms": r.ms}
        question = chat_gate.followup_prompt(q, self.full) if self.followup else q
        if self.unsupported:
            question += "\n\n" + chat_gate.NO_FILES_PROMPT
        fmt = pchat.CHANGE_FORMAT if kind == "change" else pchat.EXPLAIN_FORMAT
        llm = self._get_llm()
        self._require_model(llm)
        t_gen = time.perf_counter()
        gen = pchat.answer_request(self.project["name"], self.model, question, ctx, fmt,
                                   max_tokens=int(self.mgr.cfg.get("max_output_tokens", 1024)))
        done: Dict[str, Any] = {}
        for ev in self._stream_model(llm, gen):
            if "delta" in ev:
                yield "delta", ev["delta"]
            elif ev.get("done"):
                done = ev
        yield "checking", {}
        t_validation = time.perf_counter()
        text = (done.get("text") or "").strip()
        cited, invalid = pchat.check_citations(text, len(evidence))
        citation_validation = None
        issue = pchat.citation_issue(
            text, cited, invalid, evidence, kind, {row["path"] for row in self.db.all_rows("files")},
            set(pchat.explicit_question_paths(self.db, rq or q)),
        )
        if issue:
            citation_validation = {"accepted": False, "reason": issue}
            text = (f"{pchat.INSUFFICIENT}: I couldn't verify this draft against the indexed project files. "
                    "Ask about a specific function or file, or reindex the project.")
            cited = []
        ans = self.base()
        focus = r.symbols[0]["qualname"] if r.symbols else next(
            (evidence[int(c.split(":")[1]) - 1]["symbol"] for c in cited
             if evidence[int(c.split(":")[1]) - 1].get("symbol") and not str(evidence[int(c.split(":")[1]) - 1]["symbol"]).startswith("<")),
            None)
        self.stage_ms["validation"] = round((time.perf_counter() - t_validation) * 1000, 1)
        ans.update(answer=text, insufficient_evidence=pchat.INSUFFICIENT in text, citations=cited, invalid_citations=invalid,
                   code_evidence=evidence, retrieval_mode="project: vectors + symbol index", model_id=self.model,
                   input_tokens=done.get("input_tokens", 0), output_tokens=done.get("output_tokens", 0),
                   generation_extra={k2: v for k2, v in done.items() if k2 in ("model_digest", "energy_joules",
                                                                               "energy_reliability", "finish_reason")},
                   stage_ms={**r.ms, "generation": round((time.perf_counter() - t_gen) * 1000, 1)},
                   relevance=scope, focus_symbol=focus,
                   symbols_used=[{"qualname": d["qualname"], "path": d["path"], "line": d["start_line"]} for d in r.symbols],
                   model_question=question if (self.followup or self.unsupported) else None,
                   excluded_code_evidence=[f"{p}:{s}" for p, s in exclude] if self.followup else None,
                   citation_validation=citation_validation)
        yield "answer", self.finish(ans)

    def _scope(self, r: pchat.Retrieved) -> Dict[str, Any]:
        """In scope = a project symbol or file is named, a code word is used, or the top vector score clears
        app.projects.scope_min_score (None = no score check)."""
        words = set(chat_gate._words(self.req.question))
        code_word = bool(words & chat_gate.TOPIC_WORDS)
        min_score = self.mgr.cfg.get("scope_min_score")
        score_ok = min_score is None or (r.top_score is not None and r.top_score >= float(min_score))
        in_scope = bool(r.symbols or r.matched_paths or code_word or score_ok or self.followup)
        return {"in_scope": in_scope, "decided": min_score is not None, "code_top_score": r.top_score,
                "code_min_score": min_score, "okf_top_score": None, "okf_min_score": None,
                "symbols": len(r.symbols), "paths": len(r.matched_paths), "code_word": code_word,
                "forced": bool(self.req.force)}

    def _require_model(self, llm) -> None:
        if self._model_checked:
            return
        t_check = time.perf_counter()
        try:
            if not llm.is_available():
                raise services.unavailable("Ollama", "not reachable")
            if self.model not in (llm.list_available_models() or []):
                raise services.unavailable("Model", f"'{self.model}' is not pulled in Ollama")
            self._model_checked = True
        finally:
            self.stage_ms["model_check"] = round(
                self.stage_ms.get("model_check", 0.0) + (time.perf_counter() - t_check) * 1000, 1
            )

    def _get_llm(self):
        if self._llm_provider is None:
            t_setup = time.perf_counter()
            self._llm_provider = services.llm()
            self.stage_ms["model_setup"] = round((time.perf_counter() - t_setup) * 1000, 1)
        return self._llm_provider

    def _stream_model(self, llm, request) -> Iterator[Dict[str, Any]]:
        if self.generation_attempts >= MAX_GENERATION_ATTEMPTS:
            raise RuntimeError(f"project chat generation is capped at {MAX_GENERATION_ATTEMPTS} attempt")
        self.generation_attempts += 1
        yield from pchat.stream_text(llm, request)

    def _where(self) -> Iterator[Tuple[str, Any]]:
        ans = self.base()
        name = self.intent.name
        if not name:
            ans.update(answer="Which function or class do you mean? Name it, e.g. “Where is `login` called?” "
                              "(“this function” refers to the function of my previous answer, and there was none).",
                       retrieval_mode="symbol index")
            yield "answer", self.finish(ans)
            return
        t = time.perf_counter()
        res = pchat.where_answer(self.db, self.project["name"], name, self.intent.verb)
        lookup_ms = round((time.perf_counter() - t) * 1000, 1)
        yield "context", {"concepts": [], "retrieval_mode": "symbol index (exact)", "code_evidence": res["evidence"],
                          "stage_ms": {}}
        yield "delta", res["answer"]
        cited, invalid = pchat.check_citations(res["answer"], len(res["evidence"]))
        ans.update(answer=res["answer"], citations=cited, invalid_citations=invalid, code_evidence=res["evidence"],
                   retrieval_mode="symbol index (exact, no model)", focus_symbol=res["symbol"],
                   stage_ms={"symbol_lookup": lookup_ms},
                   where={"name": name, "verb": self.intent.verb, "pronoun": self.intent.pronoun, **res["counts"]})
        yield "answer", self.finish(ans)

    def _short(self, kind: str, relevance: Optional[Dict[str, Any]] = None) -> Iterator[Tuple[str, Any]]:
        """Model-written short reply (smalltalk / off_topic / about_eih); the fixed text only when the model fails."""
        ans = self.base()
        ans["intent"] = kind
        if relevance is not None:
            ans["relevance"] = relevance
        sheet = None
        if kind == "about_eih":
            sheet = pchat.capabilities_sheet(self.project, self.model, _languages(self.db))
        gen = pchat.short_reply_request(kind, self.req.question, self.project["name"], self.model, self.questions, sheet)
        t_gen = None
        text, done, err = "", {}, None
        try:
            llm = self._get_llm()
            self._require_model(llm)
            t_gen = time.perf_counter()
            for ev in self._stream_model(llm, gen):
                if "delta" in ev:
                    text += ev["delta"]
                    yield "delta", ev["delta"]
                elif ev.get("done"):
                    done = ev
        except Exception as exc:  # noqa: BLE001 - the fixed text is the fallback, and we say so
            err = str(getattr(exc, "detail", exc))[:200]
        if err or not text.strip():
            fixed = (pchat.fixed_about(self.project, self.model, _languages(self.db), self.questions) if kind == "about_eih"
                     else pchat.fallback_reply(kind, self.project["name"], self.questions))
            if not text:
                yield "delta", fixed
            text = fixed
            ans["fallback"] = {"reason": err or "empty model reply"}
        ans.update(answer=text.strip(), retrieval_mode="no retrieval" if kind != "off_topic" else "retrieval scores only",
                   model_id=None if ans.get("fallback") else self.model,
                   input_tokens=done.get("input_tokens", 0), output_tokens=done.get("output_tokens", 0),
                   generation_extra={k: v for k, v in done.items() if k in ("model_digest", "energy_joules",
                                                                             "energy_reliability")},
                   stage_ms={"generation": round((time.perf_counter() - t_gen) * 1000, 1) if t_gen else 0.0},
                   suggested_questions=self.questions)
        yield "answer", self.finish(ans)


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _conversation(turn: _ProjectTurn) -> str:
    if turn.req.conversation_id:
        return turn.req.conversation_id
    return turn.store.create(turn.req.question[:80], turn.pid)["id"]


@router.post("/{pid}/chat/stream")
def project_chat_stream(pid: str, req: ProjectChatRequest) -> StreamingResponse:
    turn = _ProjectTurn(pid, req)
    if turn.intent.kind in ("explain", "change"):  # 503 before the stream starts if Ollama / the model is missing
        turn._require_model(turn._get_llm())
    cid = _conversation(turn)
    q = turn.store.add_message(cid, "user", req.question)

    def events() -> Iterator[str]:
        yield _sse("conversation", {"conversation_id": cid, "project_id": pid, "bundle": None,
                                    "user_message_id": q["id"], "mode": turn.mode(), "intent": turn.intent.kind,
                                    "followup_of": turn.followup_of})
        try:
            for kind, payload in turn.run():
                if kind == "answer":
                    msg = turn.store.add_message(cid, "assistant", payload["answer"], meta=payload, reply_to=q["id"])
                    yield _sse("answer", {"conversation_id": cid, "message_id": msg["id"], **payload})
                else:
                    yield _sse(kind, payload)
        except Exception as exc:  # noqa: BLE001 - surface, never fake an answer
            detail = str(getattr(exc, "detail", exc))
            turn.store.add_message(cid, "assistant", f"[error] {detail}", meta={"error": detail}, reply_to=q["id"])
            yield _sse("error", {"message": detail})

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/{pid}/chat")
def project_chat(pid: str, req: ProjectChatRequest) -> Dict[str, Any]:
    turn = _ProjectTurn(pid, req)
    if turn.intent.kind in ("explain", "change"):
        turn._require_model(turn._get_llm())
    cid = _conversation(turn)
    q = turn.store.add_message(cid, "user", req.question)
    ans: Dict[str, Any] = {}
    for kind, payload in turn.run():
        if kind == "answer":
            ans = payload
    msg = turn.store.add_message(cid, "assistant", ans["answer"], meta=ans, reply_to=q["id"])
    return {"conversation_id": cid, "message_id": msg["id"], **ans}


@router.get("/{pid}/file")
def project_file(pid: str, path: str = Query(..., min_length=1, max_length=1000), start: int = Query(1, ge=1),
                 end: Optional[int] = Query(None, ge=1)) -> Dict[str, Any]:
    return _call(services.project_manager().read_file, pid, path, start, end)


@router.get("/{pid}/conversations")
def list_conversations(pid: str, q: Optional[str] = None, limit: int = Query(100, ge=1, le=500)) -> List[Dict[str, Any]]:
    return _call(services.project_manager().conversations, pid).list(limit=limit, query=q)


@router.get("/{pid}/conversations/{cid}")
def get_conversation(pid: str, cid: str) -> Dict[str, Any]:
    conv = _call(services.project_manager().conversations, pid).get(cid)
    if conv is None:
        raise HTTPException(404, "conversation not found")
    return conv


@router.patch("/{pid}/conversations/{cid}")
def rename_conversation(pid: str, cid: str, req: RenameRequest) -> Dict[str, Any]:
    if not _call(services.project_manager().conversations, pid).rename(cid, req.title):
        raise HTTPException(404, "conversation not found")
    return {"id": cid, "title": req.title}


@router.delete("/{pid}/conversations/{cid}")
def delete_conversation(pid: str, cid: str) -> Dict[str, Any]:
    if not _call(services.project_manager().conversations, pid).delete(cid):
        raise HTTPException(404, "conversation not found")
    return {"deleted": cid}
