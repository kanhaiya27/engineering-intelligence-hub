"""Scanner rules, symbol/reference extraction and the module map (no vectors needed)."""

from __future__ import annotations

from pathlib import Path

from project_mode import scanner
from project_mode.modules import resolve_import
from project_mode.symbols import extract, python_facts, regex_facts

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "project_mode" / "sample_project"
EXPECTED_FILES = {
    ".gitignore", "README.md", "docs/architecture.md", "app/__init__.py", "app/auth.py", "app/config.py",
    "app/db.py", "app/routes.py", "tests/test_auth.py", "web/api.js", "web/util.js", "web/.gitignore",
}


def test_scan_respects_gitignore_and_default_skips(project_dir):
    res = scanner.scan(project_dir)
    assert {e.path for e in res.files} == EXPECTED_FILES
    s = res.skipped
    assert s["too_large"] == 1 and s["binary"] == 1  # big_notes.txt; data.json (logo.png: unsupported type)
    assert s["gitignored_dir"] == 1 and s["gitignored"] >= 2  # secrets/, server.log, web/generated.js
    assert s["default_skip_dir"] >= 6  # .git node_modules .venv-test myenv(pyvenv.cfg) __pycache__ dist
    kinds = {e.path: e.kind for e in res.files}
    assert kinds["tests/test_auth.py"] == "test" and kinds["app/auth.py"] == "code"
    assert kinds["README.md"] == "doc" and kinds[".gitignore"] == "config"


def test_scan_excludes_the_eih_data_folder(project_dir):
    data = project_dir / "eih_data"
    data.mkdir()
    (data / "x.py").write_text("def x():\n    pass\n")
    assert "eih_data/x.py" in {e.path for e in scanner.scan(project_dir).files}
    assert "eih_data/x.py" not in {e.path for e in scanner.scan(project_dir, extra_excluded=[data]).files}


def test_check_path_applies_the_same_rules(project_dir):
    assert scanner.check_path(project_dir, "app/auth.py").kind == "code"
    for p in ("secrets/keys.py", "server.log", "web/generated.js", "node_modules/left-pad/index.js",
              "myenv/tool.py", "big_notes.txt", "logo.png", "../outside.py", "app/missing.py"):
        assert scanner.check_path(project_dir, p) is None, p


def test_python_definitions_calls_and_imports():
    src = (FIXTURE / "app" / "auth.py").read_text(encoding="utf-8")
    f = python_facts(src)
    defs = {(s.qualname, s.kind, s.method) for s in f.symbols}
    assert ("login", "function", "ast") in defs and ("AuthService.login", "method", "ast") in defs
    assert ("AuthService", "class", "ast") in defs
    login = next(s for s in f.symbols if s.qualname == "login")
    assert (login.start_line, login.end_line) == (21, 25)
    calls = {(r.name, r.context) for r in f.refs if r.kind == "call"}
    assert ("get_user", "login") in calls and ("login", "AuthService.login") in calls
    imports = {(r.name, r.target) for r in f.refs if r.kind == "import"}
    assert ("get_user", "app.db") in imports and ("SECRET_SALT", "app.config") in imports


def test_python_relative_import_and_use_refs():
    f = python_facts("from . import db\nfrom .auth import login\nx = run(login)\n")
    assert [(i.spec, i.level, i.names) for i in f.imports] == [("", 1, ["db"]), ("auth", 1, ["login"])]
    assert any(r.kind == "use" and r.name == "login" for r in f.refs)


def test_js_regex_symbols_imports_and_calls():
    src = (
        "import { formatUser, shout as yell } from './util.js'\n"
        "import React from 'react'\n"
        "export async function fetchUser(id) {\n  return formatUser(await get(id)) // call()\n}\n"
        "export const add = (a, b) => a + b\n"
        "class Api {\n  async login(u) {\n    return post('/login(x)')\n  }\n}\n"
    )
    f = regex_facts(src, "javascript")
    defs = {(s.qualname, s.kind) for s in f.symbols}
    assert {("fetchUser", "function"), ("add", "function"), ("Api", "class"), ("Api.login", "method")} <= defs
    assert [i.spec for i in f.imports] == ["./util.js", "react"]
    assert {r.name for r in f.refs if r.kind == "import"} >= {"formatUser", "shout", "React"}
    calls = {r.name for r in f.refs if r.kind == "call"}
    assert {"formatUser", "get", "post"} <= calls
    assert "call" not in calls and "x" not in calls  # comments and strings are blanked
    assert "fetchUser" not in calls  # its own definition line is not a call


