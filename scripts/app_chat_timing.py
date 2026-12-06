"""
App chat timing (application only, never used by Systems A-E).

POSTs each question to the running API's ``/chat/stream`` and records, per question, the
wall-clock time (MEASURED, client side, from sending the request) to the first ``context``,
first ``delta``, last ``delta``, ``checking``, ``answer`` and ``proposals`` events; the server's
``stage_ms``, latency and tokens; the navigator's ``llm_calls`` / ``ms``; whether the answer model
was cold-started (``generation_extra.cold_start``); and Ollama's loaded models (``/api/ps``)
before and after. With ``--server-log`` the API's log lines written during the question that
mention "Ollama cold start" are recorded too.

GPU rules (CLAUDE.md): NVML is read once before each question (temperature only, never in a
loop); the script waits ``--gap`` seconds (default 20) between questions and pauses while the
GPU is above 85 C.

Usage (API already running):
    .venv311\\Scripts\\python.exe -m scripts.app_chat_timing --base http://127.0.0.1:8010 --out timing.json
    ... --model qwen2.5-coder:3b   # override the chat model for this run (client value wins)
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

QUESTIONS = [
    "How does Flask dispatch a request to a view function?",
    "How does FastAPI validate a request body with Pydantic?",
    "How does pytest discover test files?",
]
MAX_TEMP_C = 85


def gpu_temperature() -> Optional[int]:
    """One NVML read (no polling)."""
    try:
        import pynvml
        pynvml.nvmlInit()
        try:
            h = pynvml.nvmlDeviceGetHandleByIndex(0)
            return int(pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU))
        finally:
            pynvml.nvmlShutdown()
    except Exception:  # noqa: BLE001 - no GPU / no pynvml: just skip the check
        return None


def ollama_ps(ollama: str) -> List[Dict[str, Any]]:
    try:
        models = httpx.get(f"{ollama}/api/ps", timeout=5).json().get("models", [])
    except Exception as exc:  # noqa: BLE001
        return [{"error": str(exc)[:200]}]
    return [{"model": m.get("name"), "size_vram": m.get("size_vram"), "size": m.get("size"),
             "expires_at": m.get("expires_at")} for m in models]


def parse_sse(lines) -> Any:
    event, data = None, []
    for line in lines:
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
        elif line == "" and event is not None:
            yield event, json.loads("\n".join(data)) if data else None
            event, data = None, []


def ask(base: str, question: str, body_extra: Dict[str, Any], timeout: float) -> Dict[str, Any]:
    body = {"question": question, **body_extra}
    t0 = time.perf_counter()
    first: Dict[str, float] = {}
    last_delta = None
    deltas = 0
    text: List[str] = []
    answer: Dict[str, Any] = {}
    proposals: Optional[Dict[str, Any]] = None
    order: List[str] = []
    with httpx.Client(timeout=timeout) as client:
        with client.stream("POST", f"{base}/chat/stream", json=body) as resp:
            if resp.status_code != 200:
                return {"question": question, "error": f"HTTP {resp.status_code}: {resp.read()[:300]!r}"}
            for event, data in parse_sse(resp.iter_lines()):
                t = round((time.perf_counter() - t0) * 1000, 1)
                first.setdefault(event, t)
                if not order or order[-1] != event:
                    order.append(event)
                if event == "delta":
                    deltas += 1
                    last_delta = t
                    text.append(data or "")
                elif event == "answer":
                    answer = data or {}
                elif event == "proposals":
                    proposals = data
                elif event == "error":
                    answer = {"error": data}
    total = round((time.perf_counter() - t0) * 1000, 1)
    m = answer.get("measurements") or {}
    nav = m.get("navigation") or {}
    extra = answer.get("generation_extra") or {}
    cold = extra.get("cold_start")
    return {
        "question": question,
        "ms_to": {"conversation": first.get("conversation"), "navigation": first.get("navigation"),
                  "context": first.get("context"), "first_delta": first.get("delta"), "last_delta": last_delta,
                  "checking": first.get("checking"), "answer": first.get("answer"),
                  "proposals": first.get("proposals"), "stream_end": total},
        "event_order": order, "deltas": deltas,
        "server_latency_ms": answer.get("latency_ms"), "stage_ms": answer.get("stage_ms"),
        "model_id": answer.get("model_id"), "model_digest": m.get("model_digest") or extra.get("model_digest"),
        "input_tokens": answer.get("input_tokens"), "output_tokens": answer.get("output_tokens"),
        "retrieval_mode": answer.get("retrieval_mode"),
        "navigation": {"mode": nav.get("mode"), "model_id": nav.get("model_id"), "llm_calls": nav.get("llm_calls"),
                       "ms": nav.get("ms"), "llm_ms": nav.get("llm_ms")} if nav else None,
        "answer_model_cold_start": ({"wall_ms": cold.get("wall_ms"), "ollama_load_ms": cold.get("ollama_load_ms")}
                                    if cold else None),
        "citations": answer.get("citations"), "invalid_citations": answer.get("invalid_citations"),
        "code_citations": [c for c in (answer.get("citations") or []) if str(c).startswith("code:")],
        "proposals_count": (len((proposals or {}).get("proposals") or []) if proposals is not None
                            else len(answer.get("proposals") or [])),
        "proposals_event": proposals is not None,
        "answer_text": answer.get("answer") or "".join(text),
        "error": answer.get("error"),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--ollama", default="http://localhost:11434")
    ap.add_argument("--out", required=True, help="JSON file for the results")
    ap.add_argument("--label", default="")
    ap.add_argument("--model", default=None, help="chat model_id sent by the client (default: server's choice)")
    ap.add_argument("--navigate", choices=["true", "false"], default=None,
                    help="send navigate explicitly (default: server's choice)")
    ap.add_argument("--propose", choices=["true", "false"], default=None,
                    help="send propose_updates explicitly (default: server's choice)")
    ap.add_argument("--gap", type=float, default=20.0, help="seconds between questions")
    ap.add_argument("--timeout", type=float, default=600.0)
    ap.add_argument("--server-log", default=None, help="API log file to scan for 'Ollama cold start' lines")
    ap.add_argument("--only", type=int, nargs="*", default=None, help="1-based question numbers to run")
    args = ap.parse_args()

    extra: Dict[str, Any] = {}
    if args.model:
        extra["model_id"] = args.model
    if args.navigate:
        extra["navigate"] = args.navigate == "true"
    if args.propose:
        extra["propose_updates"] = args.propose == "true"

    status: Dict[str, Any] = {}
    try:
        status = httpx.get(f"{args.base}/status", timeout=30).json().get("services", {}).get("warm_up", {})
    except Exception as exc:  # noqa: BLE001
        status = {"error": str(exc)[:200]}

    log = Path(args.server_log) if args.server_log else None
    runs = []
    picks = args.only or list(range(1, len(QUESTIONS) + 1))
    for n, i in enumerate(picks):
        q = QUESTIONS[i - 1]
        if n:
            time.sleep(args.gap)
        temp = gpu_temperature()
        while temp is not None and temp > MAX_TEMP_C:
            print(f"GPU {temp} C > {MAX_TEMP_C} C, pausing 60 s")
            time.sleep(60)
            temp = gpu_temperature()
        before = ollama_ps(args.ollama)
        log_pos = log.stat().st_size if log and log.exists() else 0
        r = ask(args.base, q, extra, args.timeout)
        r["gpu_temp_c_before"] = temp
        r["ollama_ps_before"] = before
        r["ollama_ps_after"] = ollama_ps(args.ollama)
        if log and log.exists():
            with log.open("rb") as f:
                f.seek(log_pos)
                new = f.read().decode("utf-8", errors="replace")
            r["server_log_cold_starts"] = [ln.strip()[-160:] for ln in new.splitlines() if "cold start" in ln]
        runs.append(r)
        ms = r.get("ms_to") or {}
        print(f"Q{i}: context {ms.get('context')} ms, first delta {ms.get('first_delta')} ms, "
              f"last delta {ms.get('last_delta')} ms, answer {ms.get('answer')} ms, "
              f"proposals {ms.get('proposals')} ms; nav {r.get('navigation')}; "
              f"cold(answer) {r.get('answer_model_cold_start')}; citations {r.get('citations')}"
              + (f"; ERROR {r['error']}" if r.get("error") else ""))

    out = {"label": args.label, "base": args.base, "request_extra": extra, "warm_up": status,
           "tiers": {"ms_to": "MEASURED (client wall clock)", "stage_ms": "MEASURED (server)"},
           "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "runs": runs}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
