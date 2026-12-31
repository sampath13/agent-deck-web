"""Read the ``---`` YAML block at the top of agent, prompt and skill markdown files."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

MAX_BYTES = 256 * 1024


def read_markdown(path: Path) -> tuple[dict[str, Any], str]:
    """Return ``(frontmatter, body)``. Unreadable or malformed files give ``({}, "")``."""
    try:
        if path.stat().st_size > MAX_BYTES:
            return {}, ""
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}, ""
    if not text.startswith("---"):
        return {}, text
    parts = text.split("\n---", 1)
    if len(parts) < 2:
        return {}, text
    try:
        meta = yaml.safe_load(parts[0][3:])
    except yaml.YAMLError:
        return {}, parts[1]
    body = parts[1].split("\n", 1)[1] if "\n" in parts[1] else ""
    return (meta if isinstance(meta, dict) else {}), body


def files(folder: Path, pattern: str) -> list[Path]:
    try:
        return sorted(p for p in folder.glob(pattern) if p.is_file())
    except OSError:
        return []


def clean(value: Any) -> str:
    return " ".join(str(value).split()) if value is not None else ""


def collect(
    folders: list[tuple[Path, str]],
    pattern: str,
    build: Callable[[Path, dict[str, Any], str, str], tuple[str, dict[str, Any]]],
    initial: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Read every file matching ``pattern`` in each ``(folder, source)``; later folders override
    earlier ones by name (project beats user). ``build(path, meta, body, source)`` returns
    ``(name, entry)``. Shared by every provider's catalog (DRY)."""
    found: dict[str, dict[str, Any]] = dict(initial or {})
    for folder, source in folders:
        for path in files(folder, pattern):
            meta, body = read_markdown(path)
            name, entry = build(path, meta, body, source)
            found[name] = entry
    return list(found.values())


def skill_entry(
    path: Path, meta: dict[str, Any], body: str, source: str
) -> tuple[str, dict[str, Any]]:
    """A ``<name>/SKILL.md`` file as a picker entry (shared by every provider's catalog)."""
    name = clean(meta.get("name")) or path.parent.name
    entry = {
        "name": name,
        "command": f"/{name}",
        "description": clean(meta.get("description")),
        "invocable": True,
        "source": source,
    }
    return name, entry
