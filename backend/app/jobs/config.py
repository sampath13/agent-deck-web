"""Load and validate ``config/jobs/<job>.json``. Everything a job does is data here (spec 0.4):
what it fetches, how it is grouped, filtered and displayed. No integration logic in Python."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

JOB_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,60}$")


class JobConfigError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Pass:
    """One fetch pass: a prompt file plus optional shards (var overrides run as separate agents)."""

    prompt_file: str
    shards: list[dict[str, Any]] = field(default_factory=lambda: [{}])
    merge_on: str = ""  # enrich passes only


@dataclass(frozen=True, slots=True)
class JobConfig:
    name: str
    provider: str
    model: str
    effort: str
    timeout_seconds: int
    max_parallel: int
    refresh_minutes: int
    result_key: str
    id_field: str
    min_ratio: float  # refuse a refresh that returns far fewer items than the cached data
    vars: dict[str, Any]
    allow: list[str]
    base: Pass
    enrich: list[Pass]
    raw: dict[str, Any]  # the whole file: the view layer reads grouping/columns/filters from it


def _shards(value: Any) -> list[dict[str, Any]]:
    if not value:
        return [{}]
    if not isinstance(value, list) or not all(isinstance(s, dict) for s in value):
        raise JobConfigError("shards must be a list of objects")
    return value


def parse_config(name: str, raw: Any) -> JobConfig:
    if not JOB_NAME_RE.match(name):
        raise JobConfigError("invalid job name")
    if not isinstance(raw, dict):
        raise JobConfigError("job config must be an object")
    prompt_file = raw.get("prompt_file")
    if (
        not isinstance(prompt_file, str)
        or not prompt_file
        or "/" in prompt_file
        or "\\" in prompt_file
    ):
        raise JobConfigError("prompt_file must be a plain file name")
    allow = raw.get("allow", [])
    if not isinstance(allow, list) or not all(
        isinstance(a, str) and a.startswith("mcp:") for a in allow
    ):
        raise JobConfigError('allow entries must look like "mcp:<server>/<tool>"')
    enrich = []
    for item in raw.get("enrich", []):
        pf = item.get("prompt_file", "")
        if not pf or "/" in pf or "\\" in pf or not item.get("merge_on"):
            raise JobConfigError("enrich passes need a plain prompt_file and merge_on")
        enrich.append(Pass(pf, _shards(item.get("shards")), str(item["merge_on"])))
    return JobConfig(
        name=name,
        provider=str(raw.get("provider", "copilot")),
        model=str(raw.get("model", "")),
        effort=str(raw.get("reasoning_effort", "")),
        timeout_seconds=int(raw.get("timeout_seconds", 240)),
        max_parallel=max(1, int(raw.get("max_parallel", 4))),
        refresh_minutes=max(1, int(raw.get("refresh_minutes", 30))),
        result_key=str(raw.get("result_key", "items")),
        id_field=str(raw.get("id_field", "key")),
        min_ratio=float(raw.get("min_ratio", 0.5)),
        vars=dict(raw.get("vars", {})),
        allow=allow,
        base=Pass(prompt_file, _shards(raw.get("shards"))),
        enrich=enrich,
        raw=raw,
    )


def job_names(config_dir: Path) -> list[str]:
    """Job names with a config file. ``*.example.json`` files are documentation, not jobs."""
    try:
        files = sorted(config_dir.glob("*.json"))
    except OSError:
        return []
    return [f.stem for f in files if not f.stem.endswith(".example") and JOB_NAME_RE.match(f.stem)]


def load_config(config_dir: Path, name: str) -> JobConfig:
    if not JOB_NAME_RE.match(name):
        raise JobConfigError("invalid job name")
    try:
        raw = json.loads((config_dir / f"{name}.json").read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise KeyError(name) from exc
    except (OSError, ValueError) as exc:
        raise JobConfigError(f"cannot read job config: {type(exc).__name__}") from exc
    return parse_config(name, raw)
