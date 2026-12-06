"""
Engineering Intelligence Hub — inference configuration loader
=============================================================
Loads `configs/inference.yaml`, the single source of truth for generation
settings (model, routing ladder, num_ctx, num_gpu, temperature, seed, output
limit) shared by Systems A–E and every routing tier. Nothing else defines
these values; everything that needs them imports `inference_config()`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

import yaml

INFERENCE_YAML = Path(__file__).resolve().parent.parent / "configs" / "inference.yaml"


@dataclass(frozen=True)
class InferenceConfig:
    provider: str
    fixed_model: str
    fallback_model: str
    routing_ladder: Dict[str, str]
    options: Dict[str, Any] = field(default_factory=dict)
    max_output_tokens: int = 1024
    keep_alive: str = "30m"

    @property
    def num_ctx(self) -> int:
        return int(self.options["num_ctx"])

    @property
    def seed(self) -> int:
        return int(self.options["seed"])

    @property
    def temperature(self) -> float:
        return float(self.options["temperature"])

    @property
    def num_gpu(self) -> int:
        return int(self.options["num_gpu"])

    def model_options(self) -> Dict[str, Dict[str, Any]]:
        """Per-model Ollama options: the same options for every model this config can call."""
        models = {self.fixed_model, self.fallback_model, *self.routing_ladder.values()}
        shared = {k: v for k, v in self.options.items() if k not in ("temperature", "seed", "num_ctx")}
        return {m: dict(shared) for m in models}


def load_inference_config(path: Path = INFERENCE_YAML) -> InferenceConfig:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    required = ("provider", "fixed_model", "fallback_model", "routing_ladder", "options")
    missing = [k for k in required if k not in data]
    if missing:
        raise ValueError(f"{path} is missing {missing}")
    for key in ("num_ctx", "num_gpu", "temperature", "seed"):
        if key not in data["options"]:
            raise ValueError(f"{path} options is missing '{key}'")
    return InferenceConfig(
        provider=data["provider"], fixed_model=data["fixed_model"], fallback_model=data["fallback_model"],
        routing_ladder=dict(data["routing_ladder"]), options=dict(data["options"]),
        max_output_tokens=int(data.get("max_output_tokens", 1024)), keep_alive=str(data.get("keep_alive", "30m")),
    )


@lru_cache(maxsize=1)
def inference_config() -> InferenceConfig:
    return load_inference_config()


# --------------------------------------------------------------------------- application
# application only, never used by Systems A-E: the `app:` section of configs/inference.yaml
# holds chat-application settings (apps/api). The research loader above never reads it.

# Every default here is the chat's behaviour before the key existed, so a missing key changes nothing.
_APP_DEFAULTS: Dict[str, Any] = {"chat": {
    "history_turns": 6, "smalltalk_max_words": 8, "followup_max_words": 8,
    "chat_model": None,           # answer model; None = settings.model.default_model_id
    "navigate": True,             # OKF navigator on
    "navigator_model": None,      # None = settings.okf.navigator_model; "same" = the answer model
    "propose_updates": True,
    "k": 5,
    "code_k": 4,
    "keep_alive": None,           # None = the provider's (top-level keep_alive above)
    "warm_model_on_start": False,
    "scope_guard": False,         # off = every question reaches the model (apps/api/chat_gate.scope_check)
    "scope_okf_min_score": None,
    "scope_code_min_score": None,
}, "api": {
    "prefer_ipv4_localhost": False,  # apps/api/net.py
}, "projects": {                  # Project mode (project_mode/): the local code copilot for a user's own project
    "model": "qwen2.5-coder:7b",  # ONE setting: the copilot's answer model (any Ollama tag)
    "data_dir": "data/user_projects",  # registry, per-project indexes, backups (git-ignored)
    "qdrant_mode": "embedded",    # embedded = local files under data_dir/qdrant (no Docker); server = settings.vector_store
    "max_file_bytes": 1_000_000,  # larger files are skipped
    "max_data_file_bytes": 100_000,  # JSON/YAML/XML/TOML larger than this are data, not config: skipped
    "watch": True,                # re-index changed files automatically (watchdog)
    "watch_debounce_s": 1.5,
    "embed_batch": 64,
    "max_gpu_temp_c": 85,         # indexing pauses above this (one NVML read per batch group, never a loop)
    "tree_sitter": True,          # use the WASM tree-sitter service for non-Python code when Node is installed
    "chat_k": 8,                  # project chat: chunks in the prompt (plus the symbol facts)
    "max_context_chars": 20000,   # project chat: code in the prompt, ~6K tokens (window 12,288 incl. the answer)
    "max_output_tokens": 1024,
    "scope_min_score": None,      # project chat: top vector score for "about this project"; None = no score check
}}


def load_app_config(path: Path = INFERENCE_YAML) -> Dict[str, Any]:
    """The `app:` section (application only, never used by Systems A-E), defaults filled in."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    app = data.get("app") or {}
    out: Dict[str, Any] = {}
    for section, defaults in _APP_DEFAULTS.items():
        out[section] = {**defaults, **(app.get(section) or {})}
    return out


@lru_cache(maxsize=1)
def app_config() -> Dict[str, Any]:
    """Application only, never used by Systems A-E."""
    return load_app_config()
