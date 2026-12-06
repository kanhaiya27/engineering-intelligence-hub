"""
Definitions, calls and imports of one file.

  * Python: the standard-library ``ast`` (exact definitions, calls, imports; relative imports kept
    with their level so the module map can resolve them).
  * JavaScript / TypeScript / Java / Go / Rust / C / C++: definitions from the WASM tree-sitter
    service (``ingestion/processors/syntax_chunker.TreeSitterService``) when it is installed, merged
    with regex definitions (nested functions, methods tree-sitter's top-level view does not list).
  * Everything else, and when Node / the service is absent: regex only.

Calls and imports outside Python are regex-based (comments and string contents are blanked first),
so they can contain false positives; every reference records its file and line so the UI can show
the evidence. ``method`` tells which extractor produced a symbol.
"""

from __future__ import annotations

import ast
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

TS_LANGS = {"javascript", "typescript", "java", "go", "rust", "c", "cpp"}


@dataclass
class Symbol:
    name: str
    qualname: str
    kind: str            # function | class | method | interface | type | enum | variable | struct | ...
    start_line: int
    end_line: int
    method: str = "regex"  # ast | tree_sitter | regex


@dataclass
class Ref:
    name: str
    kind: str            # call | import | use
    line: int
    context: str = "<module>"   # enclosing definition (qualname)
    target: Optional[str] = None  # import: the module specifier


@dataclass
class ImportSpec:
    spec: str            # module specifier as written ("a.b", "./util", "react")
    line: int
    level: int = 0       # Python relative-import level
    names: List[str] = field(default_factory=list)


@dataclass
class FileFacts:
    symbols: List[Symbol] = field(default_factory=list)
    refs: List[Ref] = field(default_factory=list)
    imports: List[ImportSpec] = field(default_factory=list)
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# --------------------------------------------------------------------------- Python

class _PyVisitor(ast.NodeVisitor):
    def __init__(self, facts: FileFacts):
        self.f = facts
        self.stack: List[str] = []
        self.class_depth: List[bool] = []

    def _ctx(self) -> str:
        return ".".join(self.stack) or "<module>"

    def _def(self, node, kind: str) -> None:
        qual = ".".join(self.stack + [node.name])
        start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
        self.f.symbols.append(Symbol(node.name, qual, kind, start, getattr(node, "end_lineno", node.lineno), "ast"))
        for d in getattr(node, "decorator_list", []):
            self.visit(d)
        self.stack.append(node.name)
        self.class_depth.append(kind == "class")
        for child in node.body:
            self.visit(child)
        if not isinstance(node, ast.ClassDef):
            for a in node.args.defaults + node.args.kw_defaults:
                if a is not None:
                    self.visit(a)
        self.stack.pop()
        self.class_depth.pop()

    def visit_FunctionDef(self, node):  # noqa: N802
        self._def(node, "method" if self.class_depth and self.class_depth[-1] else "function")

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):  # noqa: N802
        for b in node.bases:
            self.visit(b)
        self._def(node, "class")

    def visit_Import(self, node):  # noqa: N802
        for a in node.names:
            self.f.imports.append(ImportSpec(a.name, node.lineno, 0, []))
            self.f.refs.append(Ref(a.asname or a.name.split(".")[-1], "import", node.lineno, self._ctx(), a.name))

    def visit_ImportFrom(self, node):  # noqa: N802
        mod = node.module or ""
        names = [a.name for a in node.names]
        self.f.imports.append(ImportSpec(mod, node.lineno, node.level or 0, names))
        spec = "." * (node.level or 0) + mod
        for a in node.names:
            if a.name != "*":
                self.f.refs.append(Ref(a.name, "import", node.lineno, self._ctx(), spec))

    def visit_Call(self, node):  # noqa: N802
        fn = node.func
        name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else None
        if name:
            self.f.refs.append(Ref(name, "call", node.lineno, self._ctx()))
        for a in list(node.args) + [k.value for k in node.keywords]:
            if isinstance(a, ast.Name):  # passed as a value, e.g. Depends(get_db), map(fn, ...)
                self.f.refs.append(Ref(a.id, "use", a.lineno, self._ctx()))
        self.generic_visit(node)


def python_facts(text: str) -> FileFacts:
    facts = FileFacts()
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError) as exc:
        facts.error = f"python parse error: {exc}"[:200]
        return regex_facts(text, "python", facts)
    _PyVisitor(facts).visit(tree)
    return facts


# --------------------------------------------------------------------------- regex (all languages)

