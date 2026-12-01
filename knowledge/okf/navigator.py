"""
OKF navigator: choose the concept files a question needs by walking the bundle.

OKF bundles are meant to be read by progressive disclosure (OKF v0.2 §8): start at the root
``index.md``, open the sections that look relevant, read the concepts they list, and follow
the concepts' Markdown links (§6). This module does that walk for the chat agent, so the
concepts that reach the answering model were *chosen by navigation*, not only guessed by a
similarity search:

1. Read the root ``index.md`` (or, where a directory has none, a listing built from the
   files, since indexes are optional in the spec).
2. Ask a small model, with a strict JSON-only prompt, which listed directories / concepts to
   open for the question. Every id it returns is checked against what was offered, against
   ``validate_concept_id`` and against ``bundle.get()``; anything else is dropped and logged
   in ``NavigationResult.rejected``. Nothing outside the bundle root is ever read.
3. Opened directories add their index entries to the next round's options; opened concepts are
   selected and add their outgoing links. Repeat until ``budget.max_depth`` rounds, the
   ``budget.max_concepts`` limit, or the model answers ``"enough": true``.
4. The existing semantic/lexical search (``agent.search_hits``) seeds the walk: its hits are
   offered in the first round and the top ``budget.seed_k`` are always kept, so a wrong first
   choice cannot strand the walk. Reasons are merged per concept (``index``, ``link from X``,
   ``search``).
5. The result carries a **knowledge brief**: the selected concepts (frontmatter summary and
   trimmed body, in the agent's ``[okf:<id>]`` block format) and short instructions derived
   from their trust tier, status and staleness, plus what is missing.

If a model call fails or returns invalid JSON twice in a row, the navigator stops and uses the
deterministic fallback (the agent's ``discover()``), with ``mode="fallback"`` and the reason in
``fallback_reason``. It never degrades silently.

Model and call options: the model id comes from ``settings.okf.navigator_model`` (default: the
small routing tier); temperature and output limit come from ``configs/inference.yaml``.
This is an application feature; Systems A-E do not use it.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.logging import get_logger
from generation.base import BaseLLMProvider, GenerationRequest
from knowledge.okf.bundle import OKFBundle, OKFPathError, validate_concept_id

logger = get_logger(__name__)

_INDEX_LINK_RX = re.compile(r"^\s*[*\-+]\s*\[([^\]]*)\]\(\s*<?([^)\s>]+)>?\s*\)\s*(?:[-–—:]\s*(.*))?$")
_JSON_RX = re.compile(r"\{.*\}", re.S)
_MAX_DESC = 160

NAV_SYSTEM_PROMPT = """You navigate an OKF knowledge base (Markdown concept files with index.md files per directory)
to find the concept documents needed to answer a QUESTION.
Reply with ONLY one JSON object and nothing else:
{"open": ["<id>", ...], "enough": false}
- "open": ids copied EXACTLY from the OPTIONS list. Directory ids end with "/". Open at most {max_open}.
- "enough": true when the concepts already opened are sufficient to answer; then "open" may be [].
Pick only what helps answer the question. Never invent ids."""


@dataclass
class NavBudget:
    max_depth: int = 3        # LLM navigation rounds below the root index
    max_concepts: int = 8     # concepts in the brief (navigation + search seeds)
    max_open: int = 4         # ids the model may open per round
    seed_k: int = 3           # search hits always kept (subject to max_concepts)
    max_options: int = 40     # options shown to the model per round
    max_concept_chars: int = 2500


@dataclass
class NavConcept:
    concept_id: str
    title: str
    type: str
    trust_tier: str
    status: str
    stale: bool
    reason: str               # primary reason: "index", "link from <id>", "search"
    reasons: List[str]
    depth: int                # navigation round it was opened in (0 = search seed)
    via: Optional[str]        # directory or concept it was reached from
    score: Optional[float] = None
    content_hash: str = ""


@dataclass
class NavStep:
    step: int                 # LLM round (0 = root/seed, before any call)
    action: str               # "index" | "open" | "link" | "search" | "auto" | "fallback"
    target: str               # directory id ("" = root) or concept id
    via: Optional[str] = None
    reason: str = ""


@dataclass
class NavCall:
    step: int
    ok: bool
    ms: float
    input_tokens: int = 0
    output_tokens: int = 0
    error: Optional[str] = None
    energy_joules: Optional[float] = None
    energy_reliability: Optional[str] = None
    cold_start: Optional[Dict[str, Any]] = None  # provider's model-load record, if this call loaded the model


@dataclass
class NavigationResult:
    question: str
    mode: str                 # "navigated" | "fallback" | "search_only" (navigation-off control, C51)
    concept_ids: List[str]
    concepts: List[NavConcept]
    steps: List[NavStep]
    calls: List[NavCall]
    rejected: List[Dict[str, str]]
    brief: str
    model_id: str
    seed_mode: str = ""
    stopped: str = ""         # "enough" | "max_depth" | "max_concepts" | "no options" | "fallback" | "navigation_off"
    fallback_reason: Optional[str] = None
    model_digest: Optional[str] = None
    total_ms: float = 0.0

    @property
    def input_tokens(self) -> int:
        return sum(c.input_tokens for c in self.calls)

    @property
    def output_tokens(self) -> int:
        return sum(c.output_tokens for c in self.calls)

    def to_dict(self) -> Dict[str, Any]:
        energies = [c.energy_joules for c in self.calls]
        return {
            "question": self.question, "mode": self.mode, "model_id": self.model_id,
            "model_digest": self.model_digest, "seed_mode": self.seed_mode, "stopped": self.stopped,
            "fallback_reason": self.fallback_reason, "concept_ids": list(self.concept_ids),
            "concepts": [asdict(c) for c in self.concepts], "steps": [asdict(s) for s in self.steps],
            "calls": [asdict(c) for c in self.calls], "rejected": list(self.rejected),
            "tokens": {"input": self.input_tokens, "output": self.output_tokens},
            "ms": round(self.total_ms, 1), "llm_ms": round(sum(c.ms for c in self.calls), 1),
            # Sum only when every call has a measured value; otherwise unavailable, never guessed.
            "energy_joules": (round(sum(energies), 3) if energies and all(e is not None for e in energies)
                              else None),
        }


@dataclass
class _Option:
    id: str                   # "dir/" for a directory, concept id otherwise
    title: str
    kind: str                 # "dir" | "concept"
    note: str = ""            # description / type / concept count
    reason: str = "index"     # reason the concept gets if chosen
    via: Optional[str] = None


class _InvalidReply(ValueError):
    pass


class OKFNavigator:
    """Progressive-disclosure walk over one bundle. See the module docstring."""

    def __init__(self, workspace, llm: BaseLLMProvider, model_id: Optional[str] = None, vector_index=None):
        from core.config import settings

        self.ws = workspace
        self.llm = llm
        self.model_id = model_id or settings.okf.navigator_model
        self.vector_index = vector_index

    @property
    def bundle(self) -> OKFBundle:
        return self.ws.bundle

    # ------------------------------------------------------------------ public

    def navigate(self, prompt: str, budget: Optional[NavBudget] = None,
                 fallback: Optional[Callable[[], Tuple[List[Tuple[str, str, Optional[float]]], str]]] = None
                 ) -> NavigationResult:
        """Walk the bundle for `prompt`. `fallback()` returns [(id, reason, score)], mode."""
        from knowledge.okf.agent import search_hits

        budget = budget or NavBudget()
        t0 = time.perf_counter()
        self._digest: Optional[str] = None
        steps: List[NavStep] = []
        calls: List[NavCall] = []
        rejected: List[Dict[str, str]] = []
        chosen: Dict[str, Dict[str, Any]] = {}  # id -> {reasons, depth, via, score}

        steps.append(NavStep(0, "index", "", None, "bundle root index.md"))
        seeds, seed_mode = search_hits(self.ws, self.vector_index, prompt, max(budget.seed_k, 1) + 2)
        seed_ids = [cid for cid, _ in seeds]
        seed_scores = dict(seeds)
        for cid in seed_ids:
            steps.append(NavStep(0, "search", cid, None, f"{seed_mode} search hit"))
        reserved = [cid for cid in seed_ids[: budget.seed_k]]

        options = self._dir_options("")
        options += [_Option(cid, self.bundle.get(cid).title, "concept",
                            self._concept_note(cid), "search", None)
                    for cid in seed_ids if cid not in {o.id for o in options}]
        opened_dirs = {""}
        stopped, fail_reason = "max_depth", None

        def room() -> int:
            return budget.max_concepts - len(set(chosen) | set(reserved))

        for depth in range(1, max(0, budget.max_depth) + 1):
            options = [o for o in options
                       if (o.id.rstrip("/") not in opened_dirs if o.kind == "dir" else o.id not in chosen)]
            if not options:
                stopped = "no options"
                break
            if room() <= 0:
                stopped = "max_concepts"
                break
            shown = options[: budget.max_options]
            try:
                picks, enough = self._ask(prompt, shown, chosen, depth, budget, calls)
            except _InvalidReply as exc:
                fail_reason = str(exc)
                break
            offered = {o.id: o for o in shown}
            nxt: List[_Option] = []
            opened_dir = False
            for raw in picks:
                opt, why = self._validate_pick(raw, offered)
                if opt is None:
                    rejected.append({"id": str(raw)[:200], "step": str(depth), "reason": why})
                    logger.info(f"OKF navigator dropped {raw!r}: {why}")
                    continue
                if opt.kind == "dir":
                    nxt += self._open_dir(opt.id.rstrip("/"), depth, opt.via, steps, opened_dirs)
                    opened_dir = True
                    continue
                if room() <= 0 and opt.id not in reserved:
                    rejected.append({"id": opt.id, "step": str(depth), "reason": "concept budget reached"})
                    continue
                self._choose(chosen, opt.id, opt.reason, depth, opt.via, seed_scores.get(opt.id))
                steps.append(NavStep(depth, "link" if opt.reason.startswith("link") else "open", opt.id, opt.via,
                                     opt.reason))
                nxt += self._link_options(opt.id)
            seen = {o.id for o in nxt}
            options = nxt + [o for o in options if o.id not in seen]  # new entries first
            # "enough" in the same reply that opens a directory is premature: the model has not
            # seen that directory's entries yet (seen live on the eih bundle, 2026-11-29).
            if enough and not opened_dir:
                stopped = "enough"
                break
        else:
            stopped = "max_depth"

        if fail_reason is not None:
            return self._fallback(prompt, budget, fallback, fail_reason, steps, calls, rejected, t0)

        for cid in reserved:  # search seeds are always kept
            if cid in chosen:
                self._choose(chosen, cid, "search", 0, None, None)  # adds the reason once
            elif len(chosen) < budget.max_concepts:
                self._choose(chosen, cid, "search", 0, None, seed_scores.get(cid))
        return self._result(prompt, "navigated", chosen, steps, calls, rejected, budget, seed_mode,
                            stopped, None, t0)

    def search_only(self, prompt: str, budget: Optional[NavBudget] = None, k: Optional[int] = None) -> NavigationResult:
        """Navigation-off control (RQ9, WORK_PLAN C51): the same bundle, no index -> concept -> link walk.

        The concepts are the top ``k`` hits of the same search that seeds ``navigate()``
        (``agent.search_hits``; lexical over the bundle files when there is no vector index, as in the
        research runs), in its order. For RQ9, ``k`` is the concept count of the navigated run of the same
        arm for the same task and trial (matched k). ``k=None`` is the documented fallback,
        ``budget.max_concepts``, which RQ9 does not use. No ``index.md`` is read, no model is called and no
        link is followed. ``brief()`` renders them with the same per-concept budget and format as a
        navigated brief; only its header line names the selection method (mode ``"search_only"``).
        """
        from knowledge.okf.agent import search_hits

        budget = budget or NavBudget()
        t0 = time.perf_counter()
        self._digest = None
        n = budget.max_concepts if k is None else max(0, min(int(k), budget.max_concepts))
        hits, seed_mode = search_hits(self.ws, self.vector_index, prompt, n) if n else ([], "lexical")
        chosen: Dict[str, Dict[str, Any]] = {}
        steps: List[NavStep] = []
        for cid, score in hits:
            self._choose(chosen, cid, "search", 0, None, score)
            steps.append(NavStep(0, "search", cid, None, f"{seed_mode} search hit"))
        return self._result(prompt, "search_only", chosen, steps, [], [], budget, seed_mode, "navigation_off",
                            None, t0)

    # ------------------------------------------------------------------ LLM round

    def _ask(self, prompt: str, shown: List[_Option], chosen: Dict[str, Dict[str, Any]], depth: int,
             budget: NavBudget, calls: List[NavCall]) -> Tuple[List[Any], bool]:
        from core.inference import inference_config

        cfg = inference_config()
        lines = []
        for o in shown:
            tag = "DIR" if o.kind == "dir" else "CONCEPT"
            src = f" (linked from {o.via})" if o.reason.startswith("link") else (" (search hit)" if o.reason == "search" else "")
            lines.append(f"- {o.id} [{tag}] {_one_line(o.title)}" + (f" - {_one_line(o.note)}" if o.note else "") + src)
        opened = "\n".join(f"- {cid}: {_one_line(self.bundle.get(cid).title)}" for cid in chosen) or "(none yet)"
        msg = (f"QUESTION: {prompt}\n\nALREADY OPENED CONCEPTS:\n{opened}\n\nOPTIONS:\n" + "\n".join(lines)
               + '\n\nReply with ONLY the JSON object {"open": [...], "enough": true|false}.')
        system = NAV_SYSTEM_PROMPT.replace("{max_open}", str(budget.max_open))
        last_error = ""
        for attempt in (1, 2):
            t = time.perf_counter()
            try:
                resp = self.llm.generate(GenerationRequest(
                    prompt=msg, model_id=self.model_id, system_prompt=system,
                    messages=[{"role": "user", "content": msg}],
                    max_tokens=cfg.max_output_tokens, temperature=cfg.temperature))
            except Exception as exc:  # noqa: BLE001 - recorded, then retried / fallback
                calls.append(NavCall(depth, False, _ms(t), error=f"call failed: {exc}"[:300]))
                last_error = f"navigator model call failed: {exc}"
                continue
            extra = resp.extra or {}
            call = NavCall(depth, True, _ms(t), resp.input_tokens or 0, resp.output_tokens or 0,
                           energy_joules=extra.get("energy_joules"),
                           energy_reliability=extra.get("energy_reliability"),
                           cold_start=extra.get("cold_start"))
            calls.append(call)
            if extra.get("model_digest"):
                self._digest = extra["model_digest"]
            try:
                picks, enough = _parse_reply(resp.text or "")
                return picks[: budget.max_open], enough
            except _InvalidReply as exc:
                call.ok, call.error = False, str(exc)
                last_error = f"invalid navigator reply: {exc}"
        raise _InvalidReply(f"{last_error} (twice, round {depth})")

    def _validate_pick(self, raw: Any, offered: Dict[str, _Option]) -> Tuple[Optional[_Option], str]:
        if not isinstance(raw, str) or not raw.strip():
            return None, "not a string id"
        s = raw.strip().strip("`'\" ")
        if s.startswith("okf:"):
            s = s[4:]
        if s.startswith("[") and s.endswith("]"):
            s = s[1:-1]
        if ".." in s.split("/") or "\\" in s:
            return None, "path traversal refused"
        is_dir = s.endswith("/") or s.endswith("/index.md") or s.endswith("/index")
        if is_dir:
            d = re.sub(r"/(index(\.md)?)?$", "", s).strip("/")
            key = d + "/"
            if key not in offered:
                return None, "directory not among the offered options"
            try:
                for part in d.split("/"):
                    validate_concept_id(part)
            except OKFPathError as exc:
                return None, str(exc)
            if not self._inside(self.bundle.root / d):
                return None, "outside the bundle root"
            return offered[key], ""
        try:
            cid = validate_concept_id(s.lstrip("/"))
        except OKFPathError as exc:
            return None, str(exc)
        if cid + "/" in offered:  # model dropped the trailing slash of a directory
            return offered[cid + "/"], ""
        if self.bundle.get(cid) is None:
            return None, "not a concept in this bundle"
        if cid not in offered:
            return None, "concept not among the offered options"
        return offered[cid], ""

    # ------------------------------------------------------------------ bundle reading

    def _inside(self, p: Path) -> bool:
        r = p.resolve()
        return r == self.bundle.root or self.bundle.root in r.parents

    def _open_dir(self, d: str, depth: int, via: Optional[str], steps: List[NavStep], opened: set) -> List[_Option]:
        """Open a directory's index; descend automatically while it lists one sub-directory only."""
        out: List[_Option] = []
        cur, hops = d, 0
        while True:
            if cur in opened:
                return out
            opened.add(cur)
            steps.append(NavStep(depth, "index" if hops == 0 else "auto", cur + "/", via if hops == 0 else
                                 (cur.rsplit("/", 1)[0] + "/"),
                                 "index.md opened" if hops == 0 else "only entry of its parent index"))
            opts = self._dir_options(cur)
            if len(opts) == 1 and opts[0].kind == "dir" and hops < 8:
                cur, hops = opts[0].id.rstrip("/"), hops + 1
                continue
            return out + opts

    def _dir_options(self, d: str) -> List[_Option]:
        """Entries of <d>/index.md; a file listing when the index is missing (indexes are optional, §8)."""
        base = (self.bundle.root / d) if d else self.bundle.root
        if not self._inside(base) or not base.is_dir():
            return []
        idx = base / "index.md"
        src = (d + "/index") if d else "index"
        opts: List[_Option] = []
        seen = set()
        if idx.is_file() and self._inside(idx):
            for line in idx.read_text(encoding="utf-8", errors="replace").splitlines():
                m = _INDEX_LINK_RX.match(line)
                if not m:
                    continue
                target, ext = self.bundle.resolve_link(src, m.group(2))
                if ext or target is None:
                    continue
                if target.endswith("/index"):
                    target = target[: -len("index")]
                if target.endswith("/"):
                    sub = target.rstrip("/")
                    if not sub or not (self.bundle.root / sub).is_dir() or not self._inside(self.bundle.root / sub):
                        continue
                    o = _Option(sub + "/", m.group(1) or sub, "dir", m.group(3) or "", "index", (d + "/") if d else "/")
                elif self.bundle.get(target):
                    o = _Option(target, self.bundle.get(target).title, "concept",
                                m.group(3) or self._concept_note(target), "index", (d + "/") if d else "/")
                else:
                    continue
                if o.id not in seen:
                    seen.add(o.id)
                    opts.append(o)
            if opts:
                return opts
        # no (usable) index: list concepts and sub-directories directly
        prefix = (d + "/") if d else ""
        subdirs, direct = set(), []
        for cid in sorted(self.bundle.concepts):
            if not cid.startswith(prefix):
                continue
            rest = cid[len(prefix):]
            if "/" in rest:
                subdirs.add(prefix + rest.split("/", 1)[0])
            else:
                direct.append(cid)
        via = (d + "/") if d else "/"
        opts = [_Option(s + "/", s.rsplit("/", 1)[-1], "dir", "", "index", via) for s in sorted(subdirs)]
        opts += [_Option(c, self.bundle.get(c).title, "concept", self._concept_note(c), "index", via) for c in direct]
        return opts

    def _link_options(self, cid: str) -> List[_Option]:
        out, seen = [], set()
        for link in self.bundle.outgoing(cid):
            if link.external or link.broken or not link.target or link.target == cid or link.target in seen:
                continue
            seen.add(link.target)
            if link.target.endswith("/"):
                sub = link.target.rstrip("/")
                if sub and (self.bundle.root / sub).is_dir():
                    out.append(_Option(sub + "/", link.text or sub, "dir", "", f"link from {cid}", cid))
            elif self.bundle.get(link.target):
                out.append(_Option(link.target, self.bundle.get(link.target).title, "concept",
                                   self._concept_note(link.target), f"link from {cid}", cid))
        return out

    def _concept_note(self, cid: str) -> str:
        c = self.bundle.get(cid)
        return f"{c.doc.type}" + (f"; {c.doc.description}" if c.doc.description else "")

    @staticmethod
    def _choose(chosen, cid, reason, depth, via, score) -> None:
        if cid in chosen:
            if reason not in chosen[cid]["reasons"]:
                chosen[cid]["reasons"].append(reason)
            return
        chosen[cid] = {"reasons": [reason], "depth": depth, "via": via, "score": score}

    # ------------------------------------------------------------------ results

    def _fallback(self, prompt, budget, fallback, why, steps, calls, rejected, t0) -> NavigationResult:
        logger.warning(f"OKF navigator falling back to search: {why}")
        if fallback is not None:
            picked, mode = fallback()
        else:
            from knowledge.okf.agent import search_hits
            hits, mode = search_hits(self.ws, self.vector_index, prompt, budget.max_concepts)
            picked = [(cid, "search", s) for cid, s in hits]
        chosen: Dict[str, Dict[str, Any]] = {}
        for cid, reason, score in picked[: budget.max_concepts]:
            if self.bundle.get(cid):
                via = reason[len("link from "):] if reason.startswith("link from ") else None
                self._choose(chosen, cid, reason, 0, via, score)
                steps.append(NavStep(0, "fallback", cid, via, reason))
        return self._result(prompt, "fallback", chosen, steps, calls, rejected, budget, mode, "fallback", why, t0)

    def _result(self, prompt, mode, chosen, steps, calls, rejected, budget, seed_mode, stopped, why, t0):
        concepts = []
        for cid, info in chosen.items():
            c = self.bundle.get(cid)
            concepts.append(NavConcept(cid, c.title, c.doc.type, c.doc.trust_tier, c.doc.status, c.doc.is_stale(),
                                       info["reasons"][0], list(info["reasons"]), info["depth"], info["via"],
                                       info["score"], c.doc.content_hash()))
        res = NavigationResult(prompt, mode, [c.concept_id for c in concepts], concepts, steps, calls, rejected,
                               "", self.model_id, seed_mode, stopped, why, getattr(self, "_digest", None))
        res.brief = self.brief(res, budget.max_concept_chars)
        res.total_ms = _ms(t0)
        return res

    def brief(self, res: NavigationResult, max_chars: int = 2500, citable: bool = True) -> str:
        """Instructions derived from the selected concepts, then one block per concept.

        ``citable=False`` (research System E+OKF) renders the same content without ``[okf:...]``
        tags: there the brief is background, and System E's gate scores citations against the
        retrieved repository evidence only.
        """
        tag = (lambda c: f"[okf:{c}]") if citable else (lambda c: f"`{c}`")
        cs = res.concepts
        auth = [c.concept_id for c in cs if c.trust_tier == "human-reviewed" and c.status != "deprecated" and not c.stale]
        dep = [c.concept_id for c in cs if c.status == "deprecated"]
        stale = [c.concept_id for c in cs if c.stale]
        weak = [c.concept_id for c in cs if c.trust_tier == "unverified" or c.status == "draft"]
        if res.mode == "search_only":  # navigation-off control (C51): the only line that differs
            lines = [f"KNOWLEDGE BRIEF (OKF search only; {len(cs)} concept(s))"]
        else:
            lines = ["KNOWLEDGE BRIEF (OKF navigation, " + ("fallback search" if res.mode == "fallback"
                                                            else "index -> concept -> link")
                     + f"; {len(cs)} concept(s))"]
        if res.mode == "fallback":
            lines.append(f"- Navigation failed ({res.fallback_reason}); these concepts come from search only.")
        if not cs:
            lines.append("- MISSING: no concept in the bundle was found for this question; rely on code evidence or "
                         "answer INSUFFICIENT EVIDENCE.")
        if auth:
            lines.append("- Authoritative (human-reviewed, current): " + ", ".join(tag(c) for c in auth))
        if dep:
            lines.append("- DEPRECATED, do not rely on them as current: " + ", ".join(tag(c) for c in dep))
        if stale:
            lines.append("- STALE (past stale_after), may be outdated: " + ", ".join(tag(c) for c in stale))
        if weak:
            lines.append("- Unverified or draft, say so if you rely on them: " + ", ".join(tag(c) for c in weak))
        if cs and not auth:
            lines.append("- No human-reviewed concept was found; check claims against the code evidence.")
        blocks = ["\n".join(lines)]
        for nc in cs:
            c = self.bundle.get(nc.concept_id)
            body = c.doc.body
            if len(body) > max_chars:
                body = body[:max_chars] + "\n[... truncated]"
            flags = [nc.trust_tier, f"status={nc.status}"] + (["STALE"] if nc.stale else [])
            blocks.append(f"### {tag(nc.concept_id)} {nc.title} ({nc.type}; {', '.join(flags)}; via {'; '.join(nc.reasons)})\n"
                          f"{c.doc.description}\n\n{body}")
        return "\n\n".join(blocks)


def _parse_reply(text: str) -> Tuple[List[Any], bool]:
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        data = json.loads(t)
    except json.JSONDecodeError:
        m = _JSON_RX.search(t)
        if not m:
            raise _InvalidReply("no JSON object in the reply")
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError as exc:
            raise _InvalidReply(f"unparseable JSON: {exc.msg}") from None
    if not isinstance(data, dict):
        raise _InvalidReply("reply is not a JSON object")
    picks = data.get("open", [])
    if not isinstance(picks, list):
        raise _InvalidReply('"open" is not a list')
    enough = data.get("enough", False)
    if not isinstance(enough, bool):
        raise _InvalidReply('"enough" is not true/false')
    return picks, enough


def _one_line(s: str) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= _MAX_DESC else s[: _MAX_DESC - 1] + "…"


def _ms(t: float) -> float:
    return round((time.perf_counter() - t) * 1000, 1)
