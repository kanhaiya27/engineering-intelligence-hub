"""
App chat manual check for the repeated-answer bug and the off-topic guard (application only, never
used by Systems A-E).

Sends the messages below, in order, in ONE conversation to the running API's ``/chat/stream`` and
records per message: the mode the server chose, the wall-clock time to the ``answer`` event
(MEASURED, client side, from sending the request), the server latency, tokens, citations, notices,
the scope-check scores, and the first 300 characters of the answer. Then it reads the stored
conversation back (GET /conversations/<id>) and records each stored mode.

GPU rules (CLAUDE.md): NVML is read once before each message (temperature only, never in a loop);
the script waits ``--gap`` seconds (default 20) between messages and pauses while the GPU is above 85 C.

Usage (API already running, e.g. a copy on port 8010):
    .venv311\\Scripts\\python.exe -m scripts.app_chat_offtopic_check --base http://127.0.0.1:8010 --out check.json
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from scripts.app_chat_timing import MAX_TEMP_C, gpu_temperature

MESSAGES = [
    "How does Flask dispatch a request to a view function?",
    "what if  i want to understand the whole sdlc process give me a pdf",  # exact text of the bug report
    "how to make gajar ka halwa",
    "continue",
    "hi",
]


def _events(resp: httpx.Response, t0: float) -> Dict[str, Any]:
    out: Dict[str, Any] = {"events": {}}
    event = None
    for line in resp.iter_lines():
        if line.startswith("event:"):
            event = line[6:].strip()
            out["events"].setdefault(event, round(time.perf_counter() - t0, 3))
        elif line.startswith("data:") and event in ("conversation", "answer", "error"):
            out[event] = json.loads(line[5:].strip())
    return out


def ask(client: httpx.Client, base: str, message: str, cid: Optional[str], force: bool = False) -> Dict[str, Any]:
    body: Dict[str, Any] = {"question": message, "conversation_id": cid}
    if force:
        body["force"] = True
    t0 = time.perf_counter()
    with client.stream("POST", f"{base}/chat/stream", json=body) as resp:
        resp.raise_for_status()
        got = _events(resp, t0)
    ans = got.get("answer") or {}
    rel = ans.get("relevance") or {}
    return {
        "message": message, "force": force, "gpu_temp_c_before": None,
        "mode": ans.get("mode"), "seconds_to_answer": got["events"].get("answer"),
        "seconds_to_first_delta": got["events"].get("delta"), "server_latency_ms": ans.get("latency_ms"),
        "input_tokens": ans.get("input_tokens"), "output_tokens": ans.get("output_tokens"),
        "model_id": ans.get("model_id"), "citations": ans.get("citations"),
        "invalid_citations": ans.get("invalid_citations"), "notices": [n.get("kind") for n in ans.get("notices") or []],
        "followup_of": ans.get("followup_of"),
        "relevance": {k: rel.get(k) for k in ("in_scope", "decided", "okf_top_score", "code_top_score",
                                              "okf_min_score", "code_min_score", "forced", "ms")} if rel else None,
        "code_evidence": [c.get("source_path") for c in ans.get("code_evidence") or []],
        "answer_head": (ans.get("answer") or "")[:300], "error": (got.get("error") or {}).get("message"),
        "conversation_id": (got.get("conversation") or {}).get("conversation_id"),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8010")
    ap.add_argument("--out", required=True)
    ap.add_argument("--gap", type=float, default=20.0)
    ap.add_argument("--timeout", type=float, default=600.0)
    args = ap.parse_args()
    rows: List[Dict[str, Any]] = []
    cid: Optional[str] = None
    with httpx.Client(timeout=args.timeout) as client:
        for i, msg in enumerate(MESSAGES):
            if i:
                time.sleep(args.gap)
            temp = gpu_temperature()
            while temp is not None and temp > MAX_TEMP_C:
                print(f"GPU {temp} C > {MAX_TEMP_C} C: pausing 30 s")
                time.sleep(30)
                temp = gpu_temperature()
            row = ask(client, args.base, msg, cid)
            row["gpu_temp_c_before"] = temp
            cid = cid or row["conversation_id"]
            rows.append(row)
            print(f"{row['mode']:>12}  {row['seconds_to_answer']} s  tokens {row['input_tokens']}/{row['output_tokens']}"
                  f"  cites {row['citations']}  notices {row['notices']}  | {msg}")
        stored = client.get(f"{args.base}/conversations/{cid}").json()
    result = {"base": args.base, "conversation_id": cid, "gap_s": args.gap, "rows": rows,
              "stored": [{"role": m["role"], "content_head": m["content"][:120],
                          "mode": (m.get("meta") or {}).get("mode")} for m in stored.get("messages", [])],
              "tier": "MEASURED (client wall clock; laptop-a)"}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
