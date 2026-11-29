"""
Staleness report for an OKF bundle (WORK_PLAN step 24a, C47).

A concept is listed when at least one of these holds:

* ``stale_after`` has passed (OKF §5.5, ``now >= stale_after``);
* a source it was written from changed after its ``generated.at`` (§5.1 ``sources``, §5.2):
  - a project file (``sources[].resource`` relative to the EIH checkout): its last git commit,
    or its modification time when it has uncommitted changes, is later than ``generated.at``;
  - a code module (``eih.repository`` / ``eih.commit`` / ``eih.path``, written by the producer):
    the local checkout of that repository is at another commit and the file differs;
  - another concept of the bundle (a ``/path.md`` resource, §5.1 lineage): its own
    ``generated.at`` is later;
* a local source file no longer exists.

Nothing here writes the bundle or calls a model. For a concept whose body is a copy of one project
file (``Project Document``), ``refresh_proposal`` files an ``update`` proposal with the file's
current text; a person approves or rejects it on the Review page like any other proposal.
Everything else needs a person (re-verify or edit) or a producer re-run, and the report says which.
"""

from __future__ import annotations

import subprocess
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from knowledge.okf.bundle import OKFBundle
from knowledge.okf.document import _parse_instant, is_stale

REFRESH_ACTOR = "eih_okf_refresh/0.1"  # deterministic, no LLM (OKF §7 `<producer>/<version>`)
PRODUCER_PREFIX = "eih_okf_producer/"


@dataclass
class StaleItem:
    concept_id: str
    title: str
    type: str
    generated_by: Optional[str]
    generated_at: Optional[str]
    stale_after: Optional[str]
    reasons: List[Dict[str, str]] = field(default_factory=list)
    action: str = "review"  # review | producer | refresh_proposal

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _git(cwd: Path, *args: str) -> Tuple[int, str]:
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    return r.returncode, r.stdout.strip()


def repo_checkouts(registry_path: Path, cache_dir: Path) -> Dict[str, Path]:
    """`owner/name` -> local checkout, for the registry's repositories that are cloned."""
    if not registry_path.exists():
        return {}
    reg = yaml.safe_load(registry_path.read_text(encoding="utf-8")) or {}
    out = {}
    for e in reg.get("repositories") or []:
        d = cache_dir / str(e.get("repo_id"))
        if (d / ".git").exists():
            out[f"{e.get('owner')}/{e.get('name')}"] = d
    return out


class _LocalFiles:
    """Last change time of project files, cached; paths outside the project are refused."""

    def __init__(self, project_root: Optional[Path]):
        self.root = project_root.resolve() if project_root else None
        self._cache: Dict[str, Tuple[Optional[datetime], bool]] = {}

    def resolve(self, resource: str) -> Optional[Path]:
        if not self.root or not resource or "://" in resource or resource.startswith(("/", "\\")):
            return None
        p = (self.root / resource).resolve()
        return p if self.root in p.parents else None

    def last_change(self, resource: str) -> Tuple[Optional[datetime], bool]:
        """(last change, exists) for a project-relative path."""
        if resource in self._cache:
            return self._cache[resource]
        p = self.resolve(resource)
        if p is None:
            return None, False
        if not p.exists():
            self._cache[resource] = (None, False)
            return None, False
        rel = p.relative_to(self.root).as_posix()
        when: Optional[datetime] = None
        code, out = _git(self.root, "log", "-1", "--format=%cI", "--", rel)
        if code == 0 and out:
            when = datetime.fromisoformat(out)
        code, dirty = _git(self.root, "status", "--porcelain", "--", rel)
        if code != 0 or dirty or when is None:  # uncommitted, untracked or not a git checkout
            mtime = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
            when = max(when, mtime) if when else mtime
        self._cache[resource] = (when, True)
        return when, True


class _Checkouts:
    """Which files changed between a pinned commit and a repository checkout's HEAD."""

    def __init__(self, repos: Dict[str, Path]):
        self.repos = repos
        self._head: Dict[str, Optional[str]] = {}
        self._changed: Dict[Tuple[str, str], Optional[set]] = {}

    def head(self, repo: str) -> Optional[str]:
        if repo not in self._head:
            d = self.repos.get(repo)
            code, out = _git(d, "rev-parse", "HEAD") if d else (1, "")
            self._head[repo] = out if code == 0 else None
        return self._head[repo]

    def changed(self, repo: str, commit: str) -> Optional[set]:
        """Paths that differ between `commit` and HEAD (None = cannot tell)."""
        key = (repo, commit)
        if key not in self._changed:
            head, d = self.head(repo), self.repos.get(repo)
            if not head or not d:
                self._changed[key] = None
            elif head == commit:
                self._changed[key] = set()
            else:
                code, out = _git(d, "diff", "--name-only", commit, head)
                self._changed[key] = set(out.splitlines()) if code == 0 else None
        return self._changed[key]


