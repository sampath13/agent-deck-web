"""Agents, prompts and models for the pickers (spec 4.6), read from the Copilot folders."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.catalog_settings import setting, tier_options
from app.frontmatter import clean, collect, skill_entry
from app.models import Catalog

BUILTIN_AGENTS = [
    "explore",
    "task",
    "general-purpose",
    "code-review",
    "research",
    "configure-copilot",
]
_BUILTINS = {
    n: {"name": n, "description": "", "model": "", "source": "built-in"} for n in BUILTIN_AGENTS
}


def _agent(path: Path, meta: dict[str, Any], body: str, source: str) -> tuple[str, dict[str, Any]]:
    name = clean(meta.get("name")) or path.name.removesuffix(".agent.md").removesuffix(".md")
    entry = {
        "name": name,
        "description": clean(meta.get("description")),
        "model": clean(meta.get("model")),
        "source": source,
    }
    return name, entry


def _prompt(path: Path, meta: dict[str, Any], body: str, source: str) -> tuple[str, dict[str, Any]]:
    name = path.name.removesuffix(".prompt.md")
    entry = {
        "name": name,
        "description": clean(meta.get("description")),
        "agent": clean(meta.get("agent") or meta.get("mode")),  # older files used "mode"
        "model": clean(meta.get("model")),
        "body": body.strip(),
        "source": source,
    }
    return name, entry


# ``Session.switch_model`` takes all three, so each can change on a running session. A model that
# does not list efforts or context sizes simply has none to offer (the UI says so).
SETTINGS: dict[str, dict[str, Any]] = {key: setting(True) for key in ("model", "effort", "tier")}


def _first_present(model: dict[str, Any], *keys: str) -> list[str]:
    """The first of ``keys`` the SDK model dict carries (it uses camelCase; tests may not)."""
    for key in keys:
        value = model.get(key)
        if isinstance(value, list):
            return [str(v) for v in value]
    return []


def normalize_model(model: dict[str, Any]) -> dict[str, Any]:
    """Add the neutral ``efforts`` and ``tiers`` lists the UI reads, keeping every other key."""
    efforts = _first_present(
        model, "efforts", "supportedReasoningEfforts", "supported_reasoning_efforts"
    )
    tiers = _first_present(model, "supportedContextTiers", "supported_context_tiers")
    return {**model, "efforts": efforts, "tiers": model.get("tiers") or tier_options(tiers)}


def read_catalog(home: Path, cwd: str, models: list[dict[str, Any]]) -> Catalog:
    project = Path(cwd) if cwd and Path(cwd).is_dir() else None
    agent_dirs = [(home / "agents", "user")]
    prompt_dirs = [(home / "prompts", "user")]
    skill_dirs = [(home / "skills", "user")]
    if project is not None:
        agent_dirs.append((project / ".github" / "agents", "project"))
        prompt_dirs.append((project / ".github" / "prompts", "project"))
        skill_dirs.append((project / ".github" / "skills", "project"))
    return Catalog(
        models=[normalize_model(m) for m in models],
        agents=collect(agent_dirs, "*.md", _agent, _BUILTINS),
        prompts=collect(prompt_dirs, "*.prompt.md", _prompt),
        skills=collect(skill_dirs, "*/SKILL.md", skill_entry),
        settings=SETTINGS,
    )
