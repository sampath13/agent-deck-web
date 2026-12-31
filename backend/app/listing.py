"""Build the session list: filter, search, rank, page. Provider-neutral."""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from app.held_stub import HeldStub
from app.indexer import SearchIndex
from app.providers.base import SessionProvider

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_LIMIT = 500


class BadQuery(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ListParams:
    q: str = ""
    provider: str = ""
    repository: str = ""
    branch: str = ""
    date_from: str = ""
    date_to: str = ""
    limit: int = 50
    offset: int = 0


def is_job_session(cwd: str, jobs_dir: Path) -> bool:
    """True if ``cwd`` is inside the jobs folder. A path-prefix check, not SQL ``LIKE``, so ``_``
    or ``%`` in the install path cannot act as wildcards."""
    if not cwd:
        return False
    return Path(os.path.normpath(cwd)).is_relative_to(os.path.normpath(jobs_dir))


def list_sessions(
    index: SearchIndex,
    providers: dict[str, SessionProvider],
    pinned: set[str],
    jobs_dir: Path,
    params: ListParams,
    modes: dict[tuple[str, str], str] | None = None,
    stubs: Sequence[HeldStub] | None = None,
) -> dict[str, Any]:
    for value in (params.date_from, params.date_to):
        if value and not _DATE_RE.match(value):
            raise BadQuery("dates must be YYYY-MM-DD")
    limit = max(1, min(params.limit, MAX_LIMIT))
    offset = max(0, params.offset)

    indexed = index.sessions()
    known = {(r["provider"], r["id"]) for r in indexed}
    # Held sessions the provider has not written yet (no message sent): list them so they are
    # reachable, and so the list answers "did my +New work?".
    fresh = {(s.provider, s.id): s for s in stubs or [] if (s.provider, s.id) not in known}
    rows = [
        r
        for r in [*indexed, *(s.meta() for s in fresh.values())]
        if r["provider"] in providers
        and not is_job_session(r["cwd"] or "", jobs_dir)
        and (not params.provider or r["provider"] == params.provider)
        and (not params.repository or r["repository"] == params.repository)
        and (not params.branch or r["branch"] == params.branch)
        and (not params.date_from or (r["updated_at"] or "")[:10] >= params.date_from)
        and (not params.date_to or (r["updated_at"] or "")[:10] <= params.date_to)
    ]
    by_key = {(r["provider"], r["id"]): r for r in rows}

    snippets: dict[tuple[str, str], str] = {}
    if params.q.strip():
        ordered = []  # keep the full-text relevance order
        for provider, sid, snip in index.search(params.q):
            if (provider, sid) in by_key:
                snippets[(provider, sid)] = snip
                ordered.append(by_key[(provider, sid)])
        rows = ordered
    items = []
    for r in rows:
        status = providers[r["provider"]].status(r["id"])
        stub = fresh.get((r["provider"], r["id"]))
        if stub is not None:  # held by this app, so live from the moment it exists
            status = replace(status, live=True, working=stub.working, owner="web")
        items.append(
            {
                **{k: r[k] for k in ("provider", "id", "cwd", "repository", "branch")},
                "title": r["title"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
                "live": status.live,
                "working": status.working,
                "owner": status.owner,
                "holder": status.holder,
                "perm_mode": (modes or {}).get((r["provider"], r["id"]), ""),
                "pinned": f"{r['provider']}:{r['id']}" in pinned,
                "snippet": snippets.get((r["provider"], r["id"]), ""),
                "state": stub.state if stub else "",  # starting | ready | failed, stubs only
            }
        )
    if not params.q.strip():
        # working=2, live=1, pinned adds 10; then newest first. Two stable sorts: last key first.
        items.sort(key=lambda i: i["updated_at"] or "", reverse=True)
        items.sort(
            key=lambda i: (
                (2 if i["working"] else 1 if i["live"] else 0) + (10 if i["pinned"] else 0)
            ),
            reverse=True,
        )
    return {"total": len(items), "items": items[offset : offset + limit]}


def filter_values(
    index: SearchIndex, providers: dict[str, SessionProvider], jobs_dir: Path
) -> dict[str, list[str]]:
    rows = [
        r
        for r in index.sessions()
        if r["provider"] in providers and not is_job_session(r["cwd"] or "", jobs_dir)
    ]
    return {
        "repos": sorted({r["repository"] for r in rows if r["repository"]}),
        "branches": sorted({r["branch"] for r in rows if r["branch"]}),
    }
