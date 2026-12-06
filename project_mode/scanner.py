"""
Which files of a user's project are indexed.

Rules, in order:
  1. Default skips: VCS folders, dependency/virtual-env folders (``node_modules``, ``.venv*``,
     any folder with a ``pyvenv.cfg``), caches, ``dist``/``build`` output, the EIH data folder.
  2. ``.gitignore`` and ``.eihignore`` files (root and nested, plus ``.git/info/exclude``), via
     pathspec's git-compatible matcher. ``.eihignore`` (same syntax) excludes what git keeps but the
     copilot should not read (data, results, evaluation sets). A path ignored by any of them is skipped (negations work inside one
     file; across files the deeper file cannot re-include what a parent ignored, a simplification).
  3. Only known code / docs / config files; lock files and minified bundles are skipped.
  4. Files larger than ``max_file_bytes`` and binary files (a NUL byte in the first 8 KB) are skipped;
     data-format files (JSON / YAML / XML / CSV) larger than ``max_data_file_bytes`` are data, not config.

The scanner only reads; it never writes to the project.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import pathspec

DEFAULT_SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", "dist", "build",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", ".nox", ".eggs", ".next", ".nuxt",
    ".gradle", ".idea", ".vscode", ".cache", "site-packages", ".parcel-cache", ".turbo",
}
SKIP_DIR_PREFIXES = (".venv",)
SKIP_DIR_SUFFIXES = (".egg-info",)

CODE_EXT: Dict[str, str] = {
    ".py": "python", ".pyi": "python", ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript",
    ".cjs": "javascript", ".ts": "typescript", ".tsx": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".java": "java", ".go": "go", ".rs": "rust", ".c": "c", ".h": "c", ".cpp": "cpp", ".cc": "cpp",
    ".cxx": "cpp", ".hpp": "cpp", ".hh": "cpp", ".cs": "csharp", ".rb": "ruby", ".kt": "kotlin", ".kts": "kotlin",
    ".scala": "scala", ".swift": "swift", ".php": "php", ".sh": "shell", ".bash": "shell", ".ps1": "powershell",
    ".bat": "batch", ".cmd": "batch", ".sql": "sql", ".vue": "vue", ".svelte": "svelte", ".html": "html",
    ".css": "css", ".scss": "scss", ".lua": "lua", ".r": "r", ".dart": "dart",
}
DOC_EXT: Dict[str, str] = {".md": "markdown", ".markdown": "markdown", ".rst": "rst", ".txt": "text", ".adoc": "asciidoc"}
CONFIG_EXT: Dict[str, str] = {
    ".yaml": "yaml", ".yml": "yaml", ".toml": "toml", ".json": "json", ".ini": "ini", ".cfg": "ini",
    ".xml": "xml", ".gradle": "gradle",
}
CONFIG_NAMES: Dict[str, str] = {
    "dockerfile": "dockerfile", "makefile": "makefile", "procfile": "text", ".env.example": "text",
    "requirements.txt": "text", ".gitignore": "text", "docker-compose.yml": "yaml",
}
LOCK_FILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "cargo.lock", "composer.lock",
              "gemfile.lock", "pipfile.lock", "uv.lock", "go.sum"}
BINARY_SNIFF = 8192
DATA_LANGS = {"json", "yaml", "xml", "toml"}
IGNORE_FILES = (".gitignore", ".eihignore")


@dataclass(frozen=True)
class FileEntry:
    path: str          # project-relative, POSIX separators
    abs_path: Path
    size: int
    mtime_ns: int
    language: str
    kind: str          # code | test | doc | config


@dataclass
class ScanResult:
    files: List[FileEntry] = field(default_factory=list)
    skipped: Dict[str, int] = field(default_factory=dict)

    def skip(self, reason: str) -> None:
        self.skipped[reason] = self.skipped.get(reason, 0) + 1


def classify(rel_path: str) -> Optional[Tuple[str, str]]:
    """(language, kind) of an indexable file, or None."""
    name = rel_path.rsplit("/", 1)[-1]
    low = name.lower()
    if low in LOCK_FILES or low.endswith((".min.js", ".min.css", ".map", ".bundle.js")):
        return None
    if low in CONFIG_NAMES:
        return CONFIG_NAMES[low], "config"
    ext = os.path.splitext(low)[1]
    if ext in CODE_EXT:
        return CODE_EXT[ext], "test" if is_test_path(rel_path) else "code"
    if ext in DOC_EXT:
        return DOC_EXT[ext], "doc"
    if ext in CONFIG_EXT:
        return CONFIG_EXT[ext], "config"
    return None


def is_test_path(rel_path: str) -> bool:
    parts = rel_path.lower().split("/")
    name = parts[-1]
    if any(p in ("tests", "test", "__tests__", "spec", "specs") for p in parts[:-1]):
        return True
    stem = name.split(".", 1)[0]
    return (stem.startswith("test_") or stem.endswith("_test") or ".test." in name or ".spec." in name
            or stem.endswith("test") and name.endswith((".java", ".kt", ".go", ".cs")))


def skip_dir(name: str, abs_dir: Path) -> bool:
    low = name.lower()
    if low in DEFAULT_SKIP_DIRS or low.startswith(SKIP_DIR_PREFIXES) or low.endswith(SKIP_DIR_SUFFIXES):
        return True
    return (abs_dir / "pyvenv.cfg").is_file()  # any virtual environment, whatever its name


def is_binary(path: Path) -> bool:
    try:
        with open(path, "rb") as fh:
            return b"\x00" in fh.read(BINARY_SNIFF)
    except OSError:
        return True


class IgnoreRules:
    """All .gitignore files of a project (loaded while walking) plus .git/info/exclude."""

    def __init__(self, root: Path, extra_excluded: Iterable[Path] = ()):
        self.root = root
        self._specs: List[Tuple[str, pathspec.PathSpec]] = []  # (base dir relative POSIX, spec)
        self._loaded: set = set()
        self.excluded = [Path(p).resolve() for p in extra_excluded]
        info = root / ".git" / "info" / "exclude"
        if info.is_file():
            self._add("", info)

    def _add(self, base: str, file: Path) -> None:
        try:
            lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return
        spec = pathspec.GitIgnoreSpec.from_lines(lines)
        self._specs.append((base, spec))

    def load_dir(self, rel_dir: str) -> None:
        if rel_dir in self._loaded:
            return
        self._loaded.add(rel_dir)
        for fname in IGNORE_FILES:
            gi = (self.root / rel_dir / fname) if rel_dir else (self.root / fname)
            if gi.is_file():
                self._add(rel_dir, gi)

    def load_ancestors(self, rel_path: str) -> None:
        parts = rel_path.split("/")[:-1]
        self.load_dir("")
        for i in range(1, len(parts) + 1):
            self.load_dir("/".join(parts[:i]))

    def ignored(self, rel_path: str, is_dir: bool = False) -> bool:
        target = rel_path + ("/" if is_dir else "")
        for base, spec in self._specs:
            if base:
                if not rel_path.startswith(base + "/"):
                    continue
                sub = target[len(base) + 1:]
            else:
                sub = target
            if sub and spec.match_file(sub):
                return True
        return False

    def is_excluded_abs(self, abs_path: Path) -> bool:
        for ex in self.excluded:
            try:
                abs_path.resolve().relative_to(ex)
                return True
            except ValueError:
                continue
        return False


def _entry(root: Path, rel: str, rules: IgnoreRules, max_bytes: int, result: Optional[ScanResult],
           max_data_bytes: int = 100_000) -> Optional[FileEntry]:
    def skip(reason: str) -> None:
        if result is not None:
            result.skip(reason)

    kind = classify(rel)
    if kind is None:
        skip("unsupported_type")
        return None
    abs_path = root / rel
    try:
        st = abs_path.stat()
    except OSError:
        skip("unreadable")
        return None
    if st.st_size > max_bytes:
        skip("too_large")
        return None
    if kind[0] in DATA_LANGS and kind[1] == "config" and st.st_size > max_data_bytes:
        skip("large_data_file")
        return None
    if st.st_size == 0:
        skip("empty")
        return None
    if is_binary(abs_path):
        skip("binary")
        return None
    return FileEntry(rel, abs_path, st.st_size, st.st_mtime_ns, kind[0], kind[1])


def scan(root: Path, max_file_bytes: int = 1_000_000, extra_excluded: Iterable[Path] = (),
         max_data_file_bytes: int = 100_000) -> ScanResult:
    """Every indexable file of the project at ``root`` (sorted by path)."""
    root = Path(root).resolve()
    rules = IgnoreRules(root, extra_excluded)
    result = ScanResult()
    for dirpath, dirnames, filenames in os.walk(root):
        d = Path(dirpath)
        rel_dir = d.relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        rules.load_dir(rel_dir)
        keep = []
        for name in sorted(dirnames):
            rel = f"{rel_dir}/{name}" if rel_dir else name
            sub = d / name
            if sub.is_symlink():
                result.skip("symlink_dir")
            elif skip_dir(name, sub):
                result.skip("default_skip_dir")
            elif rules.ignored(rel, is_dir=True):
                result.skip("gitignored_dir")
            elif rules.is_excluded_abs(sub):
                result.skip("eih_data_dir")
            else:
                keep.append(name)
        dirnames[:] = keep
        for name in sorted(filenames):
            rel = f"{rel_dir}/{name}" if rel_dir else name
            if rules.ignored(rel):
                result.skip("gitignored")
                continue
            if (d / name).is_symlink():
                result.skip("symlink")
                continue
            e = _entry(root, rel, rules, max_file_bytes, result, max_data_file_bytes)
            if e is not None:
                result.files.append(e)
    result.files.sort(key=lambda e: e.path)
    return result


def check_path(root: Path, rel_path: str, max_file_bytes: int = 1_000_000,
               extra_excluded: Iterable[Path] = (), max_data_file_bytes: int = 100_000) -> Optional[FileEntry]:
    """The FileEntry of one project file if it would be indexed by ``scan`` (else None).

    Used by incremental updates, so a changed file goes through exactly the same rules."""
    root = Path(root).resolve()
    rel_path = rel_path.strip("/")
    if not rel_path or rel_path.startswith("../"):
        return None
    rules = IgnoreRules(root, extra_excluded)
    rules.load_ancestors(rel_path)
    parts = rel_path.split("/")
    for i in range(1, len(parts)):
        sub_rel = "/".join(parts[:i])
        sub = root / sub_rel
        if sub.is_symlink() or skip_dir(parts[i - 1], sub) or rules.ignored(sub_rel, is_dir=True) \
                or rules.is_excluded_abs(sub):
            return None
    if rules.ignored(rel_path) or (root / rel_path).is_symlink() or not (root / rel_path).is_file():
        return None
    return _entry(root, rel_path, rules, max_file_bytes, None, max_data_file_bytes)
