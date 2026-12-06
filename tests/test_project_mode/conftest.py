"""Shared fixtures for Project-mode tests: a temp copy of the sample project (plus files that must be
skipped), an in-memory Qdrant and a deterministic stand-in embedder (plumbing only: these tests check
what is indexed and where, never answer quality)."""

from __future__ import annotations

import hashlib
import math
import os
import re
import shutil
from pathlib import Path

import pytest

os.environ.setdefault("HF_HUB_OFFLINE", "1")  # the chunker's BGE tokenizer comes from the local cache

from project_mode.manager import ProjectManager  # noqa: E402
from project_mode.vectors import ProjectVectors, make_client  # noqa: E402

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "project_mode" / "sample_project"


class HashEmbedder:
    """Bag-of-words hashed into 384 dims, L2-normalised. Deterministic, no model."""

    embedding_dimension = 384

    def __init__(self):
        self.calls = 0
        self.texts = 0

    def embed_text(self, text: str):
        v = [0.0] * 384
        for tok in re.findall(r"[a-z0-9]+", text.lower()):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % 384] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed_batch(self, texts, batch_size=None):
        self.calls += 1
        self.texts += len(texts)
        return [self.embed_text(t) for t in texts]


def add_noise(root: Path) -> None:
    """Files and folders the indexer must skip."""
    (root / "node_modules" / "left-pad").mkdir(parents=True)
    (root / "node_modules" / "left-pad" / "index.js").write_text("module.exports = function leftPad() {}\n")
    (root / ".venv-test" / "lib").mkdir(parents=True)
    (root / ".venv-test" / "lib" / "site.py").write_text("def venv_thing():\n    pass\n")
    (root / "myenv").mkdir()
    (root / "myenv" / "pyvenv.cfg").write_text("home = C:/Python311\n")
    (root / "myenv" / "tool.py").write_text("def env_tool():\n    pass\n")
    (root / "app" / "__pycache__").mkdir()
    (root / "app" / "__pycache__" / "auth.cpython-311.pyc").write_bytes(b"\x00\x01binary")
    (root / "dist").mkdir()
    (root / "dist" / "bundle.js").write_text("function bundled() {}\n")
    (root / "secrets").mkdir()
    (root / "secrets" / "keys.py").write_text("API_KEY = 'never-index-me'\n")
    (root / "server.log").write_text("log line\n")
    (root / "package-lock.json").write_text("{}\n")
    (root / "big_notes.txt").write_text("x " * 600_000)  # > 1 MB
    (root / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00binary")
    (root / "data.json").write_bytes(b'{"a": 1}\x00\x00')  # binary despite the extension
    (root / "web" / ".gitignore").write_text("generated.js\n")
    (root / "web" / "generated.js").write_text("export function generated() {}\n")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("[core]\n")


@pytest.fixture
def project_dir(tmp_path: Path) -> Path:
    root = tmp_path / "sample_project"
    shutil.copytree(FIXTURE, root)
    add_noise(root)
    return root


@pytest.fixture
def embedder() -> HashEmbedder:
    return HashEmbedder()


@pytest.fixture
def vectors():
    v = ProjectVectors(make_client("memory"))
    yield v
    v.close()


@pytest.fixture
def manager(tmp_path: Path, vectors, embedder):
    from core.inference import load_app_config
    cfg = {**load_app_config()["projects"], "watch": False, "watch_debounce_s": 0.3}
    m = ProjectManager(tmp_path / "eih_data", cfg=cfg, vectors=vectors, embedder=embedder, syntax=None,
                       temp_guard=False)
    yield m
    m.close()


def snapshot(root: Path):
    """Every file under root with its bytes and mtime (to prove indexing never writes to the project)."""
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            st = p.stat()
            out[p.relative_to(root).as_posix()] = (st.st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
    return out
