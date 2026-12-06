"""Measure five hand-written project-chat questions on EIH and the fixture, using local services only.

Run from the repository root with the API stopped:
  python -m scripts.project_chat_check

The script stores its isolated project indexes under data/user_projects and refuses to overwrite
the dated report. It reads the project and fixture; it does not edit either.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

os.environ.setdefault("HF_HUB_OFFLINE", "1")

from core.config import PROJECT_ROOT  # noqa: E402
from project_mode.manager import ProjectManager  # noqa: E402

QUESTIONS = {
    "eih": [
        "How does Project mode decide which files to index?",
        "How does the chat gate detect small talk?",
        "Where is build_module_map defined?",
        "What would I need to change to add a new chat page?",
        "How are project chat answers streamed to the browser?",
    ],
    "fixture": [
        "How does login work?",
        "How are passwords hashed?",
        "Where is get_user called?",
        "What would I need to change to add password reset?",
        "How does registration work?",
    ],
}


def _citation_checks(client, pid: str, answer: Dict[str, Any]) -> List[Dict[str, Any]]:
    checks = []
    for citation in answer.get("citations") or []:
        match = re.fullmatch(r"code:(\d+)", citation)
        if not match:
            checks.append({"citation": citation, "valid_reference": False, "file_read": False})
            continue
        number = int(match.group(1))
        evidence = next((item for item in answer.get("code_evidence") or [] if item.get("n") == number), None)
        if not evidence or not evidence.get("source_path") or not evidence.get("start_line") or not evidence.get("end_line"):
            checks.append({"citation": citation, "valid_reference": False, "file_read": False})
            continue
        response = client.get(f"/projects/{pid}/file", params={
            "path": evidence["source_path"], "start": evidence["start_line"], "end": evidence["end_line"],
        })
        checks.append({
            "citation": citation,
            "valid_reference": True,
            "file_read": response.status_code == 200,
            "source_path": evidence["source_path"],
            "start_line": evidence["start_line"],
            "end_line": evidence["end_line"],
            "returned_lines": len(response.json().get("content", "").splitlines()) if response.status_code == 200 else 0,
        })
    return checks


def main() -> None:
    from apps.api import services
    from apps.api.main import app
    from core.inference import app_config
    from fastapi.testclient import TestClient

    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--out",
        default=str(PROJECT_ROOT / "docs" / "app_measurements" / "2026-12-07_project_chat" / "chat_check_latency_after.json"),
    )
    ap.add_argument(
        "--baseline",
        default=str(PROJECT_ROOT / "docs" / "app_measurements" / "2026-12-07_project_chat" / "chat_check_final_v4.json"),
    )
    args = ap.parse_args()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    data_dir = PROJECT_ROOT / "data" / "user_projects" / f"phase2_chat_check_{stamp}"
    report_path = Path(args.out)
    baseline_path = Path(args.baseline)
    if report_path.exists():
        raise FileExistsError(f"refusing to overwrite {report_path}")
    if not baseline_path.is_file():
        raise FileNotFoundError(f"baseline report not found: {baseline_path}")
    baseline_report = json.loads(baseline_path.read_text(encoding="utf-8"))
    baseline = {
        project: {row["question"]: row["elapsed_ms"] for row in rows}
        for project, rows in baseline_report["projects"].items()
    }
    for project, questions in QUESTIONS.items():
        if set(baseline.get(project, {})) != set(questions):
            raise ValueError(f"baseline questions do not match the current {project} question set")

    manager = ProjectManager(data_dir=data_dir, watch=False)
    services._project_manager = manager
    client = TestClient(app)
    app_settings = app_config()
    chat_settings = app_settings["chat"]
    project_model = str(manager.cfg.get("model"))
    chat_model = services.chat_model_id()
    if (chat_model != "qwen2.5-coder:7b" or project_model != chat_model
            or chat_settings.get("navigator_model") != "same" or chat_settings.get("propose_updates") is not False
            or not app_settings["api"].get("prefer_ipv4_localhost")
            or not getattr(socket.getaddrinfo, "_eih_ipv4_first", False)):
        raise RuntimeError("single-model / no-proposals / IPv4 app settings are not active")
    warm_state = services.warm_chat_model()
    report: Dict[str, Any] = {
        "tier": "MEASURED",
        "run_at_utc": datetime.now(timezone.utc).isoformat(),
        "machine_id": None,
        "model_id": project_model,
        "scope_min_score": manager.cfg.get("scope_min_score"),
        "question_source": "five hand-written questions per project; not a benchmark",
        "baseline_report": str(baseline_path),
        "baseline_note": "Prior measured totals only; stage timings and model residency were not recorded.",
        "speed_settings": {
            "chat_model": chat_model,
            "project_model": project_model,
            "navigator_model": chat_settings.get("navigator_model"),
            "propose_updates": chat_settings.get("propose_updates"),
            "chat_keep_alive": chat_settings.get("keep_alive"),
            "warm_model_on_start": chat_settings.get("warm_model_on_start"),
            "prefer_ipv4_localhost": app_settings["api"].get("prefer_ipv4_localhost"),
            "ipv4_first_active": getattr(socket.getaddrinfo, "_eih_ipv4_first", False),
            "project_chat_max_generation_attempts": 1,
            "model_warm_state": warm_state,
        },
        "projects": {},
    }

    try:
        roots = {
            "eih": PROJECT_ROOT,
            "fixture": PROJECT_ROOT / "tests" / "fixtures" / "project_mode" / "sample_project",
        }
        project_ids = {}
        for name, root in roots.items():
            record = manager.open(str(root), index=False)
            manager.reindex(record["id"], wait=True)
            project_ids[name] = record["id"]

        for name, questions in QUESTIONS.items():
            pid = project_ids[name]
            rows = []
            for question in questions:
                start = time.perf_counter()
                response = client.post(f"/projects/{pid}/chat", json={"question": question})
                elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
                if response.status_code != 200:
                    raise RuntimeError(f"{name} chat failed ({response.status_code}): {response.text}")
                answer = response.json()
                report["machine_id"] = (answer.get("measurements") or {}).get("machine_id") or report["machine_id"]
                baseline_ms = baseline[name][question]
                rows.append({
                    "question": question,
                    "intent": answer.get("intent"),
                    "mode": answer.get("mode"),
                    "baseline_elapsed_ms": baseline_ms,
                    "elapsed_ms": elapsed_ms,
                    "elapsed_change_ms": round(elapsed_ms - baseline_ms, 1),
                    "server_latency_ms": answer.get("latency_ms"),
                    "stage_ms": answer.get("stage_ms", {}),
                    "input_tokens": answer.get("input_tokens", 0),
                    "output_tokens": answer.get("output_tokens", 0),
                    "generation_attempts": answer.get("generation_attempts", 0),
                    "retry_count": answer.get("retry_count", 0),
                    "navigator_calls": answer.get("navigator_calls", 0),
                    "proposal_calls": answer.get("proposal_calls", 0),
                    "citations": answer.get("citations", []),
                    "invalid_citations": answer.get("invalid_citations", []),
                    "citation_validation": answer.get("citation_validation"),
                    "insufficient_evidence": answer.get("insufficient_evidence", False),
                    "code_evidence": answer.get("code_evidence", []),
                    "citation_file_checks": _citation_checks(client, pid, answer),
                    "answer": answer.get("answer", ""),
                    "model_digest": (answer.get("generation_extra") or {}).get("model_digest"),
                })
                stages = answer.get("stage_ms") or {}
                print(
                    f"{name}: {answer.get('intent')} {elapsed_ms:.1f} ms "
                    f"(retrieval={stages.get('retrieval', 0)}; generation={stages.get('generation', 0)}; "
                    f"validation={stages.get('validation', 0)}); citations={answer.get('citations', [])}"
                )
            report["projects"][name] = rows
    finally:
        manager.close()

    report["summary"] = {
        name: {
            "question_count": len(rows),
            "baseline_total_ms": round(sum(row["baseline_elapsed_ms"] for row in rows), 1),
            "after_total_ms": round(sum(row["elapsed_ms"] for row in rows), 1),
            "baseline_mean_ms": round(sum(row["baseline_elapsed_ms"] for row in rows) / len(rows), 1),
            "after_mean_ms": round(sum(row["elapsed_ms"] for row in rows) / len(rows), 1),
        }
        for name, rows in report["projects"].items()
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()
