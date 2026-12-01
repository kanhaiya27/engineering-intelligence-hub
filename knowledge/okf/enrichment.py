"""
OKF enrichment agent: two LLM passes on top of the deterministic producer (WORK_PLAN C46).

Google's reference producer drafts a concept for every entity and then runs a second LLM pass
over authoritative documents to add citations and detail. EIH's ``producer.py`` stays
deterministic ("No LLM writes here"); this module adds the two passes on top of it, and its
output is **proposals only**:

1. **Select.** Producer-owned ``Python Module`` concepts with a thin body: no real description
   (the producer's fallback ``Python module X of owner/name.``) or a body under
   ``THIN_BODY_CHARS``. Concepts a person or an approved proposal wrote, and concepts with a
   pending enrichment proposal, are skipped.
2. **Pass 1, draft.** The model gets the concept, its AST facts and the module's source lines
   (numbered) from the pinned wave-1 checkout, read with ``git show <pinned sha>:<path>``
   (read-only; nothing is checked out or written). It drafts Purpose, Key behaviour, Inputs and
   outputs, Gotchas and Related concepts (links only to concepts the bundle has).
3. **Pass 2, cite.** The repository's own authoritative text at the same commit is crawled with
   ``git grep``: Markdown/RST/text docs (README, docs/, CHANGELOG/CHANGES/HISTORY) that mention
   the module or its public names, plus the module's docstrings. The model rewrites the draft so
   every sentence ends with ``[src:<repo>/<path>#L<a>-L<b>]`` copied from a source header.
4. **Check (deterministic).** ``CitationChecker`` keeps a sentence only if it has at least one
   citation, every citation names a file that exists at the pinned SHA with the cited line range
   inside the file **and** inside an excerpt the model was shown, and every Markdown link in it
   resolves to a concept in the bundle. Sentences that fail are dropped (never kept) and listed
   with the reason. A ``Sources`` section and the ``sources:`` frontmatter are built from the
   citations that survived; the model never writes them.
5. **Propose.** The result is filed with ``KnowledgeWorkspace.propose()`` as actor
   ``eih_enrichment/<model>``, with the checker report and the cited sources as evidence. Nothing
   reaches the bundle until a ``human:<id>`` approves it; approval sets
   ``generated.by: eih_enrichment/<model>`` and ``verified: [{by: human:<id>, at}]``, and the
   producer never overwrites such a concept (``producer.producer_may_rewrite``).

**Prompt token budget (C50, ASK_ME Q6).** Each prompt is counted with the model's own tokenizer and
chat template (``generation.tokens.ChatTokenCounter``, the counter the Ollama provider uses) before it
is sent, and must leave room for the full output limit: prompt + ``max_output_tokens`` <= ``num_ctx``
(``configs/inference.yaml``). If it does not fit, every excerpt is cut to its first *L* lines, with
the largest *L* that fits (binary search), so the longest excerpt (the module source) is cut first.
The excerpts actually shown, not the planned ones, are what the checker accepts citations from.
If no *L* fits, or the prompt cannot be counted, the concept fails without a model call.

**Cited-range width cap (C50, ASK_ME Q6).** A ``[src:...]`` tag may cover at most
``max_citation_lines`` lines (``EIH_OKF_ENRICHMENT_MAX_CITATION_LINES``, default 40). A wider tag is
rejected, not split (a split range would not be more specific), so its sentence is dropped. Every
rejection is listed in the concept's check report and in the run report's ``width_rejections``.
**C50a:** in pass 2 the module source (code and docstring excerpts) is shown in consecutive blocks of at
most ``max_citation_lines`` lines, each with its own ``[src:…#La-Lb]`` header, so a header the model copies
is already within the cap (the 2026-12-01 dry run showed the 7B copying a whole ``#L1-L400`` header). A
citation is accepted if every cited line was shown, also across two adjacent blocks; the cap still applies.

Model and call options: the fixed model in ``configs/inference.yaml`` (the 7B); temperature and
output limit from that file only. Tokens and latency are logged per concept; GPU energy per batch
with ``NvmlEnergyMeter`` (counter read at batch start and end only, never polled). With the
default batch size of 1 a batch is one concept.

**Contamination guard (research-critical).** Enrichment reads only the bundle and the pinned
repository checkouts. It never imports or reads EIH's benchmark package or data (questions,
answers, retrieval labels, splits); ``_guard_path`` refuses any path inside it, and a test fails
if this module imports or names it.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import time
import uuid
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from core.logging import get_logger
from generation.base import BaseLLMProvider, GenerationRequest
from generation.tokens import ChatTokenCounter
from knowledge.okf.bundle import OKFBundle
from knowledge.okf.collaboration import PENDING, CollaborationError, KnowledgeWorkspace
from knowledge.okf.document import OKFDocument, utc_now_iso
from knowledge.okf.producer import PRODUCER

logger = get_logger(__name__)

ENRICHER = "eih_enrichment"
THIN_BODY_CHARS = 300
SUPPORTED_TYPES = ("Python Module",)
MAX_CODE_LINES = 400        # module lines shown in pass 1 (and citable)
MAX_DOC_EXCERPTS = 4
DOC_WINDOW = (8, 12)        # lines before / after a doc hit
MAX_TERMS = 8
DOC_GLOBS = ("*.md", "*.rst", "*.txt")
DEFAULT_MAX_CITATION_LINES = 40  # widest cited range accepted; overridable (core.config OKFSettings)
MODULE_SOURCE_KINDS = ("code", "docstring")  # excerpts of the module itself; split into cap-sized blocks (C50a)

# The project's benchmark package (questions, answers, retrieval labels, splits): never read.
_FORBIDDEN_DIR = "benchmark"

SECTIONS = ("Purpose", "Key behaviour", "Inputs and outputs", "Gotchas", "Related concepts")
_SRC_RX = re.compile(r"\[src:([A-Za-z0-9_.\-]+)/([^\]#\s]+)#L(\d+)-L(\d+)\]")
_LINK_RX = re.compile(r"(?<!!)\[([^\]]*)\]\(\s*<?([^)\s>]+)>?\s*\)")
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")
# The producer's fallback for a module without a docstring, optionally followed by the AST
# summary it adds for index.md ("Defines 2 classes (A, B) and 3 functions (f, g, h).").
_FALLBACK_DESC = re.compile(r"^Python module \S+ of \S+/\S+\.(?: Defines .+\.)?$")

DRAFT_SYSTEM = """You document one Python module for an engineering knowledge base.
Write ONLY these Markdown sections, in this order, each starting with its heading line:
# Purpose
# Key behaviour
# Inputs and outputs
# Gotchas
# Related concepts
Rules: state only what the SOURCE CODE shows; short plain sentences; no code blocks.
Under "Related concepts" write list items "* [title](/<concept id>.md) - <one-sentence relation>" using ONLY ids
from the RELATED CANDIDATES list. If a section has nothing true to say, write "None." under it."""

CITE_SYSTEM = """You add citations to a draft knowledge-base page.
Rewrite the DRAFT with the same five headings (# Purpose, # Key behaviour, # Inputs and outputs, # Gotchas,
# Related concepts). End EVERY sentence and list item with one or more source tags copied EXACTLY from a
SOURCES header, e.g. [src:flask/src/flask/views.py#L10-L24]. You may narrow a tag's line range to the lines
that support the sentence, but only inside that source's range.
Remove any sentence that no source supports. You may add detail that a source states. Do not write a Sources
section. Do not invent tags, files, line numbers or concept ids."""


def cite_system(max_citation_lines: Optional[int]) -> str:
    """The pass-2 system prompt, with the width rule when a cap is set."""
    if not max_citation_lines:
        return CITE_SYSTEM
    return (CITE_SYSTEM + f"\nEach tag may cover at most {max_citation_lines} lines: narrow every tag to the few lines "
            "that support its sentence. A wider tag is rejected and its sentence removed.")


class ContaminationError(RuntimeError):
    """Enrichment tried to read EIH's benchmark data."""


class PromptBudgetError(RuntimeError):
    """A prompt cannot be made to fit num_ctx - max_output_tokens, or cannot be counted."""


def _guard_path(path: Path, project_root: Optional[Path]) -> Path:
    """Refuse any path inside the project's benchmark package (questions, answers, labels)."""
    p = Path(path).resolve()
    if project_root is not None:
        forbidden = (Path(project_root) / _FORBIDDEN_DIR).resolve()
        if p == forbidden or forbidden in p.parents:
            raise ContaminationError(f"enrichment must not read {p}")
    return p


def enrichment_actor(model_id: str) -> str:
    return f"{ENRICHER}/{re.sub(r'[^A-Za-z0-9_.-]', '-', model_id)}"


# ---------------------------------------------------------------------- pinned sources


class PinnedSource:
    """Read-only view of one repository at its pinned commit (``git show`` / ``git grep``)."""

    def __init__(self, repo_id: str, repo_dir: Path, sha: str, project_root: Optional[Path] = None):
        self.repo_id = repo_id
        self.repo_dir = _guard_path(repo_dir, project_root)
        self.sha = sha
        self._lines: Dict[str, Optional[List[str]]] = {}

    def _git(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(self.repo_dir), *args], capture_output=True)

    def lines(self, path: str) -> Optional[List[str]]:
        """The file's lines at the pinned SHA, or None if it does not exist there."""
        if not _safe_rel(path):
            return None
        if path not in self._lines:
            r = self._git("show", f"{self.sha}:{path}")
            self._lines[path] = r.stdout.decode("utf-8", errors="replace").splitlines() if r.returncode == 0 else None
        return self._lines[path]

    def grep(self, terms: Sequence[str]) -> List[Tuple[str, int, str]]:
        """(path, line, term) for every doc line at the pinned SHA that mentions a term."""
        if not terms:
            return []
        args = ["grep", "-n", "-I", "-F", "-i"]
        for t in terms:
            args += ["-e", t]
        r = self._git(*args, self.sha, "--", *DOC_GLOBS)
        hits = []
        for raw in r.stdout.decode("utf-8", errors="replace").splitlines():
            parts = raw.split(":", 3)  # <sha>:<path>:<line>:<text>
            if len(parts) < 4 or not parts[2].isdigit():
                continue
            path, line, text = parts[1], int(parts[2]), parts[3].lower()
            if _is_test_path(path) or not _safe_rel(path):
                continue
            for t in terms:
                if t.lower() in text:
                    hits.append((path, line, t))
        return hits


def _safe_rel(path: str) -> bool:
    p = PurePosixPath(path)
    return bool(path) and not p.is_absolute() and ".." not in p.parts and "\\" not in path and ":" not in path


def _is_test_path(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return any(p in ("tests", "test", "testing") for p in parts[:-1])


@dataclass
class SourceSpan:
    """An excerpt the model was shown; citations must fall inside one."""

    repo: str
    path: str
    start: int
    end: int
    kind: str  # code | docstring | doc | changelog

    @property
    def ref(self) -> str:
        return f"{self.repo}/{self.path}#L{self.start}-L{self.end}"

    def contains(self, repo: str, path: str, a: int, b: int) -> bool:
        return repo == self.repo and path == self.path and self.start <= a <= b <= self.end


def code_blocks(span: SourceSpan, size: Optional[int]) -> List[SourceSpan]:
    """Split an excerpt into consecutive blocks of at most ``size`` lines (C50a).

    Pass 2 shows each block under its own ``[src:…#La-Lb]`` header, so a header the model copies is
    already no wider than the citation cap. Blocks are contiguous and cover the span exactly; only the
    last one may be shorter. ``size`` None (no cap) keeps the span whole.
    """
    if not size or span.end - span.start + 1 <= size:
        return [span]
    return [replace(span, start=a, end=min(a + size - 1, span.end)) for a in range(span.start, span.end + 1, size)]


def _covered(spans: Sequence[SourceSpan], repo: str, path: str, a: int, b: int) -> bool:
    """True if lines a..b of repo/path were all shown: inside one span, or across contiguous/overlapping
    spans of that file (e.g. two adjacent code blocks). For a single excerpt this is ``SourceSpan.contains``."""
    ivs = sorted((s.start, s.end) for s in spans if s.repo == repo and s.path == path)
    merged: List[List[int]] = []
    for s, e in ivs:
        if merged and s <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return any(s <= a <= b <= e for s, e in merged)


# ---------------------------------------------------------------------- checker


TOO_WIDE = "too wide"


@dataclass
class CheckReport:
    kept: int = 0
    dropped: List[Dict[str, str]] = field(default_factory=list)
    citations: List[str] = field(default_factory=list)  # distinct valid refs, in order of use
    # Every [src:] tag the checker evaluated: {ref, lines, section, problem (None if valid)}. A sentence's
    # tags are all evaluated, so the invalid-tag count is complete, not only each sentence's first failure.
    tags: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def width_rejections(self) -> List[Dict[str, Any]]:
        return [t for t in self.tags if t["problem"] and t["problem"].startswith(TOO_WIDE)]

    def to_dict(self) -> Dict[str, Any]:
        return {"kept_sentences": self.kept, "dropped_sentences": self.dropped, "citations": self.citations,
                "citation_tags": self.tags, "tags_total": len(self.tags),
                "tags_invalid": sum(1 for t in self.tags if t["problem"]),
                "tags_too_wide": len(self.width_rejections),
                "tags_whole_block": sum(1 for t in self.tags if t.get("whole_block") and not t["problem"])}


class CitationChecker:
    """Deterministic check of an enriched body. Drops every sentence that fails; keeps none that do."""

    def __init__(self, sources: Dict[str, PinnedSource], bundle: OKFBundle, offered: Sequence[SourceSpan],
                 trusted_links: Iterable[str] = (), max_lines: Optional[int] = None):
        self.sources = sources
        self.bundle = bundle
        self.offered = list(offered)
        # Links the producer already derived from the code (e.g. "Depends on"); a related-concept
        # item pointing at one of them is deterministic evidence even without a [src:] tag.
        self.trusted_links = set(trusted_links)
        self.max_lines = max_lines  # None: no width cap

    def citation_problem(self, repo: str, path: str, a: int, b: int) -> Optional[str]:
        src = self.sources.get(repo)
        if src is None:
            return f"unknown repository '{repo}'"
        lines = src.lines(path)
        if lines is None:
            return f"{repo}/{path} does not exist at {src.sha[:12]}"
        if a < 1 or b < a or b > len(lines):
            return f"lines {a}-{b} outside {repo}/{path} (1-{len(lines)}) at {src.sha[:12]}"
        if self.max_lines and b - a + 1 > self.max_lines:
            return f"{TOO_WIDE}: {repo}/{path}#L{a}-L{b} covers {b - a + 1} lines > max {self.max_lines}"
        if not _covered(self.offered, repo, path, a, b):
            return f"{repo}/{path}#L{a}-L{b} is not inside any excerpt the model was shown"
        return None

    def is_whole_block(self, repo: str, path: str, a: int, b: int) -> bool:
        """True if lines a..b are exactly one excerpt/block as shown (e.g. a copied ``[src:]`` header, C51)."""
        return any(s.repo == repo and s.path == path and (s.start, s.end) == (a, b) for s in self.offered)

    def link_problem(self, concept_id: str, target: str) -> Tuple[Optional[str], Optional[str]]:
        resolved, external = self.bundle.resolve_link(concept_id, target)
        if external:
            return f"external link '{target}' (only bundle concepts may be linked)", None
        if resolved is None or resolved.endswith("/") or self.bundle.get(resolved) is None:
            return f"link '{target}' does not resolve to a concept in the bundle", None
        return None, resolved

    def check_sentence(self, concept_id: str, sentence: str, related: bool,
                       tags: Optional[List[Dict[str, Any]]] = None, section: str = "") -> Tuple[Optional[str], List[str]]:
        refs: List[str] = []
        first: Optional[str] = None
        for m in _SRC_RX.finditer(sentence):
            repo, path, a, b = m.group(1), m.group(2), int(m.group(3)), int(m.group(4))
            why = self.citation_problem(repo, path, a, b)
            if tags is not None:
                tags.append({"ref": f"{repo}/{path}#L{a}-L{b}", "lines": b - a + 1, "section": section,
                             "problem": why, "whole_block": self.is_whole_block(repo, path, a, b)})
            if why:
                first = first or why
            else:
                refs.append(f"{repo}/{path}#L{a}-L{b}")
        if first:
            return f"invalid citation: {first}", []
        if "[src:" in _SRC_RX.sub("", sentence):
            return "malformed citation tag", []
        targets = []
        for m in _LINK_RX.finditer(_SRC_RX.sub("", sentence)):
            why, resolved = self.link_problem(concept_id, m.group(2))
            if why:
                return why, []
            targets.append(resolved)
        if not refs:
            if related and targets and all(t in self.trusted_links for t in targets):
                return None, []
            return "no citation", []
        return None, refs

    def clean(self, concept_id: str, sections: Dict[str, str]) -> Tuple[Dict[str, List[str]], CheckReport]:
        """Return {section: [kept lines]} and the report."""
        rep = CheckReport()
        out: Dict[str, List[str]] = {}
        for name in SECTIONS:
            kept_lines: List[str] = []
            for line in sections.get(name, "").splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                m = re.match(r"^([*\-+]|\d+\.)\s+", stripped)
                bullet = m.group(0) if m else ""
                text = stripped[len(bullet):]
                kept = []
                for sent in _sentences(text):
                    if _strip_cites(sent).strip().rstrip(".").lower() in ("none", "n/a", ""):
                        continue
                    first_tag = len(rep.tags)
                    why, refs = self.check_sentence(concept_id, sent, related=name == "Related concepts",
                                                    tags=rep.tags, section=name)
                    for t in rep.tags[first_tag:]:  # a valid tag counts as accepted only if its sentence is kept
                        t["sentence_kept"] = why is None
                    if why:
                        rep.dropped.append({"section": name, "sentence": sent[:500], "reason": why})
                        continue
                    kept.append(sent)
                    rep.kept += 1
                    for r in refs:
                        if r not in rep.citations:
                            rep.citations.append(r)
                if kept:
                    kept_lines.append(("* " if bullet else "") + " ".join(kept))
            if kept_lines:
                out[name] = kept_lines
        return out, rep


def _strip_cites(s: str) -> str:
    return _SRC_RX.sub("", s)


def _sentences(text: str) -> List[str]:
    """Split prose into sentences; a fragment made only of citation tags joins the previous one."""
    out: List[str] = []
    for frag in _SENT_SPLIT.split(text.strip()):
        frag = frag.strip()
        if not frag:
            continue
        if out and not _strip_cites(frag).strip(" .;,"):
            out[-1] = f"{out[-1]} {frag}"
        else:
            out.append(frag)
    return out


def split_sections(text: str) -> Dict[str, str]:
    """Parse the model's Markdown into the five known sections (other headings are ignored)."""
    text = re.sub(r"^```[a-zA-Z]*\s*$", "", text or "", flags=re.M)
    wanted = {s.lower(): s for s in SECTIONS}
    wanted.update({"key behavior": "Key behaviour", "inputs/outputs": "Inputs and outputs",
                   "inputs & outputs": "Inputs and outputs", "related": "Related concepts"})
    cur: Optional[str] = None
    out: Dict[str, List[str]] = {}
    for line in text.splitlines():
        h = re.match(r"^\s*#{1,6}\s*(.+?)\s*:?\s*$", line)
        if h:
            cur = wanted.get(h.group(1).strip().lower())
            continue
        if cur:
            out.setdefault(cur, []).append(line)
    return {k: "\n".join(v).strip() for k, v in out.items()}


# ---------------------------------------------------------------------- records


@dataclass
class ConceptRecord:
    concept_id: str
    status: str  # proposed | dry_run | skipped | failed | nothing_kept
    reason: str = ""
    batch: Optional[int] = None
    draft_input_tokens: int = 0
    draft_output_tokens: int = 0
    cite_input_tokens: int = 0
    cite_output_tokens: int = 0
    draft_ms: float = 0.0
    cite_ms: float = 0.0
    check: Optional[Dict[str, Any]] = None
    proposal_id: Optional[str] = None
    model_digest: Optional[str] = None
    # {"draft": {...}, "cite": {...}}: budget, counted tokens before/after trimming, line cap applied.
    budget: Optional[Dict[str, Any]] = None


@dataclass
class EnrichmentRun:
    run_id: str
    bundle: str
    model: str
    actor: str
    started_at: str
    machine_id: str
    dry_run: bool
    types: List[str]
    limit: Optional[int]
    batch_size: int
    finished_at: Optional[str] = None
    model_digest: Optional[str] = None
    prompt_budget_tokens: Optional[int] = None   # num_ctx - max_output_tokens
    max_citation_lines: Optional[int] = None
    concepts: List[ConceptRecord] = field(default_factory=list)
    batches: List[Dict[str, Any]] = field(default_factory=list)  # {batch, concepts, energy (NVML), duration_s}

    @property
    def width_rejections(self) -> List[Dict[str, Any]]:
        """Every citation rejected for exceeding max_citation_lines, with its concept (the run log)."""
        out = []
        for c in self.concepts:
            for t in (c.check or {}).get("citation_tags", []):
                if t["problem"] and t["problem"].startswith(TOO_WIDE):
                    out.append({"concept_id": c.concept_id, **t})
        return out

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        by = {}
        for c in self.concepts:
            by[c.status] = by.get(c.status, 0) + 1
        d["summary"] = by
        d["width_rejections"] = self.width_rejections
        d["citation_widths"] = citation_width_metrics([asdict(c) for c in self.concepts])
        return d


def _quantile(xs: List[int], q: float) -> float:
    """Linear-interpolation quantile of sorted xs (numpy's default 'linear' method)."""
    pos = (len(xs) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    return float(xs[lo] + (xs[hi] - xs[lo]) * (pos - lo))


def citation_width_metrics(concepts: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """RQ9 citation-precision metrics over a run's concept records (C51, decided 2026-12-01).

    Unit: an accepted citation = a distinct valid ``[src:]`` range in a kept sentence, per concept
    (``check.citations``; the unit of the C50a dry-run README: 71 accepted, 38 whole-block in
    ``blocks_20``). Reports the distribution of their widths in lines, how many are exactly the cap
    width, and the share that equal one whole block as shown (a copied header: "somewhere in this
    block", not line-precise). Whole-block comes from the tag records' ``whole_block`` flag; reports
    written before C51 have none, so it is recomputed from the concept's ``budget.cite.spans_shown``
    (``source`` says which). Works on a saved run report's ``concepts``.
    """
    widths: List[int] = []
    whole = 0
    legacy = False
    for c in concepts:
        check = c.get("check") or {}
        flags: Dict[str, bool] = {}
        for t in check.get("citation_tags") or []:
            if "whole_block" in t and not t.get("problem"):
                flags[t["ref"]] = bool(t["whole_block"])
        shown = set(((c.get("budget") or {}).get("cite") or {}).get("spans_shown") or [])
        for ref in check.get("citations") or []:
            m = re.search(r"#L(\d+)-L(\d+)$", ref)
            if not m:
                continue
            widths.append(int(m.group(2)) - int(m.group(1)) + 1)
            if ref in flags:
                whole += int(flags[ref])
            else:
                legacy = True
                whole += int(ref in shown)
    xs = sorted(widths)
    out: Dict[str, Any] = {"accepted": len(xs), "whole_block": whole,
                           "whole_block_share": round(whole / len(xs), 4) if xs else None,
                           "source": "recomputed from spans_shown (pre-C51 report)" if legacy else "tag records"}
    if xs:
        out.update({"min": xs[0], "q1": _quantile(xs, 0.25), "median": _quantile(xs, 0.5),
                    "q3": _quantile(xs, 0.75), "max": xs[-1], "width_counts": {str(w): xs.count(w) for w in sorted(set(xs))}})
    return out


# ---------------------------------------------------------------------- enricher


class OKFEnricher:
    """Select thin producer concepts, draft (pass 1), cite (pass 2), check, propose."""

    def __init__(self, workspace: KnowledgeWorkspace, llm: BaseLLMProvider, sources: Dict[str, PinnedSource],
                 model_id: Optional[str] = None, project_root: Optional[Path] = None, meter_factory=None,
                 machine_id: str = "", token_counter=None,
                 max_citation_lines: Optional[int] = DEFAULT_MAX_CITATION_LINES):
        from core.inference import inference_config

        self.ws = workspace
        self.llm = llm
        self.sources = sources
        self.cfg = inference_config()
        self.model_id = model_id or self.cfg.fixed_model
        self.actor = enrichment_actor(self.model_id)
        self.project_root = project_root
        self.meter_factory = meter_factory
        self.machine_id = machine_id
        # Real tokenizer by default; anything with .count(model_id, messages) -> Optional[int].
        self.token_counter = token_counter if token_counter is not None else ChatTokenCounter()
        self.prompt_budget = self.cfg.num_ctx - self.cfg.max_output_tokens
        if self.prompt_budget <= 0:
            raise ValueError(f"num_ctx {self.cfg.num_ctx} leaves no room for {self.cfg.max_output_tokens} output tokens")
        self.max_citation_lines = max_citation_lines
        self._digest: Optional[str] = None

    @property
    def bundle(self) -> OKFBundle:
        return self.ws.bundle

    # ------------------------------------------------------------------ selection

    def thin_reason(self, concept) -> Optional[str]:
        d = concept.doc
        desc = (d.description or "").strip()
        if not desc or _FALLBACK_DESC.match(desc):
            return "no description"
        if len(d.body) < THIN_BODY_CHARS:
            return f"body under {THIN_BODY_CHARS} characters"
        return None

    def select(self, types: Sequence[str] = SUPPORTED_TYPES, limit: Optional[int] = None,
               concept_ids: Optional[Sequence[str]] = None) -> Tuple[List[Tuple[str, str]], List[ConceptRecord]]:
        pending = {p.concept_id for p in self.ws.list_proposals(status=PENDING)
                   if p.proposed_by.startswith(ENRICHER + "/")}
        unsupported = [t for t in types if t not in SUPPORTED_TYPES]
        if unsupported:
            raise ValueError(f"enrichment supports only {list(SUPPORTED_TYPES)}, not {unsupported}")
        picked: List[Tuple[str, str]] = []
        skipped: List[ConceptRecord] = []
        for cid in sorted(self.bundle.concepts):
            c = self.bundle.get(cid)
            if c.doc.type not in types or (concept_ids is not None and cid not in concept_ids):
                continue
            if not (c.doc.generated_by or "").startswith(PRODUCER + "/") or c.doc.frontmatter.get("verified"):
                continue  # only the producer's own, unreviewed text is enriched
            why = self.thin_reason(c)
            if not why:
                continue
            if cid in pending:
                skipped.append(ConceptRecord(cid, "skipped", "an enrichment proposal is already pending"))
                continue
            picked.append((cid, why))
            if limit is not None and len(picked) >= limit:
                break
        return picked, skipped

    # ------------------------------------------------------------------ run

    def run(self, types: Sequence[str] = SUPPORTED_TYPES, limit: Optional[int] = None, dry_run: bool = False,
            batch_size: int = 1, concept_ids: Optional[Sequence[str]] = None) -> EnrichmentRun:
        picked, skipped = self.select(types, limit, concept_ids)
        run = EnrichmentRun(run_id=uuid.uuid4().hex[:12], bundle=self.ws.name, model=self.model_id,
                            actor=self.actor, started_at=utc_now_iso(), machine_id=self.machine_id,
                            dry_run=dry_run, types=list(types), limit=limit, batch_size=max(1, batch_size),
                            prompt_budget_tokens=self.prompt_budget, max_citation_lines=self.max_citation_lines)
        run.concepts.extend(skipped)
        for b, start in enumerate(range(0, len(picked), run.batch_size)):
            chunk = picked[start:start + run.batch_size]
            t0 = time.perf_counter()
            meter = self.meter_factory() if self.meter_factory else None
            records: List[ConceptRecord] = []
            if meter is not None:
                with meter:
                    records = [self.enrich_one(cid, why, dry_run) for cid, why in chunk]
                m = meter.result
                energy = m.to_dict() if m is not None else None
            else:
                records = [self.enrich_one(cid, why, dry_run) for cid, why in chunk]
                energy = None
            for r in records:
                r.batch = b
                run.model_digest = run.model_digest or r.model_digest
            run.concepts.extend(records)
            run.batches.append({"batch": b, "concepts": [cid for cid, _ in chunk],
                                "duration_s": round(time.perf_counter() - t0, 3),
                                "energy": energy if energy is not None else {"method": "unavailable",
                                                                             "energy_j": None}})
        run.finished_at = utc_now_iso()
        self._record(run)
        return run

    def _record(self, run: EnrichmentRun) -> Path:
        """Run report outside the bundle (state dir) + one audit entry. The bundle is not written."""
        out = self.ws.state_dir / "enrichment_runs"
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"{run.started_at[:10]}_{run.run_id}.json"
        path.write_text(json.dumps(run.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        self.ws._audit("enrichment_run", self.actor, {
            "run_id": run.run_id, "dry_run": run.dry_run, "model": run.model, "model_digest": run.model_digest,
            "concepts": [c.concept_id for c in run.concepts if c.status in ("proposed", "dry_run")],
            "summary": run.to_dict()["summary"], "report": path.name,
            "max_citation_lines": run.max_citation_lines, "citation_width_rejections": len(run.width_rejections)})
        for w in run.width_rejections:
            logger.info(f"enrichment {run.run_id}: rejected {w['ref']} in {w['concept_id']} ({w['problem']})")
        return path

    # ------------------------------------------------------------------ one concept

    def enrich_one(self, concept_id: str, why_thin: str, dry_run: bool = False) -> ConceptRecord:
        rec = ConceptRecord(concept_id, "failed")
        c = self.bundle.get(concept_id)
        eih = c.doc.frontmatter.get("eih") or {}
        repo_id = next((t for t in c.doc.tags if t in self.sources), None)
        src = self.sources.get(repo_id) if repo_id else None
        path = eih.get("path")
        if src is None or not path:
            rec.status, rec.reason = "skipped", "no pinned checkout for this concept's repository"
            return rec
        if eih.get("commit") and eih["commit"] != src.sha:
            rec.status, rec.reason = "skipped", f"concept commit {eih['commit'][:12]} != pinned {src.sha[:12]}"
            return rec
        lines = src.lines(path)
        if lines is None:
            rec.status, rec.reason = "skipped", f"{path} not found at the pinned commit"
            return rec
        if not lines:  # nothing to describe or cite (found 2026-12-01: an empty __init__.py crashed pass 1)
            rec.status, rec.reason = "skipped", f"{path} is empty at the pinned commit"
            return rec
        base_hash = c.doc.content_hash()

        code_span = SourceSpan(repo_id, path, 1, max(1, min(len(lines), MAX_CODE_LINES)), "code")
        facts, terms, doc_spans = _ast_facts(repo_id, path, lines)
        related = self._related_candidates(concept_id, repo_id)
        cite_sys = cite_system(self.max_citation_lines)
        rec.budget = {}
        try:
            draft_prompt, shown, rec.budget["draft"] = self._fit(
                DRAFT_SYSTEM, lambda sp: self._draft_prompt(c, facts, sp[0], lines, related), [code_span])
            code_span = shown[0]  # pass 2 shows (at most) the code lines pass 1 saw
            draft, r1 = self._call(DRAFT_SYSTEM, draft_prompt)
            rec.draft_input_tokens, rec.draft_output_tokens, rec.draft_ms = r1
            planned = [code_span] + doc_spans + self._doc_excerpts(src, terms)
            # C50a: the module source (code and docstring excerpts) goes to pass 2 in blocks of at most
            # max_citation_lines lines, each with its own [src:…#La-Lb] header; the budget cuts first, then
            # splits, then counts (so the headers are counted). Doc-file excerpts are not module source: kept whole.
            cite_prompt, spans, rec.budget["cite"] = self._fit(
                cite_sys, lambda sp: self._cite_prompt(c, draft, sp, src), planned,
                expand=self._module_blocks)
            cited, r2 = self._call(cite_sys, cite_prompt)
            rec.cite_input_tokens, rec.cite_output_tokens, rec.cite_ms = r2
        except PromptBudgetError as exc:
            rec.reason = f"over token budget: {exc}"[:300]
            rec.model_digest = self._digest
            return rec
        except Exception as exc:  # noqa: BLE001 - recorded per concept, the run continues
            rec.reason = f"model call failed: {exc}"[:300]
            rec.model_digest = self._digest
            return rec
        rec.model_digest = self._digest

        trusted = {l.target for l in self.bundle.outgoing(concept_id) if l.target}
        # `spans` are the excerpts as actually shown (after any budget trim): citations must fall inside them.
        checker = CitationChecker(self.sources, self.bundle, spans, trusted_links=trusted,
                                  max_lines=self.max_citation_lines)
        kept, report = checker.clean(concept_id, split_sections(cited))
        rec.check = report.to_dict()
        if not report.kept or not any(k != "Related concepts" for k in kept):
            rec.status, rec.reason = "nothing_kept", "no sentence passed the citation check"
            return rec

        fm, body = self._compose(c, kept, report, src)
        if dry_run:
            rec.status, rec.reason = "dry_run", why_thin
            return rec
        evidence = [{"src": ref, "resource": _blob_url(c, ref, src)} for ref in report.citations]
        evidence.append({"checker": report.to_dict(), "pass1_model": self.model_id, "model_digest": rec.model_digest})
        try:
            p = self.ws.propose(
                kind="update", concept_id=concept_id, frontmatter=fm, body=body,
                rationale=(f"Enrichment ({why_thin}): two-pass draft from the source at {src.sha[:12]}, "
                           f"{report.kept} sentences kept with checked citations, "
                           f"{len(report.dropped)} dropped by the citation checker."),
                actor=self.actor, base_hash=base_hash, evidence=evidence)
        except CollaborationError as exc:
            rec.reason = f"proposal refused: {exc}"
            return rec
        rec.status, rec.proposal_id, rec.reason = "proposed", p.id, why_thin
        return rec

    # ------------------------------------------------------------------ token budget

    def _count(self, system: str, prompt: str) -> int:
        """Exact prompt tokens as the provider sends them: [system, user] with the chat template."""
        n = self.token_counter.count(self.model_id, [{"role": "system", "content": system},
                                                     {"role": "user", "content": prompt}])
        if n is None:
            raise PromptBudgetError(f"no tokenizer for {self.model_id}: refusing to send a prompt that cannot be counted")
        return int(n)

    def _module_blocks(self, spans: Sequence[SourceSpan]) -> List[SourceSpan]:
        """Code and docstring excerpts split into blocks of at most max_citation_lines lines (C50a)."""
        return [b for s in spans
                for b in (code_blocks(s, self.max_citation_lines) if s.kind in MODULE_SOURCE_KINDS else [s])]

    def _fit(self, system: str, build: Callable[[List[SourceSpan]], str], spans: List[SourceSpan],
             expand: Optional[Callable[[List[SourceSpan]], List[SourceSpan]]] = None
             ) -> Tuple[str, List[SourceSpan], Dict[str, Any]]:
        """Return (prompt, spans as shown, budget record) with prompt tokens <= self.prompt_budget.

        If the full prompt is too long, every span is cut to its first L lines, with the largest L that
        fits (binary search; tokens grow with L). Raises PromptBudgetError if even L = 1 does not fit.
        ``expand`` maps the (cut) spans to the spans actually rendered, e.g. the code excerpt split into
        40-line blocks (C50a); ``build`` gets the expanded spans, so every block header is counted.
        """
        expand = expand or (lambda s: s)
        planned = expand(spans)
        full = build(planned)
        n_full = self._count(system, full)
        info: Dict[str, Any] = {"budget_tokens": self.prompt_budget, "max_output_tokens": self.cfg.max_output_tokens,
                                "num_ctx": self.cfg.num_ctx, "tokens_full": n_full, "tokens_sent": n_full,
                                "trimmed": False, "line_cap": None,
                                "spans_planned": [s.ref for s in planned], "spans_shown": [s.ref for s in planned]}
        if n_full <= self.prompt_budget:
            return full, planned, info

        def capped(cap: int) -> List[SourceSpan]:
            return [replace(s, end=min(s.end, s.start + cap - 1)) for s in spans]

        lo, hi = 1, max(s.end - s.start + 1 for s in spans) - 1
        best: Optional[Tuple[int, str, List[SourceSpan], int]] = None
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = expand(capped(mid))
            prompt = build(cand)
            n = self._count(system, prompt)
            if n <= self.prompt_budget:
                best, lo = (mid, prompt, cand, n), mid + 1
            else:
                hi = mid - 1
        if best is None:
            raise PromptBudgetError(f"prompt is {n_full} tokens and does not fit {self.prompt_budget} "
                                    f"(num_ctx {self.cfg.num_ctx} - output {self.cfg.max_output_tokens}) "
                                    "even with every excerpt cut to one line")
        cap, prompt, shown, n = best
        info.update(tokens_sent=n, trimmed=True, line_cap=cap, spans_shown=[s.ref for s in shown])
        logger.info(f"enrichment budget: prompt {n_full} -> {n} tokens (excerpts cut to {cap} lines)")
        return prompt, shown, info

    # ------------------------------------------------------------------ prompts

    def _related_candidates(self, concept_id: str, repo_id: str, limit: int = 25) -> List[Tuple[str, str]]:
        """Concepts the draft may link to: the producer's own links, then the repository's modules."""
        out: List[Tuple[str, str]] = []
        seen = {concept_id}
        for l in self.bundle.outgoing(concept_id):
            if l.target and l.target not in seen and self.bundle.get(l.target):
                out.append((l.target, self.bundle.get(l.target).title))
                seen.add(l.target)
        prefix = f"code/{repo_id}/"
        for cid in sorted(self.bundle.concepts):
            if len(out) >= limit:
                break
            if cid.startswith(prefix) and cid not in seen:
                out.append((cid, self.bundle.get(cid).title))
                seen.add(cid)
        return out

    def _draft_prompt(self, c, facts: str, span: SourceSpan, lines: List[str],
                      related: List[Tuple[str, str]]) -> str:
        numbered = "\n".join(f"{i:>4}| {lines[i - 1]}" for i in range(span.start, span.end + 1))
        more = f"\n(file continues to line {len(lines)}; not shown)" if len(lines) > span.end else ""
        rel = "\n".join(f"- /{cid}.md : {t}" for cid, t in related) or "(none)"
        return (f"CONCEPT {c.id} (type {c.doc.type})\nCURRENT TEXT:\n{c.doc.body.strip()}\n\n"
                f"AST FACTS:\n{facts}\n\nSOURCE CODE ({span.repo}/{span.path}, lines {span.start}-{span.end}):\n"
                f"{numbered}{more}\n\nRELATED CANDIDATES:\n{rel}\n\nWrite the five sections now.")

    def _doc_excerpts(self, src: PinnedSource, terms: List[str]) -> List[SourceSpan]:
        by_file: Dict[str, List[Tuple[int, str]]] = {}
        for path, line, term in src.grep(terms):
            by_file.setdefault(path, []).append((line, term))
        windows: List[Tuple[int, SourceSpan]] = []
        for path, hits in by_file.items():
            n = len(src.lines(path) or [])
            if not n:
                continue
            hits.sort()
            groups: List[List[Tuple[int, str]]] = []
            for h in hits:
                if groups and h[0] - groups[-1][-1][0] <= sum(DOC_WINDOW):
                    groups[-1].append(h)
                else:
                    groups.append([h])
            name = PurePosixPath(path).name.upper()
            kind = "changelog" if name.startswith(("CHANGE", "HISTORY", "NEWS", "RELEASE")) else "doc"
            for g in groups:
                a = max(1, g[0][0] - DOC_WINDOW[0])
                b = min(n, g[-1][0] + DOC_WINDOW[1], a + 59)
                windows.append((len({t for _, t in g}) * 10 + len(g), SourceSpan(src.repo_id, path, a, b, kind)))
        windows.sort(key=lambda w: (-w[0], w[1].path, w[1].start))
        return [w for _, w in windows[:MAX_DOC_EXCERPTS]]

    def _cite_prompt(self, c, draft: str, spans: List[SourceSpan], src: PinnedSource) -> str:
        blocks = []
        for s in spans:
            lines = src.lines(s.path) or []
            text = "\n".join(f"{i:>4}| {lines[i - 1]}" for i in range(s.start, min(s.end, len(lines)) + 1))
            blocks.append(f"[src:{s.ref}] ({s.kind})\n{text}")
        return (f"CONCEPT {c.id}\n\nDRAFT:\n{draft.strip()}\n\nSOURCES:\n" + "\n\n".join(blocks)
                + "\n\nRewrite the draft now; every sentence ends with a [src:...] tag.")

    def _call(self, system: str, prompt: str) -> Tuple[str, Tuple[int, int, float]]:
        t = time.perf_counter()
        resp = self.llm.generate(GenerationRequest(
            prompt=prompt, model_id=self.model_id, system_prompt=system,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=self.cfg.max_output_tokens, temperature=self.cfg.temperature))
        extra = resp.extra or {}
        if extra.get("model_digest"):
            self._digest = extra["model_digest"]
        return resp.text or "", (resp.input_tokens or 0, resp.output_tokens or 0,
                                 round((time.perf_counter() - t) * 1000, 1))

    # ------------------------------------------------------------------ compose

    def _compose(self, c, kept: Dict[str, List[str]], report: CheckReport, src: PinnedSource
                 ) -> Tuple[Dict[str, Any], str]:
        body = c.doc.body.rstrip() + "\n"
        for name in SECTIONS:
            if name in kept:
                body += f"\n# {name}\n\n" + "\n".join(kept[name]) + "\n"
        body += "\n# Sources\n\n" + "\n".join(
            f"* [src:{ref}]({_blob_url(c, ref, src)})" for ref in report.citations) + "\n"
        fm = json.loads(json.dumps(c.doc.frontmatter))
        desc = (fm.get("description") or "").strip()
        if (not desc or _FALLBACK_DESC.match(desc)) and "Purpose" in kept:
            first = _strip_cites(_sentences(kept["Purpose"][0].lstrip("* "))[0]).strip()
            if first:
                fm["description"] = first if first.endswith(".") else first + "."
        srcs = [s for s in (fm.get("sources") or []) if isinstance(s, dict)]
        for i, ref in enumerate(report.citations, 1):
            srcs.append({"id": f"src-{i}", "resource": _blob_url(c, ref, src), "title": ref})
        fm["sources"] = srcs
        eih = dict(fm.get("eih") or {})
        eih["enrichment"] = {"model": self.model_id, "model_digest": self._digest,
                             "commit": src.sha, "kept_sentences": report.kept,
                             "dropped_sentences": len(report.dropped)}
        fm["eih"] = eih
        return fm, body


def _blob_url(c, ref: str, src: PinnedSource) -> str:
    """GitHub URL for a ref, from the concept's own `resource` (…/blob/<sha>/<path>)."""
    repo_path, lines = ref.split("#", 1)
    path = repo_path.split("/", 1)[1]
    res = str(c.doc.frontmatter.get("resource") or "")
    m = re.match(r"^(https://github\.com/[^/]+/[^/]+)/blob/", res)
    base = m.group(1) if m else ""
    return f"{base}/blob/{src.sha}/{path}#{lines}" if base else f"{repo_path}@{src.sha}#{lines}"


def _ast_facts(repo_id: str, path: str, lines: List[str]) -> Tuple[str, List[str], List[SourceSpan]]:
    """Signatures and docstring spans of the module's top-level definitions; search terms for docs."""
    try:
        tree = ast.parse("\n".join(lines))
    except (SyntaxError, ValueError):
        return "(not parseable)", [], []
    facts, spans = [], []
    dotted = PurePosixPath(path).with_suffix("").as_posix().replace("/", ".")
    for pre in ("src.", "lib."):
        if dotted.startswith(pre):
            dotted = dotted[len(pre):]
    dotted = dotted[: -len(".__init__")] if dotted.endswith(".__init__") else dotted
    terms = [dotted] if "." in dotted else []

    def doc_span(node) -> None:
        body = getattr(node, "body", None)
        if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                and isinstance(body[0].value.value, str):
            d = body[0]
            if d.lineno <= MAX_CODE_LINES:
                spans.append(SourceSpan(repo_id, path, d.lineno, d.end_lineno or d.lineno, "docstring"))

    doc_span(tree)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            facts.append(f"- function {node.name}({ast.unparse(node.args)}) lines {node.lineno}-{node.end_lineno}")
            doc_span(node)
            if not node.name.startswith("_") and len(node.name) >= 5:
                terms.append(node.name)
        elif isinstance(node, ast.ClassDef):
            bases = ", ".join(ast.unparse(b) for b in node.bases)
            methods = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            facts.append(f"- class {node.name}({bases}) lines {node.lineno}-{node.end_lineno}; methods: "
                         + (", ".join(methods) or "none"))
            doc_span(node)
            if not node.name.startswith("_") and len(node.name) >= 4:
                terms.append(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and len(facts) < 60:
            names = [ast.unparse(t) for t in (node.targets if isinstance(node, ast.Assign) else [node.target])]
            facts.append(f"- assignment {', '.join(names)} line {node.lineno}")
    return "\n".join(facts) or "(no top-level definitions)", terms[:MAX_TERMS], spans


def pinned_sources(registry_path: Path, cache_dir: Path, wave: int = 1,
                   project_root: Optional[Path] = None) -> Dict[str, PinnedSource]:
    """One PinnedSource per wave repository with a checkout; the SHA is the registry's pinned commit."""
    import yaml

    reg = yaml.safe_load(Path(registry_path).read_text(encoding="utf-8"))
    out = {}
    for e in reg.get("repositories", []):
        repo_dir = Path(cache_dir) / e["repo_id"]
        if e.get("wave") == wave and e.get("selected_commit") and (repo_dir / ".git").exists():
            out[e["repo_id"]] = PinnedSource(e["repo_id"], repo_dir, e["selected_commit"], project_root)
    return out
