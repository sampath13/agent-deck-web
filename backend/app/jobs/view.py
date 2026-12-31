"""The read-time pipeline: cached raw items + config -> what the job results screen shows.

Because it runs on every read, editing a config (statuses, grouping, columns) takes effect
without refetching. Order (spec 6): derive fields -> classify into groups -> item URL ->
sub-grouping by parent -> sort.
"""

from __future__ import annotations

import re
import time
from typing import Any

from app.jobs.config import JobConfig
from app.jobs.text import render


def _derive(items: list[dict[str, Any]], rules: list[dict[str, Any]]) -> None:
    for rule in rules:
        rx = re.compile(rule["pattern"])
        for item in items:
            match = rx.search(str(item.get(rule["from"], "")))
            if match:
                item[rule["field"]] = match.group(1) if match.groups() else match.group(0)


def _lower(value: Any) -> str:
    return str(value).strip().lower()


def _classify(item: dict[str, Any], rules: list[dict[str, Any]], default: str) -> str:
    """First rule whose every non-``group`` field matches (case-insensitive list membership)."""
    for rule in rules:
        tests = {k: v for k, v in rule.items() if k != "group"}
        if tests and all(
            _lower(item.get(k, "")) in {_lower(x) for x in (v if isinstance(v, list) else [v])}
            for k, v in tests.items()
        ):
            return str(rule["group"])
    return default


def _resolve_parent(
    item: dict[str, Any], by_key: dict[str, dict[str, Any]], sub: dict[str, Any]
) -> str:
    """Parent id, climbing through parents-of-parents until the ``stop_type`` is reached."""
    id_f, type_f = sub["id_field"], sub.get("type_field", "")
    parent = item.get(id_f) or ""
    seen = {item.get("key")}
    while parent and parent not in seen and type_f and item.get(type_f) != sub.get("stop_type"):
        seen.add(parent)
        up = by_key.get(parent)
        if up is None or not up.get(id_f):
            break
        item, parent = up, up[id_f]
    return str(parent)


def _subgroups(items: list[dict[str, Any]], cfg: JobConfig, id_field: str) -> list[dict[str, Any]]:
    sub = cfg.raw.get("subgroup")
    if not sub:
        return []
    by_key = {str(i.get(id_field)): i for i in items if i.get(id_field) is not None}
    headers: dict[str, dict[str, Any]] = {}
    for item in items:
        pid = _resolve_parent(item, by_key, sub)
        item["subgroup"] = pid
        if pid:
            parent_row = by_key.get(pid, {})
            headers.setdefault(
                pid,
                {
                    "id": pid,
                    "title": item.get(sub.get("title_field", ""), "")
                    or parent_row.get("title", ""),
                    "latest": "",
                },
            )
        if pid:
            headers[pid]["latest"] = max(headers[pid]["latest"], str(item.get("updated", "")))
    self_type = sub.get("self_when_type")
    if self_type:  # parents listed as rows themselves
        for item in items:
            if item.get("type") == self_type:
                headers.setdefault(
                    str(item.get(id_field)),
                    {"id": str(item.get(id_field)), "title": item.get("title", ""), "latest": ""},
                )
                item["is_parent"] = True
    if sub.get("hide_self"):
        # An item that others name as their epic is a heading, even if its own type was not fetched.
        named = {
            str(i.get(sub["id_field"]))
            for i in items
            if i.get(sub.get("type_field", "")) == sub.get("stop_type") and i.get(sub["id_field"])
        }
        for item in items:
            if str(item.get(id_field)) in named:
                item["is_parent"] = True
    out = sorted(headers.values(), key=lambda h: h["latest"], reverse=True)
    if sub.get("drop_empty_self"):
        used = {i["subgroup"] for i in items if i.get("subgroup") and not i.get("is_parent")}
        out = [h for h in out if h["id"] in used]
    return out


def build_view(
    cfg: JobConfig, cached: dict[str, Any] | None, status: dict[str, Any]
) -> dict[str, Any]:
    raw = cfg.raw
    items = [dict(i) for i in (cached or {}).get("items", [])]
    _derive(items, raw.get("derive", []))
    groups = raw.get("groups", [])
    default_group = raw.get("default_group", groups[-1]["id"] if groups else "")
    for item in items:
        item["group"] = _classify(item, raw.get("rules", []), default_group)
    ui = raw.get("ui", {})
    for item in items:
        if ui.get("item_url"):
            item["url"] = render(ui["item_url"], {**cfg.vars, **item})
        elif not str(item.get("url", "")).lower().startswith("https://"):
            item.pop("url", None)  # fetched text becomes a link only if it is a web address
    subgroups = _subgroups(items, cfg, cfg.id_field)
    if raw.get("subgroup", {}).get("hide_self"):
        items = [i for i in items if not i.get("is_parent")]
    sort = raw.get("sort", {})
    if sort.get("field"):
        items.sort(
            key=lambda i: str(i.get(sort["field"], "")), reverse=bool(sort.get("descending"))
        )
    order = {g["id"]: n for n, g in enumerate(groups)}
    items.sort(key=lambda i: order.get(i["group"], len(order)))  # stable: keeps the sort above
    return {
        "name": cfg.name,
        "title": raw.get("title", cfg.name),
        "columns": raw.get("columns", []),
        "groups": groups,
        "ui": ui,
        "filters": raw.get("filters", []),
        "subgroup": raw.get("subgroup"),
        "subgroups": subgroups,
        "vars": cfg.vars,
        "refresh_minutes": cfg.refresh_minutes,
        "items": items,
        "fetched_at": (cached or {}).get("fetched_at"),
        "took_seconds": (cached or {}).get("took_seconds"),
        **status,
    }


def runner_status(
    running_since: float | None,
    error: str,
    next_auto: float | None,
    refused: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "running": running_since is not None,
        "running_for": round(time.time() - running_since, 1) if running_since else 0,
        "error": error,
        "next_auto_refresh": next_auto,
        "refused": refused or [],
    }
