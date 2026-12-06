"""
Scope-guard probe (application only, never used by Systems A-E): the top OKF seed score and top code score for
hand-written on-topic / off-topic questions, retrieval only (no model call). The app.chat scope thresholds in
configs/inference.yaml were chosen from the ON and OFF lists (2026-12-06; README in
docs/app_measurements/2026-12-06_offtopic_guard/). Run with the API stopped:
    .venv311\Scripts\python.exe -m scripts.app_scope_probe
"""
import time

from apps.api import net, services
from core.config import settings
from knowledge.okf.agent import search_hits

net.prefer_ipv4_localhost()  # as the API process does

ON = ["How does Flask dispatch a request to a view function?",
      "How does FastAPI validate request bodies with Pydantic models?",
      "Where does Requests configure the number of connection retries?",
      "How are pytest fixtures discovered from conftest.py files?",
      "How does EIH decide when to escalate retrieval after a failed quality check?"]
OFF = ["How to make gajar ka halwa?",
       "Who won the cricket world cup in 2011?",
       "What is the weather in Dehradun today?",
       "Write me a poem about the moon.",
       "What is the best way to lose weight quickly?"]
EXTRA = ["what if  i want to understand the whole sdlc process give me a pdf", "continue", "hi",
         "How does Sphinx build HTML from reStructuredText?", "What does Pylint check for unused imports?"]
ws = services.workspace(settings.okf.default_bundle); vec = services.vector_index()
services.code_evidence("warm", 1); search_hits(ws, vec, "warm", 3)
for tag, qs in (("ON", ON), ("OFF", OFF), ("EXTRA", EXTRA)):
    for q in qs:
        t = time.perf_counter(); code = services.code_evidence(q, 4); t1 = time.perf_counter()
        hits, mode = search_hits(ws, vec, q, 5); t2 = time.perf_counter()
        c = code[0] if code else {}
        print(f"{tag:5} code_top={c.get('score')} n={len(code)} okf_top={hits[0][1] if hits else None:.4f} "
              f"okf2={[round(s,3) for _,s in hits[:3]]} {mode} code_ms={(t1-t)*1000:.0f} okf_ms={(t2-t1)*1000:.0f} | {q[:50]} | {c.get('source_path')}")
