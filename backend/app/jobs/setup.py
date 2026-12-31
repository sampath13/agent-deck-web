"""Build a ready-to-run "work items" job for a tracker MCP server (Atlassian first).

What a job fetches and how it is grouped is data (spec 0.4), so setup only writes a config and a
prompt file. The grouping is the spec's: In flight / Yet to work / Done, sub-grouped by epic. Rules
use the tracker's own status *categories* (To Do, In Progress, Done) because status names differ per
project and guessing them was wrong every time (spec section 10).

The job may only call read-only tools: the allow list is name patterns for reads, never ``*``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

from app.jobs.config import parse_config
from app.jobs.servers import PLACEHOLDER, SERVER_NAME_RE

JOB_NAME = "work-items"
# Tool-name patterns that only read. A write tool (create, update, comment...) never matches these.
READ_PATTERNS = ("get*", "search*", "fetch*", "lookup*", "list*")
_SITE_RE = re.compile(r"^[A-Za-z0-9.-]{3,100}$")
_MODEL_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,80}$")

DEFAULT_QUERIES = {
    "open": "assignee = currentUser() AND statusCategory != Done ORDER BY updated DESC",
    "recent": "assignee = currentUser() AND statusCategory = Done AND updated >= -14d ORDER BY updated DESC",
}

PROMPT = """You are a read-only data fetcher. Use ONLY the Atlassian (Jira) tools. Do not use any other tool and do not modify anything.
1. Find the Atlassian site{{site_hint}} (the accessible-resources tool gives its cloud id).
2. Run this JQL search: `{{query}}`. Request {{page_size}} results per call; follow the next-page token until none or {{max_pages}} calls. Request only the fields you need.
Sprint is usually a custom field (often customfield_10020): request it too.
3. Look up parent titles with ONE extra search for all distinct parent keys not yet known. Every item must be included.
4. Answer with ONLY a JSON array, no prose and no code fence, one object per item with exactly these keys: key, title, type (the issue type name, such as Epic or Story), status, status_category, priority, sprint (name of the active sprint, else the latest one, else ""), updated (ISO 8601 as returned), url (the site's web address from step 1 followed by /browse/ and the key), parent (parent key), parent_title, parent_type.
If there are no items, answer `[]`.
"""


class SetupError(ValueError):
    """A setup value that cannot be used, in words the person can act on."""


def validate(server: str, model: str, site: str) -> tuple[str, str, str]:
    server, model, site = server.strip(), model.strip(), site.strip().lower()
    site = re.sub(r"^https?://", "", site).rstrip("/")
    if not SERVER_NAME_RE.match(server):
        raise SetupError("Choose one of the detected MCP servers.")
    if model and not _MODEL_RE.match(model):
        raise SetupError("That model id has characters a model id cannot have.")
    if site and not _SITE_RE.match(site):
        raise SetupError("The site should look like yourcompany.atlassian.net.")
    return server, model, site


def build_job(
    provider: str,
    server: str,
    model: str,
    site: str,
    effort: str = "",
    *,
    pin: bool = True,
    tools: list[str] | None = None,
) -> tuple[dict[str, Any], str]:
    """Return ``(config, prompt text)``. The config is checked with the real parser before returning."""
    server, model, site = validate(server, model, site)
    config: dict[str, Any] = {
        "title": "My work items",
        "provider": provider,
        "model": model,
        "timeout_seconds": 600,
        "max_parallel": 2,
        "refresh_minutes": 30,
        "prompt_file": f"{JOB_NAME}.prompt.md",
        "vars": {"site_hint": f" for {site}" if site else "", "page_size": 50, "max_pages": 6},
        "shards": [{"query": DEFAULT_QUERIES["open"]}, {"query": DEFAULT_QUERIES["recent"]}],
        "allow": [f"mcp:{PLACEHOLDER}/{tool}" for tool in (tools or READ_PATTERNS)],
        "groups": [
            {"id": "inflight", "label": "In flight"},
            {"id": "todo", "label": "Yet to work"},
            {"id": "done", "label": "Done"},
        ],
        "rules": [
            {"group": "inflight", "status_category": ["In Progress"]},
            {"group": "todo", "status_category": ["To Do"]},
            {"group": "done", "status_category": ["Done"]},
        ],
        "default_group": "todo",
        "derive": [{"field": "project", "from": "key", "pattern": "^([A-Za-z0-9]+)-"}],
        "filters": [{"field": "project", "label": "Project"}],
        "sort": {"field": "updated", "descending": True},
        "subgroup": {
            "id_field": "parent", "title_field": "parent_title", "type_field": "parent_type",
            "stop_type": "Epic", "self_when_type": "Epic", "drop_empty_self": True, "hide_self": True,
            "label": "Epic", "none_label": "No epic",
        },
        "columns": [
            {"field": "key", "label": "Key", "link": True},
            {"field": "title", "label": "Title"},
            {"field": "status", "label": "Status"},
            {"field": "priority", "label": "Priority"},
            {"field": "sprint", "label": "Sprint", "empty": "—"},
            {"field": "updated", "label": "Updated", "kind": "datetime"},
        ],
        "ui": {
            "story_line": "- {{key}}: {{title}} [{{status}}] {{url}}",
            "message_template": "{{instruction}}\\n\\nItems:\\n{{stories}}",
        },
    }  # fmt: skip
    if pin:
        config["server"] = server
    if effort:
        config["reasoning_effort"] = effort
    if site:
        config["vars"]["site"] = site
        config["ui"]["item_url"] = f"https://{site}/browse/{{{{key}}}}"
    parse_config(JOB_NAME, config)  # a config the runner would reject is a bug here, not later
    return config, PROMPT


def write_config(path: Path, config: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)  # a reader never sees a half-written config


def backup_config(path: Path) -> None:
    shutil.copyfile(path, path.with_name(f"{path.name}.bak"))


def retire_job(config_dir: Path, name: str) -> None:
    """Take a job out of use but keep what the person may have edited, as ``*.bak`` (one deep).

    The prompt is copied, not moved: another job may point at the same file.
    """
    prompt = config_dir / f"{name}.prompt.md"
    if prompt.is_file():
        shutil.copyfile(prompt, prompt.with_name(f"{prompt.name}.bak"))
    config = config_dir / f"{name}.json"
    os.replace(config, config.with_name(f"{config.name}.bak"))
