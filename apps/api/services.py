"""
Shared, lazily-created services for the application routers (OKF workspaces, sync,
conversations, LLM, code retrieval).

Required services fail loudly: if Qdrant, Neo4j or Ollama is down the caller gets a 503
with the reason, never a silent in-memory stand-in or an invented answer. Tests replace
the module-level singletons directly.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from fastapi import HTTPException, status

from core.config import PROJECT_ROOT, settings
from core.logging import get_logger
from knowledge.okf.bundle import OKFBundle
from knowledge.okf.collaboration import KnowledgeWorkspace

logger = get_logger(__name__)

_lock = threading.RLock()
_workspaces: Dict[str, KnowledgeWorkspace] = {}
_vector_index = None
_graph_projection = None
_conversations = None
_llm = None
_code_retriever = None


def unavailable(what: str, exc: Exception | str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"{what} unavailable: {exc}")


def bundle_names() -> List[str]:
    root = Path(settings.okf.root)
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))


def vector_index():
    global _vector_index
    with _lock:
        if _vector_index is None:
            from knowledge.okf.sync import OKFVectorIndex
            _vector_index = OKFVectorIndex()
        return _vector_index


def graph_projection():
    global _graph_projection
    with _lock:
        if _graph_projection is None:
            from knowledge.graph.neo4j import Neo4jGraphStore
            from knowledge.okf.sync import OKFGraphProjection
            store = Neo4jGraphStore()
            if not store.is_available():
                raise unavailable("Neo4j", "not reachable")
            _graph_projection = OKFGraphProjection(store)
        return _graph_projection


def _sync_listener(bundle: OKFBundle) -> Callable[[str, List[str]], None]:
    def sync(name: str, concept_ids: List[str]) -> None:
        errors = []
        try:
            vector_index().sync_concepts(bundle, name, concept_ids)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"qdrant: {exc}")
        try:
            graph_projection().sync_concepts(bundle, name, concept_ids)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"neo4j: {getattr(exc, 'detail', exc)}")
        if errors:
            raise RuntimeError("; ".join(errors))  # recorded by the workspace audit + returned to the caller
    return sync


def workspace(name: str) -> KnowledgeWorkspace:
    with _lock:
        if name not in _workspaces:
            root = Path(settings.okf.root) / name
            if not root.is_dir() or name.startswith("."):
                raise HTTPException(status_code=404, detail=f"bundle '{name}' not found")
            ws = KnowledgeWorkspace(OKFBundle(root), settings.okf.state_dir, name=name)
            ws.on_change(_sync_listener(ws.bundle))
            _workspaces[name] = ws
        return _workspaces[name]


def forget_workspace(name: str) -> None:
    with _lock:
        _workspaces.pop(name, None)


def conversations():
    global _conversations
    with _lock:
        if _conversations is None:
            from apps.api.storage import ConversationStore
            _conversations = ConversationStore(Path(settings.okf.state_dir) / "app.sqlite3")
        return _conversations


def llm():
    """The configured real provider (Ollama, configs/inference.yaml). No mock fallback.

    This instance serves only the chat application. `app.chat.keep_alive` (when set) applies to it
    alone; the research systems build their own providers with the top-level keep_alive."""
    global _llm
    with _lock:
        if _llm is None:
            from core.inference import app_config
            from generation.providers.factory import build_provider
            _llm = build_provider()
            keep_alive = app_config()["chat"].get("keep_alive")
            if keep_alive and hasattr(_llm, "keep_alive"):
                _llm.keep_alive = str(keep_alive)
        return _llm


def chat_model_id() -> str:
    """The app's chat (answer) model: app.chat.chat_model, else the default model."""
    from core.inference import app_config
    return app_config()["chat"].get("chat_model") or settings.model.default_model_id


def warm_chat_model() -> Dict[str, Any]:
    """Load the app chat model into Ollama with the app keep_alive and the same call options the chat
    uses (num_ctx / num_gpu differ = Ollama would reload). Recorded in warm_state["chat_model"]."""
    import time as _t
    model = chat_model_id()
    info: Dict[str, Any] = {"model_id": model, "state": "running"}
    warm_state["chat_model"] = info
    t0 = _t.perf_counter()
    try:
        provider = llm()
        if not provider.is_available():
            raise RuntimeError("Ollama not reachable")
        options = {"num_ctx": provider.num_ctx, **provider.model_options.get(model, {})}
        res = provider.load(model, options)
        info.update(state="done", keep_alive=provider.keep_alive, wall_ms=res.get("wall_ms"),
                    ollama_load_ms=res.get("ollama_load_ms"), residency=res.get("residency"))
    except Exception as exc:  # noqa: BLE001 - the chat still works, it just starts cold
        info.update(state="failed", error=str(exc)[:200])
        logger.warning(f"chat model warm-up failed: {exc}")
    info["seconds"] = round(_t.perf_counter() - t0, 1)
    return info


