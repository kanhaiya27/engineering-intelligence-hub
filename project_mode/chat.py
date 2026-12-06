"""
Project chat: answers about the user's own project, with ``[code:N]`` citations that point at
``file:line`` evidence.

Intents (deterministic, before any model call):
  smalltalk     "hi", "thanks"                -> a short model-written reply (fixed text only if the model fails)
  about_eih     "what can you do?"            -> a model-written overview from a fact sheet of what this build does
  where         "where is X called/defined/imported?", "who calls X?" -> EXACT, from the symbol/reference index,
                no model call; "this function" refers to the symbol of the previous answer
  change        "what would I need to change to add X?" -> files and functions to change, with reasons
  explain       everything else about the project ("how does login work?")
  off_topic     no project symbol/file/code word and low retrieval score -> a short model-written reply

Retrieval for explain / change = this project's collection (BGE vectors) + the symbol index: definitions
named in the question get their own chunk (and their callers are listed), file names in the question
boost that file. The prompt never holds whole files: at most ``max_context_chars`` of chunks (about 6K
tokens; the model's window is 12,288 tokens incl. the answer).
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from generation.base import GenerationRequest

CITE_RX = re.compile(r"\[(code):([^\]\s]+)\]")
INSUFFICIENT = "INSUFFICIENT EVIDENCE"

# --------------------------------------------------------------------------- intents

_ABOUT_RX = re.compile(
    r"^\s*(?:hey\s+|hi\s+|so\s+)?(?:what\s+(?:can|could)\s+(?:you|eih|it)\s+do|what\s+do\s+you\s+do|who\s+are\s+you|"
    r"what\s+are\s+you|what\s+is\s+(?:eih|this\s+(?:tool|app|thing))|how\s+(?:do|can|should)\s+i\s+use\s+(?:you|eih|this)|"
    r"what\s+are\s+your\s+(?:features|capabilities|limits|limitations)|what\s+can\s+i\s+ask(?:\s+you)?|help|"
    r"what\s+(?:features|commands)\s+(?:do\s+you\s+have|are\s+there)|tell\s+me\s+about\s+(?:yourself|eih))\s*[?.!]*\s*$",
    re.I)
_WHERE_VERBS = r"(called|used|invoked|referenced|imported|defined|declared|implemented|instantiated|created)"
_WHERE_RX = [
    re.compile(r"\bwhere\s+(?:is|are|was|do\s+we|does\s+\w+|do\s+i|can\s+i\s+find\s+where)\s+(?P<name>.+?)\s+(?:being\s+|getting\s+|ever\s+)?"
               + _WHERE_VERBS + r"\b", re.I),
    re.compile(r"\bwhere\s+(?:do\s+(?:we|i|you)|does\s+(?:the\s+)?(?:code|project|app))\s+(?P<verb>call|use|import|define|invoke)\s+(?P<name>[^?!]+)", re.I),
    re.compile(r"\b(?:who|what|which\s+(?:files?|functions?|code|modules?))\s+(?P<verb>calls?|uses?|imports?|invokes?|references?)\s+(?P<name>[^?!]+)", re.I),
    re.compile(r"\b(?:find|show|list|get)\s+(?:me\s+)?(?:all\s+)?(?:the\s+)?(?P<verb>usages?|references?|calls?|callers?|call\s+sites?|imports?|definitions?)\s+(?:of|to|for)\s+(?P<name>[^?!]+)", re.I),
    re.compile(r"\b(?P<verb>callers?|usages?|references?|call\s+sites?)\s+(?:of|to|for)\s+(?P<name>[^?!]+)", re.I),
]
_CHANGE_RX = re.compile(
    r"\b(?:what|which|where)\b[^?]*\b(?:change|changes|modify|touch|edit|update)\b[^?]*\b(?:add|support|implement|introduce|make|allow|enable|build)\b"
    r"|^\s*(?:how\s+(?:do|would|can|should|could)\s+(?:i|we)|how\s+to)\s+(?:add|implement|support|introduce|build|extend)\b"
    r"|\bwhere\s+(?:should|would|do|could)\s+(?:i|we)\s+(?:add|put|implement|plug)\b"
    r"|\b(?:plan|steps)\s+(?:to|for)\s+(?:add|implement|support|build)\b", re.I)
_PRONOUN_NAMES = {"this", "it", "that", "this function", "that function", "this method", "that method", "this class",
                  "that class", "the function", "the method", "the class", "this one", "them", "these", "those"}
_NAME_NOISE = re.compile(r"^(?:the|a|an|our|my|this|that)\s+|\s+(?:function|method|class|helper|module|variable|"
                         r"constant|func|fn|def|symbol)$|\(\)$|[`'\"]", re.I)
_CODE_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")
_FILE_EXTENSIONS = {"c", "cc", "cpp", "css", "go", "h", "hpp", "html", "java", "js", "jsx", "md", "py",
                    "pyi", "rs", "rst", "sql", "toml", "ts", "tsx", "txt", "xml", "yaml", "yml"}
_FILE_TOKEN_RX = re.compile(r"`([^`\n]+)`")


@dataclass
class Intent:
    kind: str                 # smalltalk | about_eih | where | change | explain
    name: Optional[str] = None  # where: the symbol asked about
    verb: str = "called"      # where: called | imported | defined | used
    pronoun: bool = False     # where: "this function" -> previous answer's symbol


def _verb(raw: str) -> str:
    raw = raw.lower()
    if raw.startswith(("import",)):
        return "imported"
    if raw.startswith(("defin", "declar", "implement")):
        return "defined"
    if raw.startswith(("use", "usage", "referenc")):
        return "used"
    return "called"


def clean_name(raw: str) -> str:
    s = raw.strip().strip("?.!,:; ")
    for _ in range(3):
        s = _NAME_NOISE.sub("", s).strip()
    return s


def detect_intent(message: str, gate_kind: str) -> Intent:
    """``gate_kind`` from apps.api.chat_gate.classify (smalltalk / followup / question)."""
    text = message.strip()
    if _ABOUT_RX.match(text):
        return Intent("about_eih")
    for rx in _WHERE_RX:
        m = rx.search(text)
        if not m:
            continue
        raw = m.group("name").strip().strip("?.!,:; `'\"").lower()
        if raw in _PRONOUN_NAMES:
            return Intent("where", None, _verb(m.group("verb") if "verb" in rx.groupindex and m.group("verb")
                                               else (m.group(m.lastindex) or "called")), True)
        name = clean_name(m.group("name"))
        verb = _verb(m.group("verb") if "verb" in rx.groupindex and m.group("verb") else (m.group(m.lastindex) or "called"))
        if not name or len(name.split()) > 3:
            continue
        pronoun = name.lower() in _PRONOUN_NAMES
        return Intent("where", None if pronoun else name, verb, pronoun)
    if gate_kind == "smalltalk":
        return Intent("smalltalk")
    if _CHANGE_RX.search(text):
        return Intent("change")
    return Intent("explain")


# --------------------------------------------------------------------------- symbol answers (exact)

def _closest_names(db, name: str, n: int = 5) -> List[str]:
    rows = db.all_rows("symbols")
    names = sorted({r["name"] for r in rows} | {r["qualname"] for r in rows})
    low = name.lower()
    contains = [x for x in names if low in x.lower()][:n]
    return contains or difflib.get_close_matches(name, names, n=n, cutoff=0.6)


def where_answer(db, project_name: str, name: str, verb: str, max_items: int = 25) -> Dict[str, Any]:
    """The exact answer from the symbol/reference index: definitions, then calls / imports / uses."""
    defs = db.definitions(name)
    refs = db.references(name)
    if not defs and not refs:
        alt = _closest_names(db, name)
        text = f"I found no function, class or method named `{name}` in **{project_name}** (symbol index)."
        if alt:
            text += " Did you mean: " + ", ".join(f"`{a}`" for a in alt) + "?"
        return {"answer": text, "evidence": [], "symbol": None, "counts": {"definitions": 0}}
    calls = [r for r in refs if r["kind"] == "call"]
    uses = [r for r in refs if r["kind"] == "use"]
    imports = [r for r in refs if r["kind"] == "import"]
    evidence: List[Dict[str, Any]] = []

    def ev(path: str, start: int, end: int, label: str, kind: str) -> int:
        evidence.append({"n": len(evidence) + 1, "source_path": path, "start_line": start, "end_line": end,
                         "symbol": label, "kind": kind, "repository": project_name})
        return len(evidence)

    lines: List[str] = []
    methods = {d["method"] for d in defs}
    if defs:
        lines.append(f"**`{name}`** is defined in {len(defs)} place{'s' if len(defs) != 1 else ''}:")
        for d in defs[:max_items]:
            n = ev(d["path"], d["start_line"], d["end_line"], d["qualname"], "definition")
            lines.append(f"- `{d['path']}:{d['start_line']}` {d['kind']} `{d['qualname']}` [code:{n}]")
    else:
        lines.append(f"`{name}` is not defined in this project (it may come from a library); references below.")
    groups = []
    if verb in ("called", "used"):
        groups.append(("called", calls))
        groups.append(("passed or used as a value", uses))
    if verb in ("imported", "used", "called"):
        groups.append(("imported", imports))
    for label, rows in groups:
        if not rows and label != "called":
            continue
        lines.append("")
        if not rows:
            lines.append(f"It is not {label} anywhere in the indexed files.")
            continue
        lines.append(f"It is {label} in {len(rows)} place{'s' if len(rows) != 1 else ''}:")
        for r in rows[:max_items]:
            n = ev(r["path"], max(1, r["line"] - 2), r["line"] + 2, r.get("context") or "<module>", label)
            where = f" in `{r['context']}`" if r.get("context") and r["context"] != "<module>" else ""
            target = f" (from `{r['target']}`)" if label == "imported" and r.get("target") else ""
            lines.append(f"- `{r['path']}:{r['line']}`{where}{target} [code:{n}]")
        if len(rows) > max_items:
            lines.append(f"- … and {len(rows) - max_items} more")
    if len(defs) > 1 and verb != "defined":
        lines.append("")
        lines.append(f"Note: {len(defs)} definitions share this name, and calls are matched by name, so a call may "
                     "belong to any of them (e.g. `obj.login()` vs `login()`).")
    lines.append("")
    langs = {r["path"].rsplit(".", 1)[-1] for r in defs + refs}
    exact = methods <= {"ast"} and langs <= {"py", "pyi"}
    lines.append("Source: EIH's symbol index of this project" + (" (Python: exact, from the syntax tree)." if exact else
                 " (Python from the syntax tree; other languages by text pattern, so check each place)."))
    return {"answer": "\n".join(lines), "evidence": evidence, "symbol": defs[0]["qualname"] if defs else name,
            "counts": {"definitions": len(defs), "calls": len(calls), "uses": len(uses), "imports": len(imports)}}


# --------------------------------------------------------------------------- retrieval

@dataclass
class Retrieved:
    chunks: List[Dict[str, Any]] = field(default_factory=list)
    top_score: Optional[float] = None
    symbols: List[Dict[str, Any]] = field(default_factory=list)   # definitions named in the question
    callers: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)
    matched_paths: List[str] = field(default_factory=list)
    ms: Dict[str, float] = field(default_factory=dict)


def question_symbols(db, text: str, limit: int = 4) -> List[Dict[str, Any]]:
    """Definitions whose name appears in the question as a word (``login``, ``AuthService.login``, ``get_user``)."""
    words = {w.strip(".") for w in _CODE_WORD.findall(text)}
    words = {w for w in words if len(w) >= 3}
    found: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, int]] = set()
    # longer / more specific names first (snake_case, CamelCase, dotted)
    for w in sorted(words, key=lambda x: (-("_" in x or "." in x or any(c.isupper() for c in x[1:])), -len(x))):
        for d in db.definitions(w, limit=6):
            key = (d["path"], d["start_line"])
            if key in seen or d["path"].split("/")[0] in ("tests", "test") and len(found) >= 2:
                continue
            seen.add(key)
            found.append(d)
        if len(found) >= limit:
            break
    # Prefer code over tests and the shortest qualname (module-level function before same-named methods)
    found.sort(key=lambda d: ("test" in d["path"].lower(), d["qualname"].count(".")))
    return found[:limit]


def _path_stem(path: str) -> Tuple[str, Set[str]]:
    raw = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    split = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", raw).lower()
    stem = split.replace("_", " ").replace("-", " ").strip()
    return stem.replace(" ", ""), set(re.findall(r"[a-z0-9]+", stem))


def explicit_question_paths(db, text: str) -> List[str]:
    """Files whose compound name is explicitly spelled out in the question."""
    words = {w.lower() for w in re.findall(r"[A-Za-z_][\w-]{2,}", text)}
    out = []
    for row in db.all_rows("files"):
        stem, parts = _path_stem(row["path"])
        if len(parts) > 1 and parts <= words:
            out.append(row["path"])
    return sorted(out)


def question_paths(db, text: str) -> List[str]:
    words = {w.lower() for w in re.findall(r"[A-Za-z_][\w-]{2,}", text)}
    out = []
    for row in db.all_rows("files"):
        stem, stem_words = _path_stem(row["path"])
        compound = len(stem_words) > 1 and stem_words <= words
        partial_compound = len(stem_words) > 2 and len(stem_words & words) >= 2
        exact = stem in words
        indexing_related = bool(words & {"index", "indexing", "scan", "scanner"}) and stem in ("scanner", "indexer")
        if (compound or partial_compound or exact or indexing_related) and stem not in (
                "init", "__init__", "index", "main", "test", "utils", "util"):
            rank = 0 if compound else 1 if partial_compound else 2
            out.append((rank, -len(stem_words & words), -len(stem_words), row["path"]))
    return [path for _, _, _, path in sorted(out)[:4]]


def retrieve(pid: str, db, vectors, embedder, query: str, k: int = 8, exclude: Optional[Set[Tuple[str, int]]] = None,
             max_chars: int = 20000) -> Retrieved:
    import time
    t0 = time.perf_counter()
    exclude = exclude or set()
    r = Retrieved()
    qv = embedder.embed_text(query)
    t1 = time.perf_counter()
    hits = vectors.search(pid, qv, limit=k * 3)
    r.top_score = hits[0]["score"] if hits else None
    t2 = time.perf_counter()
    r.symbols = question_symbols(db, query)
    r.matched_paths = question_paths(db, query)
    boosted: List[Dict[str, Any]] = []
    for d in r.symbols:
        for ch in vectors.chunks_at(pid, d["path"], d["start_line"], limit=1):
            boosted.append({**ch, "score": None, "why": f"defines {d['qualname']}"})
        r.callers[d["qualname"]] = [x for x in db.references(d["name"], kinds=("call", "use"), limit=12)]
    t_symbols = time.perf_counter()
    query_terms = set(re.findall(r"[a-z]+", query.lower()))
    for path in r.matched_paths:
        stem, _ = _path_stem(path)
        indexing_file = stem in ("scanner", "indexer") and any(
            word in query_terms for word in ("index", "indexing", "scan", "scanner")
        )
        matches = (vectors.chunks_at(pid, path, limit=2) if indexing_file
                   else vectors.search(pid, qv, limit=2, paths=[path]))
        for h in matches:
            boosted.append({**h, "why": f"file named in the question ({path})"})
    t3 = time.perf_counter()
    merged: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, int]] = set()
    used = 0
    for ch in boosted + [{**h, "why": "similar text"} for h in hits]:
        key = (ch.get("path"), ch.get("start_line"))
        if key in seen or key in exclude:
            continue
        size = len(ch.get("content") or "")
        if merged and used + size > max_chars:
            continue
        seen.add(key)
        merged.append(ch)
        used += size
        if len(merged) >= k:
            break
    r.chunks = merged
    t4 = time.perf_counter()
    r.ms = {
        "retrieval": round((t4 - t0) * 1000, 1),
        "retrieval_embed_query": round((t1 - t0) * 1000, 1),
        "retrieval_vector_search": round((t2 - t1) * 1000, 1),
        "retrieval_symbol_index": round((t_symbols - t2) * 1000, 1),
        "retrieval_named_path_search": round((t3 - t_symbols) * 1000, 1),
        "retrieval_context_merge": round((t4 - t3) * 1000, 1),
        "embed_query": round((t1 - t0) * 1000, 1),
        "vector_search": round((t2 - t1) * 1000, 1),
        "symbols": round((t_symbols - t2) * 1000, 1),
        "named_path_search": round((t3 - t_symbols) * 1000, 1),
        "merge": round((t4 - t3) * 1000, 1),
    }
    return r


# --------------------------------------------------------------------------- prompts

def system_prompt(project_name: str) -> str:
    return (f'You are EIH, a local code copilot for the software project "{project_name}". You answer questions about '
            "THIS project's code using ONLY the CONTEXT blocks. Every sentence that states a fact about the code must end "
            "with its source tag copied from a block header, e.g. [code:2]. Write function names exactly as they appear "
            "in the CONTEXT. Cite only a block that directly supports the sentence. If the CONTEXT does not "
            "show the answer, write exactly: INSUFFICIENT EVIDENCE, then say which file or function the user should open "
            "or share. Never infer implementation details or invent files, functions or line numbers. Use only a single "
            "numeric tag such as [code:2], never a line range in a citation. This is Project mode: do not substitute the "
            "separate global /chat route for this project's /projects/{id}/chat route. Do not write raw file paths in "
            "explanatory prose; the interface renders code citations as clickable file:line chips. For a change request, "
            "use exact indexed file paths only in the requested file lists and cite evidence from each listed file. "
            "When explaining a flow across files, cite the context block for each file that supports the step.")


EXPLAIN_FORMAT = ("ANSWER FORMAT (required): start with a one-sentence summary. Then explain the flow step by step "
                  "(which function calls which, in which file), in short sentences or a numbered list. End EVERY sentence "
                  "that states a fact with a tag from the block that proves it, e.g. "
                  "\"`login()` loads the user with `get_user()` [code:1].\" Do not add uncited claims. Keep it under 250 words.")
CHANGE_FORMAT = ("ANSWER FORMAT (required), in Markdown:\n"
                 "1. One sentence: the approach, with a supporting citation [code:1].\n"
                 "2. **Files to change** - a bulleted list. Each item: `path` - the function or class - what to change and "
                 "why, ending with a numeric tag from evidence in that same file, such as [code:1]. Only list files present "
                 "in CONTEXT or the MODULE MAP; if there is no evidence for a file, say INSUFFICIENT EVIDENCE instead of guessing.\n"
                 "3. **Tests** - which existing test file to add or update, with a matching citation.\n"
                 "Do not propose new file paths; if the context does not show enough structure, say what is missing.\n"
                 "Only name existing files that appear in the CONTEXT or the MODULE MAP. Cite each file's evidence. "
                 "Do not write the full code.")


def context_text(chunks: List[Dict[str, Any]], symbols: List[Dict[str, Any]], callers: Dict[str, List[Dict[str, Any]]],
                 module_map: Optional[str] = None) -> str:
    blocks: List[str] = []
    if symbols:
        facts = []
        for d in symbols:
            cs = callers.get(d["qualname"]) or []
            where = ", ".join(f"{c['path']}:{c['line']}" + (f" ({c['context']})" if c.get("context") not in (None, "<module>") else "")
                              for c in cs[:8]) or "nowhere in the indexed files"
            facts.append(f"- {d['kind']} {d['qualname']} defined at {d['path']}:{d['start_line']}-{d['end_line']}; "
                         f"called/used at: {where}")
        blocks.append("### SYMBOL INDEX (exact facts from the project's index; cite the code blocks below)\n" + "\n".join(facts))
    if module_map:
        blocks.append("### MODULE MAP (folders, their files and imports)\n" + module_map)
    for i, ch in enumerate(chunks, 1):
        sym = f" ({ch['symbol']})" if ch.get("symbol") and not str(ch["symbol"]).startswith("<") else ""
        blocks.append(f"### [code:{i}] {ch.get('path')}:{ch.get('start_line')}-{ch.get('end_line')}{sym}\n{ch.get('content', '')}")
    return "\n\n".join(blocks) if blocks else "(no context found)"


def compact_module_map(mm: Dict[str, Any], max_chars: int = 2500) -> str:
    lines = []
    for m in sorted(mm["modules"], key=lambda m: -m["file_count"]):
        files = ", ".join(f["path"].rsplit("/", 1)[-1] for f in m["files"][:8]) + (" …" if m["file_count"] > 8 else "")
        imp = f"; imports {', '.join(m['imports'][:5])}" if m["imports"] else ""
        lines.append(f"- {m['id']}/: {files}{imp}")
    out, used = [], 0
    for ln in lines:
        if used + len(ln) > max_chars:
            out.append(f"- … {len(lines) - len(out)} more modules")
            break
        out.append(ln)
        used += len(ln) + 1
    return "\n".join(out)


def check_citations(text: str, n_evidence: int) -> Tuple[List[str], List[str]]:
    cited, invalid = [], []
    for kind, ref in CITE_RX.findall(text):
        ok = ref.isdigit() and 1 <= int(ref) <= n_evidence
        (cited if ok else invalid).append(f"{kind}:{ref}")
    return sorted(set(cited), key=lambda s: int(s.split(":")[1]) if s.split(":")[1].isdigit() else 0), sorted(set(invalid))


def _resolve_indexed_path(candidate: str, indexed_paths: Set[str], cited_paths: Set[str]) -> Optional[str]:
    path = candidate.strip().replace("\\", "/").removeprefix("./")
    if path in indexed_paths:
        return path
    matches = {indexed for indexed in indexed_paths if indexed.endswith("/" + path)}
    if len(matches) == 1:
        return next(iter(matches))
    cited_matches = {source for source in cited_paths if source in indexed_paths and source.endswith("/" + path)}
    if path in cited_paths and path in indexed_paths:
        cited_matches.add(path)
    return next(iter(cited_matches)) if len(cited_matches) == 1 else None


def citation_issue(text: str, cited: List[str], invalid: List[str], evidence: List[Dict[str, Any]],
                   intent: str, indexed_paths: Set[str], required_paths: Optional[Set[str]] = None) -> Optional[str]:
    """Reject answer drafts whose citations or change-file references cannot be verified locally."""
    if invalid:
        return "draft contains an invalid code citation"
    if text.startswith(INSUFFICIENT) and not cited:
        return None
    if not cited:
        return "draft contains no valid code citation"
    evidence_by_number = {int(item["n"]): item.get("source_path") for item in evidence if item.get("n") is not None}
    new_section = re.search(
        r"\*\*New files\*\*\s*:?\s*(.*?)(?=\n\s*(?:\d+\.\s*)?\*\*Tests\*\*|\Z)",
        text, re.I | re.S)
    new_section_start, new_section_end = new_section.span(1) if new_section else (-1, -1)
    offset = 0
    for line in text.splitlines(keepends=True):
        line_refs = re.findall(r"\[code:(\d+)\]", line)
        if not line_refs:
            offset += len(line)
            continue
        is_new_section_line = new_section_start <= offset < new_section_end
        cited_sources = {source for ref in line_refs
                         if isinstance((source := evidence_by_number.get(int(ref))), str)}
        mentioned_paths = {path for path in indexed_paths if path in line}
        if mentioned_paths and not mentioned_paths.issubset(cited_sources):
            return "draft cites a different file than the one named in the claim"
        for token in _FILE_TOKEN_RX.findall(line):
            candidate = token.strip().replace("\\", "/").strip(".,:;")
            suffix = candidate.rsplit(".", 1)[-1].lower() if "." in candidate else ""
            if suffix not in _FILE_EXTENSIONS:
                continue
            resolved_path = _resolve_indexed_path(candidate, indexed_paths, cited_sources)
            if resolved_path is None:
                if intent == "change" and is_new_section_line:
                    return f"change answer proposes a new file without indexed evidence: {candidate}"
                return f"draft names a file that is not indexed: {candidate}"
            if resolved_path not in cited_sources:
                return "draft cites a different file than the one named in the claim"
        offset += len(line)
    if required_paths and not any(evidence_by_number.get(int(ref.split(":")[1])) in required_paths for ref in cited):
        return "draft does not cite a file explicitly named in the question"
    if intent != "change":
        return None

    section = re.search(
        r"\*\*Files to change\*\*\s*:?\s*(.*?)(?=\n\s*(?:\d+\.\s*)?\*\*(?:New files|Tests)\*\*|\Z)",
        text, re.I | re.S)
    if not section:
        return "change answer has no Files to change section"

    checked = 0
    for line in section.group(1).splitlines():
        if not line.lstrip().startswith("-"):
            continue
        paths = []
        for token in _FILE_TOKEN_RX.findall(line):
            candidate = token.strip().replace("\\", "/").strip(".,:;")
            suffix = candidate.rsplit(".", 1)[-1].lower() if "." in candidate else ""
            if suffix in _FILE_EXTENSIONS:
                paths.append(candidate)
        if not paths:
            continue
        refs = {int(ref) for ref in re.findall(r"\[code:(\d+)\]", line)}
        for path in paths:
            checked += 1
            cited_paths = {evidence_by_number.get(ref) for ref in refs}
            resolved_path = _resolve_indexed_path(path, indexed_paths, cited_paths)
            if resolved_path is None:
                return f"change answer names a file that is not indexed: {path}"
            if not any(evidence_by_number.get(ref) == resolved_path for ref in refs):
                return f"change answer does not cite retrieved evidence from {resolved_path}"
    if not checked:
        return "change answer does not name a cited existing file"

    if new_section:
        for token in _FILE_TOKEN_RX.findall(new_section.group(1)):
            candidate = token.strip().replace("\\", "/").strip(".,:;")
            suffix = candidate.rsplit(".", 1)[-1].lower() if "." in candidate else ""
            if suffix in _FILE_EXTENSIONS and candidate not in indexed_paths:
                return f"change answer proposes a new file without indexed evidence: {candidate}"

    tests_section = re.search(r"\*\*Tests\*\*\s*:?\s*(.*)\Z", text, re.I | re.S)
    if tests_section:
        for line in tests_section.group(1).splitlines():
            refs = {int(ref) for ref in re.findall(r"\[code:(\d+)\]", line)}
            for token in _FILE_TOKEN_RX.findall(line):
                candidate = token.strip().replace("\\", "/").strip(".,:;")
                suffix = candidate.rsplit(".", 1)[-1].lower() if "." in candidate else ""
                if suffix not in _FILE_EXTENSIONS:
                    continue
                cited_paths = {evidence_by_number.get(ref) for ref in refs}
                resolved_path = _resolve_indexed_path(candidate, indexed_paths, cited_paths)
                if resolved_path is None:
                    return f"change answer names a test file that is not indexed: {candidate}"
                if not any(evidence_by_number.get(ref) == resolved_path for ref in refs):
                    return f"change answer does not cite retrieved test evidence from {resolved_path}"
    return None


def evidence_list(chunks: List[Dict[str, Any]], project_name: str) -> List[Dict[str, Any]]:
    return [{"n": i, "source_path": c.get("path"), "start_line": c.get("start_line"), "end_line": c.get("end_line"),
             "symbol": c.get("symbol"), "score": c.get("score"), "why": c.get("why"), "repository": project_name,
             "language": c.get("language")} for i, c in enumerate(chunks, 1)]


# --------------------------------------------------------------------------- short model replies

def sample_questions(db, n: int = 3) -> List[str]:
    """Questions about this project, from its own symbols (most-called public functions / classes)."""
    calls: Dict[str, int] = {}
    for r in db.all_rows("refs"):
        if r["kind"] == "call":
            calls[r["name"]] = calls.get(r["name"], 0) + 1
    defs = [d for d in db.all_rows("symbols") if d["kind"] in ("function", "class") and not d["name"].startswith("_")
            and "test" not in d["path"].lower() and "." not in d["qualname"]]
    defs.sort(key=lambda d: -calls.get(d["name"], 0))
    names = []
    for d in defs:
        if d["name"] not in names:
            names.append(d["name"])
        if len(names) >= 2:
            break
    out = []
    if names:
        out.append(f"How does `{names[0]}` work?")
    if len(names) > 1:
        out.append(f"Where is `{names[1]}` called?")
    out.append("What would I need to change to add input validation?")
    return out[:n]


def capabilities_sheet(project: Dict[str, Any], model: str, languages: Dict[str, int]) -> str:
    langs = ", ".join(f"{k} ({v})" for k, v in list(languages.items())[:5]) or "none yet"
    return (
        "FACTS ABOUT EIH PROJECT MODE (this build):\n"
        f"- Project open now: {project.get('name')} - {project.get('files')} files, {project.get('modules')} modules, "
        f"{project.get('symbols')} functions/classes indexed; languages: {langs}.\n"
        f"- Runs 100% locally: the model {model} in Ollama, BGE embeddings and a local vector index. No cloud calls, "
        "no API keys; the code never leaves this computer.\n"
        "- Can do now: explain how a part of the project works, with file:line citations you can click; find exactly "
        "where a function or class is defined, called or imported (from a symbol index); list the files and functions "
        "to change to add a feature; show a module map (folders, files, imports); re-index changed files automatically.\n"
        "- Coming in later versions: explain an error or traceback, propose code changes as a diff you approve before "
        "anything is written (with undo), project insights, and starting a new project from a topic.\n"
        "- Limits: a small local model can be wrong; check the cited lines. It only reads the opened folder.")


def fixed_about(project: Dict[str, Any], model: str, languages: Dict[str, int], questions: List[str]) -> str:
    sheet = capabilities_sheet(project, model, languages).replace("FACTS ABOUT EIH PROJECT MODE (this build):\n", "")
    return ("I'm EIH, a local code copilot for this project.\n\n" + sheet +
            "\n\nTry: " + " / ".join(f"“{q}”" for q in questions))


def short_reply_request(kind: str, message: str, project_name: str, model: str, questions: List[str],
                        sheet: Optional[str] = None) -> GenerationRequest:
    qs = "; ".join(questions)
    if kind == "smalltalk":
        sys = (f'You are EIH, a friendly local code copilot for the project "{project_name}". The user sent small talk. '
               f"Reply in ONE or TWO short sentences, then suggest exactly one question they could ask, chosen from: {qs}. "
               "No lists, no headings.")
        max_tokens = 80
    elif kind == "off_topic":
        sys = (f'You are EIH, a local code copilot for the project "{project_name}". The user asked something that is not '
               "about this project or programming. In at most TWO short sentences: say politely that you help with this "
               f"project's code, and suggest one question from: {qs}. Do not answer the unrelated request.")
        max_tokens = 90
    else:  # about_eih
        sys = (f'You are EIH, a local code copilot for the project "{project_name}". Using ONLY the FACTS below, give the '
               "user a short overview of what you can do for them now, what is coming, and your limits, then suggest two "
               f"questions from: {qs}. Use a few bullet points, under 160 words. Do not claim anything not in the FACTS.\n\n"
               f"{sheet}")
        max_tokens = 320
    return GenerationRequest(prompt=message, model_id=model, system_prompt=sys,
                             messages=[{"role": "user", "content": message[:500]}], max_tokens=max_tokens, temperature=0.0)


def fallback_reply(kind: str, project_name: str, questions: List[str]) -> str:
    q = questions[0] if questions else "How does this project start?"
    if kind == "off_topic":
        return f"I can only help with the code of **{project_name}**. Try: “{q}”"
    return f"Hi! I'm EIH, your local copilot for **{project_name}**. Try: “{q}”"


def answer_request(project_name: str, model: str, question: str, context: str, fmt: str,
                   max_tokens: int = 1024) -> GenerationRequest:
    content = f"CONTEXT:\n\n{context}\n\nQUESTION: {question}\n\n{fmt}"
    return GenerationRequest(prompt=content, model_id=model, system_prompt=system_prompt(project_name),
                             messages=[{"role": "user", "content": content}], max_tokens=max_tokens, temperature=0.0)


def stream_text(llm, req: GenerationRequest) -> Iterator[Dict[str, Any]]:
    """Provider stream events ({"delta"} ..., {"done"}); a provider without stream_chat yields one delta."""
    if hasattr(llm, "stream_chat"):
        yield from llm.stream_chat(req)
        return
    resp = llm.generate(req)
    yield {"delta": resp.text}
    yield {"done": True, "text": resp.text, "input_tokens": resp.input_tokens, "output_tokens": resp.output_tokens,
           "model_id": resp.model_id, "latency_ms": resp.latency_ms, **(resp.extra or {})}