def stale_report(bundle: OKFBundle, project_root: Optional[Path] = None,
                 repos: Optional[Dict[str, Path]] = None, now: Optional[datetime] = None) -> List[StaleItem]:
    now = now or datetime.now(timezone.utc)
    files = _LocalFiles(project_root)
    checkouts = _Checkouts(repos or {})
    items: List[StaleItem] = []
    for cid in sorted(bundle.concepts):
        c = bundle.concepts[cid]
        fm = c.doc.frontmatter
        gen_at = _parse_instant(str(c.doc.generated_at)) if c.doc.generated_at else None
        reasons: List[Dict[str, str]] = []
        if is_stale(fm, now):
            reasons.append({"kind": "stale_after", "detail": f"stale since {fm.get('stale_after')} (§5.5)"})

        eih = fm.get("eih") if isinstance(fm.get("eih"), dict) else {}
        repo, commit, path = eih.get("repository"), eih.get("commit"), eih.get("path")
        if repo and commit and path:
            changed = checkouts.changed(str(repo), str(commit))
            if changed and str(path) in changed:
                reasons.append({"kind": "source_changed",
                                "detail": f"{repo}:{path} differs between {str(commit)[:12]} and the checkout "
                                          f"at {str(checkouts.head(str(repo)))[:12]}"})

        for src in fm.get("sources") or []:
            if not isinstance(src, dict):
                continue
            res = str(src.get("resource") or "")
            if res.startswith("/") and res.endswith(".md"):  # another concept (§5.1 lineage)
                other = bundle.get(res)
                o_at = _parse_instant(str(other.doc.generated_at)) if other and other.doc.generated_at else None
                if o_at and gen_at and o_at > gen_at:
                    reasons.append({"kind": "source_changed",
                                    "detail": f"source concept {other.id} was rewritten at {other.doc.generated_at}"})
                continue
            if files.resolve(res) is None:
                continue  # URL, scope descriptor or outside the project: not checkable here
            when, exists = files.last_change(res)
            if not exists:
                reasons.append({"kind": "source_missing", "detail": f"{res} no longer exists"})
            elif when and gen_at and when.replace(microsecond=0) > gen_at:  # generated.at has 1 s precision
                reasons.append({"kind": "source_changed",
                                "detail": f"{res} changed at {when.isoformat(timespec='seconds')}, after "
                                          f"generated.at {c.doc.generated_at}"})
        if not reasons:
            continue
        by = c.doc.generated_by
        source_reasons = [r for r in reasons if r["kind"] != "stale_after"]
        if source_reasons and (by or "").startswith(PRODUCER_PREFIX) and not fm.get("verified"):
            action = "producer"  # the producer rewrites its own unreviewed text on the next run
        elif source_reasons and _mirrored_file(c) is not None:
            action = "refresh_proposal"
        else:
            action = "review"
        items.append(StaleItem(cid, c.title, c.doc.type, by, c.doc.generated_at,
                               str(fm["stale_after"]) if fm.get("stale_after") is not None else None,
                               reasons, action))
    return items


def _mirrored_file(c) -> Optional[str]:
    """The project file a `Project Document` concept's body is a copy of (the producer's layout)."""
    srcs = [s for s in (c.doc.frontmatter.get("sources") or []) if isinstance(s, dict)]
    if c.doc.type != "Project Document" or len(srcs) != 1:
        return None
    res = str(srcs[0].get("resource") or "")
    return res if res and res == str(c.doc.frontmatter.get("resource") or "") else None


def refresh_proposal(workspace, concept_id: str, project_root: Path, item: Optional[StaleItem] = None,
                     requested_by: Optional[str] = None):
    """File an `update` proposal replacing a stale Project Document's body with its file's text.

    Proposal only (the bundle is not written); the actor is `eih_okf_refresh/0.1`, which uses no
    model. Refused for anything that is not a single-file Project Document.
    """
    from knowledge.okf.collaboration import CollaborationError

    c = workspace.bundle.get(concept_id)
    if c is None:
        raise CollaborationError(f"concept '{concept_id}' does not exist")
    res = _mirrored_file(c)
    path = _LocalFiles(project_root).resolve(res) if res else None
    if path is None or not path.exists():
        raise CollaborationError("only a Project Document copied from one project file can be refreshed "
                                 "automatically; edit it or re-verify it instead")
    text = path.read_text(encoding="utf-8")
    text = text if text.endswith("\n") else text + "\n"
    if text == c.doc.body:
        raise CollaborationError(f"'{concept_id}' already matches {res}")
    reasons = "; ".join(r["detail"] for r in (item.reasons if item else []))
    return workspace.propose(
        kind="update", concept_id=concept_id, frontmatter=dict(c.doc.frontmatter), body=text,
        rationale=f"Refresh from {res}: the source changed after the concept was written"
                  + (f" ({reasons})" if reasons else "") + ".",
        actor=REFRESH_ACTOR, base_hash=c.doc.content_hash(),
        evidence=[{"kind": "source_file", "resource": res}]
        + ([{"kind": "requested_by", "actor": requested_by}] if requested_by else []))