def test_regex_other_languages():
    go = regex_facts('package main\nimport (\n  "fmt"\n  "example.com/app/db"\n)\nfunc (s *Srv) Login(u string) error {\n  return db.Find(u)\n}\n', "go")
    assert ("Login", "function") in {(s.name, s.kind) for s in go.symbols}
    assert [i.spec for i in go.imports] == ["fmt", "example.com/app/db"]
    java = regex_facts("import com.shop.Db;\npublic class Auth {\n  public User login(String u) {\n    return Db.find(u);\n  }\n}\n", "java")
    assert {("Auth", "class"), ("Auth.login", "method")} <= {(s.qualname, s.kind) for s in java.symbols}
    rust = regex_facts("use crate::db::find;\npub fn login(u: &str) -> bool {\n    find(u)\n}\n", "rust")
    assert ("login", "function") in {(s.name, s.kind) for s in rust.symbols}


def test_tree_sitter_definitions_are_merged_when_present():
    parsed = {"ok": True, "nodes": [
        {"type": "export_statement", "name": "fetchUser", "start_row": 2, "end_row": 4, "members": []},
        {"type": "class_declaration", "name": "Api", "start_row": 6, "end_row": 10,
         "members": [{"type": "method_definition", "name": "login", "start_row": 7, "end_row": 9}]}]}
    src = "\n\nexport function fetchUser(id) {\n  return 1\n}\n\nclass Api {\n  login(u) {\n    return 2\n  }\n}\n"
    f = extract(src, "javascript", parsed)
    got = {(s.qualname, s.kind, s.method) for s in f.symbols}
    assert ("fetchUser", "function", "tree_sitter") in got and ("Api.login", "method", "tree_sitter") in got


def test_resolve_imports():
    files = {"app/__init__.py", "app/auth.py", "app/db.py", "app/routes.py", "web/api.js", "web/util.js",
             "src/pkg/core.py", "web/components/index.ts"}
    from project_mode.modules import _python_index
    idx = _python_index(files)
    assert resolve_import("app/routes.py", "auth", 1, ["AuthService"], files, idx) == (["app/auth.py"], None)
    assert resolve_import("app/routes.py", "", 1, ["db"], files, idx) == (["app/db.py"], None)
    assert resolve_import("app/auth.py", "app.db", 0, ["get_user"], files, idx) == (["app/db.py"], None)
    assert resolve_import("x.py", "pkg.core", 0, [], files, idx) == (["src/pkg/core.py"], None)
    assert resolve_import("app/auth.py", "hashlib", 0, [], files, idx) == ([], "hashlib")
    assert resolve_import("web/api.js", "./util.js", 0, [], files, idx) == (["web/util.js"], None)
    assert resolve_import("web/api.js", "./components", 0, [], files, idx) == (["web/components/index.ts"], None)
    assert resolve_import("web/api.js", "@scope/lib/x", 0, [], files, idx) == ([], "@scope/lib")


def test_eihignore_and_large_data_files_are_skipped(project_dir):
    (project_dir / ".eihignore").write_text("eval/\n")
    (project_dir / "eval").mkdir()
    (project_dir / "eval" / "held_out.py").write_text("TASKS = []\n")
    (project_dir / "web" / ".eihignore").write_text("draft.js\n")
    (project_dir / "web" / "draft.js").write_text("export const d = 1\n")
    (project_dir / "results.json").write_text('{"rows": [' + ",".join(["1"] * 60_000) + "]}")
    (project_dir / "package.json").write_text('{"name": "shop"}\n')
    paths = {e.path for e in scanner.scan(project_dir).files}
    assert "eval/held_out.py" not in paths and "web/draft.js" not in paths
    assert "results.json" not in paths and "package.json" in paths
    assert scanner.check_path(project_dir, "eval/held_out.py") is None
    assert scanner.check_path(project_dir, "results.json") is None


def test_eih_repo_eihignore_hides_the_evaluation_data():
    root = Path(__file__).resolve().parents[2]
    assert (root / "benchmark" / "data" / "splits_v1.0.json").is_file()
    paths = {e.path for e in scanner.scan(root).files}
    for prefix in ("benchmark/data/", "experiments/results/", "docs/app_measurements/", "okf_bundles/"):
        assert not any(p.startswith(prefix) for p in paths), prefix
    assert scanner.check_path(root, "benchmark/data/splits_v1.0.json") is None
    assert "project_mode/scanner.py" in paths and "benchmark/dataset.py" in paths
