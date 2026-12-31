"""Shared vocabulary for the per-message settings (model, effort, context size) in catalogs.

A catalog tells the UI two things per provider: which values each model offers (``efforts`` and
``tiers`` on the model dicts) and whether a setting can change on a session that is already
running (``Catalog.settings``). Keeping the shapes here stops the providers drifting apart.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def setting(changeable: bool, reason: str = "") -> dict[str, Any]:
    """One entry of ``Catalog.settings``. ``reason`` is shown to the person when not changeable."""
    return {"changeable": changeable, "reason": reason}


def tier_label(value: str) -> str:
    """Display name for a context-size value; "default" is the standard window."""
    return "Standard" if value == "default" else value.replace("_", " ").capitalize()


def tier_options(values: Iterable[str]) -> list[dict[str, str]]:
    """Context sizes as ``{"id", "name"}`` options, in the order given, without repeats."""
    return [{"id": v, "name": tier_label(v)} for v in dict.fromkeys(v for v in values if v)]
