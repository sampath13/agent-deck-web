"""Agents, commands (prompts) and skills for the pickers, read from the Claude folders."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.catalog_settings import setting
from app.frontmatter import clean, collect, skill_entry
from app.models import Catalog

# Aliases the Claude Code CLI accepts. ``efforts`` are what a NEW session can start with; a running
# session cannot change them (see SETTINGS). No model lists ``tiers``: see the context-size reason.
MODELS: list[dict[str, Any]] = [
    {
        "id": alias,
        "name": alias.capitalize(),
        "efforts": ["low", "medium", "high", "xhigh", "max"],
        "tiers": [],
    }
    for alias in ("opus", "sonnet", "haiku")
]

# Checked against the installed claude-agent-sdk: ``ClaudeSDKClient`` has ``set_model`` but nothing
# to change effort or thinking (``ClaudeAgentOptions.effort``/``.thinking`` are read at start), and
# the only context-size switch is the ``betas=["context-1m-2025-08-07"]`` start option, which the
# SDK documents for Sonnet 4/4.5 only. Spec 2A.3 agrees: effort is set at start only.
EFFORT_FIXED_REASON = (
    "Claude Code fixes the thinking level when a session starts and the SDK cannot change it "
    "afterwards. Choose it when you start a new session."
)
TIER_FIXED_REASON = (
    "Claude Code fixes the context size when a session starts (the 1M window is a start-up beta "
    "for some Sonnet models only), so it cannot change on a running session."
)
SETTINGS: dict[str, dict[str, Any]] = {
    "model": setting(True),
    "effort": setting(False, EFFORT_FIXED_REASON),
    "tier": setting(False, TIER_FIXED_REASON),
}


def _agent(path: Path, meta: dict[str, Any], body: str, source: str) -> tuple[str, dict[str, Any]]:
    name = clean(meta.get("name")) or path.stem
    return name, {
        "name": name,
        "description": clean(meta.get("description")),
        "model": clean(meta.get("model")),
        "source": source,
    }


def _command(
    path: Path, meta: dict[str, Any], body: str, source: str
) -> tuple[str, dict[str, Any]]:
    entry = {
        "name": path.stem,
        "description": clean(meta.get("description")),
        "agent": "",
        "model": clean(meta.get("model")),
        "body": body.strip(),
        "source": source,
    }
    return path.stem, entry


def read_catalog(home: Path, cwd: str) -> Catalog:
    project = Path(cwd) / ".claude" if cwd and Path(cwd).is_dir() else None
    folders = [(home, "user")] + ([(project, "project")] if project is not None else [])
    return Catalog(
        models=MODELS,
        agents=collect([(f / "agents", s) for f, s in folders], "*.md", _agent),
        prompts=collect([(f / "commands", s) for f, s in folders], "*.md", _command),
        skills=collect([(f / "skills", s) for f, s in folders], "*/SKILL.md", skill_entry),
        settings=SETTINGS,
    )
