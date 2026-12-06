"""
Module map of a project: modules (folders / Python packages), their files and top-level symbols,
and the import edges between modules.

A module is a folder that holds indexed files (``.`` = the project root). Imports are resolved to
project files where possible:
  * Python: absolute dotted names (also under a ``src/`` layout) and relative imports;
    ``from a.b import c`` resolves to ``a/b/c.py`` if it exists, else ``a/b.py`` / ``a/b/__init__.py``.
  * JS / TS: relative specifiers (``./x``, ``../y``) with the usual extensions and ``index`` files.
  * C / C++: ``#include "x.h"`` relative to the file or the project root.
Anything else is recorded as an external dependency (its top-level name).
"""

from __future__ import annotations

import json
import posixpath
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set, Tuple

from project_mode.store import ProjectIndexDB

JS_EXTS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte")
TOP_SYMBOL_KINDS = {"function", "class", "interface", "type", "enum", "struct"}


def module_of(path: str) -> str:
    d = posixpath.dirname(path)
    return d or "."


def _python_index(paths: Set[str]) -> Dict[str, str]:
    """dotted module name -> file path, for every .py file (plus src-layout aliases)."""
    idx: Dict[str, str] = {}
    for p in paths:
        if not p.endswith((".py", ".pyi")):
            continue
        stem = p.rsplit(".", 1)[0]
        parts = stem.split("/")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if not parts:
            continue
        idx.setdefault(".".join(parts), p)
        if parts[0] in ("src", "lib", "python") and len(parts) > 1:
            idx.setdefault(".".join(parts[1:]), p)
    return idx


def resolve_import(path: str, spec: str, level: int, names: List[str], files: Set[str],
                   py_index: Dict[str, str]) -> Tuple[List[str], Optional[str]]:
    """(project files this import refers to, external top-level name or None)."""
    if path.endswith((".py", ".pyi")):
        if level:
            pkg = posixpath.dirname(path).split("/") if posixpath.dirname(path) else []
            if level > 1:
                pkg = pkg[: len(pkg) - (level - 1)] if level - 1 <= len(pkg) else []
            base = ".".join([p for p in pkg if p] + ([spec] if spec else []))
        else:
            base = spec
        targets = []
        for nm in names or [None]:
            cand = f"{base}.{nm}" if nm and nm != "*" and base else (nm if nm and not base else None)
            if cand and cand in py_index:
                targets.append(py_index[cand])
            elif base in py_index:
                targets.append(py_index[base])
            elif not level:
                # "import a.b.c" where only a.b exists as a file (c is an attribute)
                parts = base.split(".")
                while len(parts) > 1 and ".".join(parts) not in py_index:
                    parts = parts[:-1]
                if ".".join(parts) in py_index:
                    targets.append(py_index[".".join(parts)])
        targets = sorted(set(targets))
        if targets:
            return targets, None
        return [], None if level else (spec.split(".")[0] or None)
    if path.endswith(JS_EXTS):
        if spec.startswith("."):
            base = posixpath.normpath(posixpath.join(posixpath.dirname(path), spec))
            for cand in [base] + [base + e for e in JS_EXTS] + [f"{base}/index{e}" for e in JS_EXTS]:
                if cand in files:
                    return [cand], None
            return [], None
        if spec.startswith(("@/", "~/")):
            for root in ("src", ""):
                base = posixpath.join(root, spec[2:]) if root else spec[2:]
                for cand in [base] + [base + e for e in JS_EXTS] + [f"{base}/index{e}" for e in JS_EXTS]:
                    if cand in files:
                        return [cand], None
            return [], None
        top = spec.split("/")[0] if not spec.startswith("@") else "/".join(spec.split("/")[:2])
        return [], top
    if path.endswith((".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".hh")):
        for cand in (posixpath.normpath(posixpath.join(posixpath.dirname(path), spec)), spec):
            if cand in files:
                return [cand], None
        return [], spec
    return [], spec.replace("::", ".").split(".")[0] or None


def build_module_map(db: ProjectIndexDB, max_symbols: int = 60) -> Dict[str, Any]:
    files = {r["path"]: r for r in db.all_rows("files")}
    paths = set(files)
    py_index = _python_index(paths)
    symbols_by_path: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for s in db.all_rows("symbols"):
        symbols_by_path[s["path"]].append(s)

    file_edges: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    external: Dict[str, Set[str]] = defaultdict(set)
    for imp in db.all_rows("imports"):
        src = imp["path"]
        targets, ext = resolve_import(src, imp["spec"], imp["level"] or 0, json.loads(imp["names"] or "[]"),
                                      paths, py_index)
        for t in targets:
            if t != src:
                file_edges[(src, t)].append({"line": imp["line"], "spec": ("." * (imp["level"] or 0)) + imp["spec"]})
        if ext:
            external[module_of(src)].add(ext)

    mod_edges: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for (src, dst), where in file_edges.items():
        a, b = module_of(src), module_of(dst)
        if a == b:
            continue
        e = mod_edges.setdefault((a, b), {"from": a, "to": b, "count": 0, "examples": []})
        e["count"] += len(where)
        if len(e["examples"]) < 3:
            e["examples"].append({"file": src, "line": where[0]["line"], "imports": dst})

    modules: Dict[str, Dict[str, Any]] = {}
    for p, row in sorted(files.items()):
        m = module_of(p)
        mod = modules.setdefault(m, {"id": m, "path": m, "kind": "folder", "files": [], "symbols": [],
                                     "languages": {}, "lines": 0, "imports": [], "imported_by": [], "external": []})
        if p.rsplit("/", 1)[-1] == "__init__.py":
            mod["kind"] = "package"
        syms = symbols_by_path.get(p, [])
        mod["files"].append({"path": p, "language": row["language"], "kind": row["kind"], "lines": row["lines"],
                             "symbols": len(syms)})
        mod["languages"][row["language"]] = mod["languages"].get(row["language"], 0) + 1
        mod["lines"] += row["lines"] or 0
        for s in syms:
            if s["kind"] in TOP_SYMBOL_KINDS and "." not in s["qualname"] and len(mod["symbols"]) < max_symbols:
                mod["symbols"].append({"name": s["name"], "kind": s["kind"], "path": p, "line": s["start_line"]})
    for (a, b), e in mod_edges.items():
        if a in modules:
            modules[a]["imports"].append(b)
        if b in modules:
            modules[b]["imported_by"].append(a)
    for m, ext in external.items():
        if m in modules:
            modules[m]["external"] = sorted(ext)
    for mod in modules.values():
        mod["imports"].sort()
        mod["imported_by"].sort()
        mod["file_count"] = len(mod["files"])

    return {
        "modules": sorted(modules.values(), key=lambda m: m["id"]),
        "edges": sorted(mod_edges.values(), key=lambda e: (e["from"], e["to"])),
        "file_edges": len(file_edges),
        "stats": {"modules": len(modules), "edges": len(mod_edges), "files": len(files)},
    }