warm_state: Dict[str, Any] = {"state": "not_started"}


def warm_up() -> None:
    """Load the embedder, the hybrid (BM25) index and the OKF index once, untimed."""
    import time as _t
    t0 = _t.perf_counter()
    warm_state.update(state="running")
    from core.inference import app_config
    if app_config()["chat"].get("warm_model_on_start"):
        warm_chat_model()  # first: the model load is the slow part of a cold first answer
    try:
        code_evidence("How is the application configured?", 1)
        try:
            vector_index().search("configuration", bundle=settings.okf.default_bundle, limit=1)
        except Exception as exc:  # noqa: BLE001 - OKF index may be absent; code path still warm
            logger.warning(f"OKF warm-up skipped: {exc}")
        warm_state.update(state="done", seconds=round(_t.perf_counter() - t0, 1))
    except Exception as exc:  # noqa: BLE001
        warm_state.update(state="failed", error=str(exc)[:200])
        logger.warning(f"warm-up failed: {exc}")


_code_reader = None


def _qdrant_reader():
    """A Qdrant client for reading single code chunks (tests replace this with an in-memory store)."""
    global _code_reader
    with _lock:
        if _code_reader is None:
            from knowledge.vector.qdrant import QdrantVectorStore
            _code_reader = QdrantVectorStore()
        return _code_reader


def code_chunk(chunk_id: str) -> Optional[Dict[str, Any]]:
    """One code/doc chunk of the research corpus by its chunk_id: a READ-ONLY point lookup in the
    configured collection (settings.vector_store.collection_name). Nothing is written. None = not found."""
    from knowledge.vector.qdrant import _uuid_from_string
    store = _qdrant_reader()
    client = store._ensure_connected()
    points = client.retrieve(settings.vector_store.collection_name, ids=[_uuid_from_string(chunk_id)],
                             with_payload=True, with_vectors=False)
    if not points:
        return None
    p = points[0].payload or {}
    md = p.get("metadata") or {}
    return {"chunk_id": p.get("chunk_id", chunk_id), "repository": p.get("repository"),
            "source_path": md.get("source_path") or md.get("file_path"),
            "start_line": p.get("start_line", md.get("start_line")), "end_line": p.get("end_line", md.get("end_line")),
            "extension": md.get("extension"), "commit_sha": md.get("commit_sha"), "content": p.get("content", "")}


def code_evidence(question: str, k: int) -> List[Dict[str, Any]]:
    """Code/doc chunks from the research corpus with System B's fixed hybrid strategy
    (configs/retrieval.yaml 'hybrid'), read-only. The research systems are not changed."""
    global _code_retriever
    with _lock:
        if _code_retriever is None:
            from retrieval.hybrid import HybridRetriever
            from retrieval.router import RetrievalRouter
            strategy = RetrievalRouter.from_yaml(str(PROJECT_ROOT / "configs" / "retrieval.yaml")).list_strategies()["hybrid"]
            _code_retriever = (HybridRetriever(), strategy)
    retriever, strategy = _code_retriever
    strategy = strategy.model_copy(update={"top_k": max(k, 1), "max_context_chunks": max(k, 1)})
    result = retriever.retrieve(question, strategy, task_id="app-chat")
    out = []
    for ch in result.chunks[:k]:
        md = ch.metadata or {}
        out.append({"chunk_id": ch.chunk_id, "repository": ch.repository, "source_path": ch.source_path or md.get("file_path"),
                    "start_line": md.get("start_line"), "end_line": md.get("end_line"), "score": round(ch.score, 4),
                    "content": ch.content})
    return out


# --------------------------------------------------------------------------- Project mode
# Application only (project_mode/): the copilot for the user's own project. Its own registry,
# indexes and Qdrant collections (eih_project_<id>); never the research collection.
_project_manager = None


def project_manager():
    global _project_manager
    with _lock:
        if _project_manager is None:
            from project_mode.manager import ProjectManager
            _project_manager = ProjectManager()
        return _project_manager


def resume_projects() -> None:
    """At API start: catch up on files changed while EIH was closed, then watch them (only if any projects exist)."""
    try:
        from project_mode.config import data_dir
        if (data_dir() / "registry.sqlite3").exists():
            project_manager().resume()
    except Exception as exc:  # noqa: BLE001 - Project mode problems never stop the API
        logger.warning(f"Project mode resume failed: {exc}")


def close_projects() -> None:
    global _project_manager
    with _lock:
        if _project_manager is not None:
            _project_manager.close()
            _project_manager = None