_KEYWORDS = {
    "if", "for", "while", "switch", "catch", "return", "function", "typeof", "new", "await", "sizeof", "with",
    "elif", "else", "print", "assert", "super", "this", "self", "import", "require", "match", "case", "fn",
    "func", "def", "class", "throw", "yield", "delete", "void", "in", "of", "not", "and", "or", "lambda",
    "defined", "do", "try", "finally", "except", "raise", "from", "as", "is", "using", "foreach", "when",
}
_IDENT = r"[A-Za-z_$][\w$]*"
_DEF_PATTERNS = [
    # JS / TS
    (re.compile(rf"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*({_IDENT})"), "function"),
    (re.compile(rf"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+({_IDENT})"), "class"),
    (re.compile(rf"^\s*(?:export\s+)?(?:const|let|var)\s+({_IDENT})\s*(?::[^=]+)?=\s*(?:async\s+)?"
                rf"(?:function\b|\([^)]*\)\s*(?::\s*[^=]+)?=>|{_IDENT}\s*=>)"), "function"),
    (re.compile(rf"^\s*(?:export\s+)?(?:declare\s+)?interface\s+({_IDENT})"), "interface"),
    (re.compile(rf"^\s*(?:export\s+)?(?:declare\s+)?type\s+({_IDENT})\s*(?:<[^>]*>)?\s*="), "type"),
    (re.compile(rf"^\s*(?:export\s+)?(?:const\s+)?enum\s+({_IDENT})"), "enum"),
    # Go / Rust / Kotlin / Swift / PHP / Python-like / shell
    (re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)"), "function"),
    (re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:const\s+)?(?:unsafe\s+)?(?:extern\s+\"C\"\s+)?fn\s+([A-Za-z_]\w*)"), "function"),
    (re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|union)\s+([A-Za-z_]\w*)"), "struct"),
    (re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?trait\s+([A-Za-z_]\w*)"), "interface"),
    (re.compile(r"^\s*type\s+([A-Za-z_]\w*)\s+(?:struct|interface)\b"), "struct"),
    (re.compile(r"^\s*(?:(?:public|private|protected|internal|open|override|suspend|static)\s+)*fun\s+(?:<[^>]*>\s*)?(?:\w+\.)?([A-Za-z_]\w*)"), "function"),
    (re.compile(r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)"), "function"),
    (re.compile(r"^\s*(?:(?:public|private|protected|internal|abstract|final|sealed|static|partial|data|open)\s+)*"
                r"(?:class|interface|record|object)\s+([A-Za-z_]\w*)"), "class"),
    (re.compile(r"^\s*(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\)\s*\{"), "function"),  # shell
    # Java / C# / C / C++ methods and functions: "<type> name(args) {"  (no ';' = not a call/prototype)
    (re.compile(r"^\s*(?:(?:public|private|protected|static|final|abstract|synchronized|virtual|override|async|"
                r"inline|extern|const|unsigned|signed)\s+)*[A-Za-z_][\w<>\[\]:,*&\s]*?[\s*&]([A-Za-z_]\w*)\s*\([^;]*\)\s*"
                r"(?:const\s*)?(?:throws\s+[\w.,\s]+)?\{?\s*$"), "function"),
]
_CLASS_METHOD = re.compile(rf"^\s+(?:(?:public|private|protected|static|async|get|set|readonly|override)\s+)*"
                           rf"({_IDENT})\s*(?:<[^>]*>)?\s*\([^;]*\)\s*(?::\s*[^{{=]+)?\{{\s*$")
_STATEMENT = re.compile(r"^\s*(?:return|throw|await|new|else|yield|case|delete|typeof|echo|print|goto|sizeof|"
                        r"assert|raise|elif|if|for|while|switch|catch)\b")
_CALL = re.compile(rf"(?<![\w$.])(?:[\w$]+\.)*({_IDENT})\s*(?:<[^<>()]*>)?\s*\(")
_JS_IMPORT = [
    re.compile(r"""^\s*import\s+(?:type\s+)?([\w*{}\s,$]+?)\s+from\s+['"]([^'"]+)['"]"""),
    re.compile(r"""^\s*import\s+['"]([^'"]+)['"]"""),
    re.compile(r"""^\s*export\s+(?:\*|\{[^}]*\})\s+from\s+['"]([^'"]+)['"]"""),
    re.compile(r"""\brequire\(\s*['"]([^'"]+)['"]\s*\)"""),
    re.compile(r"""\bimport\(\s*['"]([^'"]+)['"]\s*\)"""),
]
_OTHER_IMPORT = [
    re.compile(r"""^\s*import\s+(?:static\s+)?([\w.]+(?:\.\*)?)\s*;"""),        # Java / Kotlin
    re.compile(r"""^\s*(?:pub\s+)?use\s+([\w:]+)"""),                          # Rust
    re.compile(r"""^\s*#\s*include\s*[<"]([^>"]+)[>"]"""),                       # C / C++
    re.compile(r"""^\s*using\s+(?:static\s+)?([\w.]+)\s*;"""),                  # C#
    re.compile(r"""^\s*(?:import\s+)?(?:\w+\s+)?"([\w./-]+)"\s*$"""),            # Go (inside import block)
    re.compile(r"""^\s*import\s+(?:\w+\s+)?"([\w./-]+)\""""),                    # Go single import
    re.compile(r"""^\s*(?:require|require_relative|load)\s*\(?\s*['"]([^'"]+)['"]"""),  # Ruby / Lua
]


def _blank_comments_and_strings(text: str, language: str) -> str:
    """Replace comment and string *contents* by spaces (line structure kept)."""
    hash_comments = language in ("python", "ruby", "shell", "powershell", "yaml", "r")
    out = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        two = text[i:i + 2]
        if two == "//" and not hash_comments or (c == "#" and hash_comments):
            j = text.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
        elif two == "/*" and not hash_comments:
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append("".join(ch if ch == "\n" else " " for ch in text[i:j]))
            i = j
        elif c in "\"'`":
            j = i + 1
            while j < n and text[j] != c:
                if text[j] == "\\":
                    j += 1
                elif text[j] == "\n" and c != "`":
                    break
                j += 1
            seg = text[i + 1:j]
            out.append(c + "".join(ch if ch == "\n" else " " for ch in seg) + (c if j < n and text[j] == c else ""))
            i = j + 1 if j < n and text[j] == c else j
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _block_end(lines: List[str], start_idx: int, limit: int = 3000) -> int:
    """Line (1-based) where the brace block opened at/after lines[start_idx] closes; start line if none."""
    depth, opened = 0, False
    for k in range(start_idx, min(len(lines), start_idx + limit)):
        for ch in lines[k]:
            if ch == "{":
                depth += 1
                opened = True
            elif ch == "}":
                depth -= 1
        if opened and depth <= 0:
            return k + 1
        if not opened and k > start_idx + 2:  # no block (declaration, arrow with expression body)
            return start_idx + 1
    return start_idx + 1


def _indent_end(lines: List[str], start_idx: int) -> int:
    base = len(lines[start_idx]) - len(lines[start_idx].lstrip())
    end = start_idx
    for k in range(start_idx + 1, len(lines)):
        s = lines[k]
        if not s.strip():
            continue
        if len(s) - len(s.lstrip()) <= base:
            break
        end = k
    return end + 1


def regex_facts(text: str, language: str, facts: Optional[FileFacts] = None) -> FileFacts:
    facts = facts or FileFacts()
    raw_lines = text.splitlines()
    clean = _blank_comments_and_strings(text, language).splitlines()
    braces = language not in ("python",)
    def_lines: Dict[int, str] = {}
    containers: List[tuple] = []  # (start, end, name) of classes, for method qualnames / contexts
    for idx, line in enumerate(clean):
        if _STATEMENT.match(line):  # "return f(x)", "throw new E()", "await g()": never a definition
            continue
        for pat, kind in _DEF_PATTERNS:
            m = pat.match(line)
            if not m:
                continue
            name = m.group(1)
            if name in _KEYWORDS:
                break
            end = _block_end(clean, idx) if braces else _indent_end(clean, idx)
            facts.symbols.append(Symbol(name, name, kind, idx + 1, end, "regex"))
            def_lines[idx + 1] = name
            if kind in ("class", "interface", "struct"):
                containers.append((idx + 1, end, name))
            break
        else:
            m = _CLASS_METHOD.match(line)
            if m and m.group(1) not in _KEYWORDS and any(s < idx + 1 <= e for s, e, _ in containers):
                name = m.group(1)
                end = _block_end(clean, idx)
                facts.symbols.append(Symbol(name, name, "method", idx + 1, end, "regex"))
                def_lines[idx + 1] = name
    _qualify(facts.symbols)
    # imports (on the raw text: specifiers are strings)
    pats = _JS_IMPORT if language in ("javascript", "typescript", "vue", "svelte") else _OTHER_IMPORT
    in_go_block = False
    for idx, line in enumerate(raw_lines):
        if language == "go":
            if re.match(r"^\s*import\s*\(", line):
                in_go_block = True
                continue
            if in_go_block and line.strip() == ")":
                in_go_block = False
                continue
            if not in_go_block and not line.lstrip().startswith("import"):
                continue
        for pat in pats:
            for m in pat.finditer(line):
                spec = m.group(m.lastindex)
                names: List[str] = []
                if pat is _JS_IMPORT[0]:
                    names = _js_import_names(m.group(1))
                facts.imports.append(ImportSpec(spec, idx + 1, 0, names))
                for nm in names or [re.split(r"[/.:]", spec.rstrip("/*"))[-1] or spec]:
                    facts.refs.append(Ref(nm, "import", idx + 1, "<module>", spec))
            if language != "javascript" and language != "typescript" and facts.imports and facts.imports[-1].line == idx + 1:
                break
    # calls
    for idx, line in enumerate(clean):
        if raw_lines[idx].lstrip().startswith(("import ", "#include", "from ", "export {", "export *")):
            continue
        for m in _CALL.finditer(line):
            name = m.group(1)
            if name in _KEYWORDS or (def_lines.get(idx + 1) == name):
                continue
            facts.refs.append(Ref(name, "call", idx + 1, _context(facts.symbols, idx + 1)))
    return facts


def _js_import_names(clause: str) -> List[str]:
    names: List[str] = []
    clause = clause.strip()
    m = re.search(r"\{([^}]*)\}", clause)
    if m:
        for part in m.group(1).split(","):
            part = part.strip()
            if part:
                names.append(part.split(" as ")[0].replace("type ", "").strip())
        clause = (clause[:m.start()] + clause[m.end():]).strip(" ,")
    for part in clause.split(","):
        part = part.strip()
        if part.startswith("* as "):
            names.append(part[5:].strip())
        elif part and re.fullmatch(_IDENT, part):
            names.append(part)
    return names


def _qualify(symbols: List[Symbol]) -> None:
    """Method qualnames from enclosing classes (by line ranges)."""
    containers = [s for s in symbols if s.kind in ("class", "interface", "struct")]
    for s in symbols:
        if s.kind in ("class", "interface", "struct"):
            continue
        owner = [c for c in containers if c.start_line < s.start_line <= c.end_line]
        if owner:
            c = max(owner, key=lambda c: c.start_line)
            s.qualname = f"{c.qualname}.{s.name}"
            if s.kind == "function":
                s.kind = "method"


def _context(symbols: List[Symbol], line: int) -> str:
    inside = [s for s in symbols if s.start_line <= line <= s.end_line]
    return max(inside, key=lambda s: s.start_line).qualname if inside else "<module>"


# --------------------------------------------------------------------------- tree-sitter definitions

_TS_KIND = {
    "class_declaration": "class", "abstract_class_declaration": "class", "class_specifier": "class",
    "interface_declaration": "interface", "trait_item": "interface", "type_alias_declaration": "type",
    "enum_declaration": "enum", "enum_item": "enum", "enum_specifier": "enum", "struct_item": "struct",
    "struct_specifier": "struct", "record_declaration": "class", "impl_item": "impl", "mod_item": "module",
    "namespace_definition": "namespace", "module": "namespace", "internal_module": "namespace",
    "lexical_declaration": "variable", "type_declaration": "type", "type_definition": "type",
}


def _ts_symbols(parsed: Dict[str, Any]) -> List[Symbol]:
    out: List[Symbol] = []
    for node in parsed.get("nodes", []):
        name = node.get("name")
        if not name or node["type"] in ("comment", "line_comment", "block_comment", "import_statement"):
            continue
        kind = _TS_KIND.get(node["type"], "function" if "function" in node["type"] or "method" in node["type"] else None)
        if kind is None and node["type"] == "export_statement":
            kind = "export"
        if kind is None:
            continue
        sym = Symbol(name, name, kind, node["start_row"] + 1, node["end_row"] + 1, "tree_sitter")
        out.append(sym)
        for m in node.get("members", []):
            if m.get("name") and ("method" in m["type"] or "function" in m["type"] or m["type"].endswith("constructor_declaration")):
                out.append(Symbol(m["name"], f"{name}.{m['name']}", "method", m["start_row"] + 1, m["end_row"] + 1,
                                  "tree_sitter"))
    return out


def extract(text: str, language: str, parsed: Optional[Dict[str, Any]] = None) -> FileFacts:
    """Facts of one file. ``parsed``: an optional tree-sitter parse response for this text."""
    if language == "python":
        return python_facts(text)
    facts = regex_facts(text, language)
    if parsed and parsed.get("ok"):
        ts = _ts_symbols(parsed)
        if ts:
            seen = {(s.name, s.start_line) for s in ts}
            # keep regex definitions tree-sitter's top-level view did not list (nested functions, ...)
            merged = ts + [s for s in facts.symbols if (s.name, s.start_line) not in seen
                           and not any(t.name == s.name and abs(t.start_line - s.start_line) <= 1 for t in ts)]
            # an "export"/"variable" node named like a regex function is that function
            byname = {(s.name, s.start_line): s for s in facts.symbols}
            for s in merged:
                if s.kind in ("export", "variable") and (s.name, s.start_line) in byname:
                    s.kind = byname[(s.name, s.start_line)].kind
            facts.symbols = sorted(merged, key=lambda s: (s.start_line, s.end_line))
    return facts
