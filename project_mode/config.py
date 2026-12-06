"""Project-mode settings: the ``app.projects`` section of configs/inference.yaml (application only)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from core.config import PROJECT_ROOT
from core.inference import app_config


def projects_config() -> Dict[str, Any]:
    return dict(app_config()["projects"])


def data_dir(cfg: Dict[str, Any] | None = None) -> Path:
    """Absolute data directory (relative values are relative to the EIH repository root)."""
    raw = Path(str((cfg or projects_config())["data_dir"])).expanduser()
    return raw if raw.is_absolute() else (PROJECT_ROOT / raw)


def project_model(cfg: Dict[str, Any] | None = None) -> str:
    """The ONE Project-mode model setting (app.projects.model)."""
    return str((cfg or projects_config())["model"])
