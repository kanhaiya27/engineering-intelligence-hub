"""
Project mode API (application only, never used by Systems A-E).

  POST   /projects                 open a project folder (registers it and starts indexing)
  GET    /projects                 list opened projects
  GET    /projects/{id}            status, counts and indexing progress
  DELETE /projects/{id}            forget a project: drops only its eih_project_<id> collection and index
  GET    /projects/{id}/map        module map (modules, files, symbols, import edges)
  POST   /projects/{id}/reindex    re-index (incremental; {"full": true} rebuilds)
  GET    /projects/{id}/symbols/{name}   where a function/class is defined, called, used and imported

The user's project folder is only read here.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, Field

from apps.api import services
from project_mode.manager import ProjectError

router = APIRouter(prefix="/projects", tags=["Project mode"])


class OpenProjectRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=1000, description="Absolute path of the project folder")
    name: Optional[str] = Field(None, max_length=120)
    index: bool = True


class ReindexRequest(BaseModel):
    full: bool = False


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ProjectError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@router.post("", status_code=status.HTTP_201_CREATED)
def open_project(req: OpenProjectRequest, response: Response) -> Dict[str, Any]:
    mgr = services.project_manager()
    before = {p["id"] for p in mgr.registry.list()}
    rec = _call(mgr.open, req.path, req.name, req.index)
    if rec["id"] in before:
        response.status_code = status.HTTP_200_OK  # the same folder is the same project
    return rec


@router.get("")
def list_projects() -> List[Dict[str, Any]]:
    return services.project_manager().list()


@router.get("/{pid}")
def get_project(pid: str) -> Dict[str, Any]:
    return _call(services.project_manager().get, pid)


@router.delete("/{pid}")
def delete_project(pid: str) -> Dict[str, Any]:
    return _call(services.project_manager().delete, pid)


@router.get("/{pid}/map")
def project_map(pid: str) -> Dict[str, Any]:
    return _call(services.project_manager().module_map, pid)


@router.post("/{pid}/reindex", status_code=status.HTTP_202_ACCEPTED)
def reindex(pid: str, req: Optional[ReindexRequest] = None) -> Dict[str, Any]:
    mgr = services.project_manager()
    started = _call(mgr.reindex, pid, bool(req and req.full))
    if not started:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="this project is already being indexed")
    return mgr.get(pid)


@router.get("/{pid}/symbols/{name}")
def symbol(pid: str, name: str) -> Dict[str, Any]:
    return _call(services.project_manager().symbol, pid, name)
