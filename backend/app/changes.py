"""What a session changed: files written, shell commands that may write, and external writes.

This reads tool calls, so it reports what the agent *asked* to do, not a diff of what is on disk.
Detection is heuristic and provider-neutral: tool names and shell text are matched against small
tables below. Unknown tools are simply not reported; nothing here ever blocks anything.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.models import Node, ToolCall, Turn

# Tools that write a file, by lower-cased name (Claude Code and common Copilot names).
FILE_WRITE_TOOLS = {
    "write", "edit", "multiedit", "notebookedit", "create", "create_file", "write_file",
    "edit_file", "str_replace", "str_replace_editor", "str_replace_based_edit_tool", "apply_patch",
    "replace_in_file", "insert",
}  # fmt: skip
PATH_KEYS = ("file_path", "path", "filePath", "file", "notebook_path", "filename", "file_name")

# Shell text that changes local files or state.
_SHELL_LOCAL = [
    ("file", re.compile(r"(?<![0-9&])>{1,2}\s*(?!/dev/null|&)[^\s&|;]+")),
    ("file", re.compile(r"\b(tee|touch|mkdir|mv|cp|rm|rmdir|ln|chmod|chown|truncate)\b")),
    ("file", re.compile(r"\bsed\s+(-[a-zA-Z]*i|--in-place)")),
    ("git", re.compile(r"\bgit\s+(add|commit|rm|mv|checkout|restore|reset|stash|apply|merge|rebase|cherry-pick|clean)\b")),
    ("packages", re.compile(r"\b(npm|pnpm|yarn|pip3?|brew|cargo|go)\s+(install|add|remove|uninstall|update|get)\b")),
]  # fmt: skip
# Shell text that writes to something outside this machine.
_SHELL_EXTERNAL = [
    ("git push", re.compile(r"\bgit\s+(?:\S+\s+)*push\b")),
    ("HTTP write", re.compile(r"\bcurl\b.*(-X\s*(POST|PUT|PATCH|DELETE)|--data|\s-d\s|--request\s+(POST|PUT|PATCH|DELETE))", re.I)),
    ("GitHub", re.compile(r"\bgh\s+(pr|issue|release|repo|workflow)\s+(create|merge|close|comment|edit|delete|review|run)\b")),
    ("cloud/cluster", re.compile(r"\b(kubectl\s+(apply|delete|create|patch|scale)|terraform\s+(apply|destroy)|aws\s+\S+\s+(put|create|delete|update)\S*|gcloud\s+\S+\s+(create|delete|update)\S*)\b")),
    ("publish", re.compile(r"\b(npm\s+publish|docker\s+push|twine\s+upload|cargo\s+publish)\b")),
]  # fmt: skip

# MCP tool names are split into words; the first word decides read versus write.
READ_VERBS = {
    "get", "search", "list", "read", "fetch", "find", "query", "describe", "lookup", "view", "show",
    "check", "count", "download", "browse", "resolve", "inspect", "retrieve",
}  # fmt: skip
WRITE_VERBS = {
    "create", "update", "edit", "delete", "remove", "add", "transition", "assign", "comment", "write",
    "post", "put", "send", "merge", "set", "move", "link", "upload", "close", "reopen", "publish",
    "approve", "reject", "submit", "push", "patch", "rename", "archive", "restore", "invite", "attach",
}  # fmt: skip
SUMMARY_KEYS = (
    "summary",
    "title",
    "name",
    "subject",
    "key",
    "issueKey",
    "issue_key",
    "id",
    "body",
    "comment",
    "text",
)


@dataclass(slots=True)
class FileChange:
    path: str
    action: str  # "created" or "modified"
    count: int = 1
    tools: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ShellWrite:
    command: str
    kind: str  # file / git / packages / the external kind
    external: bool = False


@dataclass(slots=True)
class ExternalCall:
    server: str
    tool: str
    summary: str
    has_result: bool


def _words(name: str) -> list[str]:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    return [w.lower() for w in re.split(r"[^A-Za-z0-9]+", spaced) if w]


def split_mcp_name(name: str) -> tuple[str, str] | None:
    """``mcp__server__tool`` -> ``(server, tool)``; anything else is not an MCP name."""
    if not name.startswith("mcp__"):
        return None
    server, sep, tool = name[len("mcp__") :].partition("__")
    return (server, tool) if sep and tool else None


def is_external_write(tool: str) -> bool:
    words = _words(tool)
    if not words:
        return False
    if words[0] in READ_VERBS:
        return False
    return any(w in WRITE_VERBS for w in words)


def _path_of(args: dict[str, Any]) -> str:
    return next((str(args[k]) for k in PATH_KEYS if isinstance(args.get(k), str) and args[k]), "")


def _summary_of(args: dict[str, Any]) -> str:
    for key in SUMMARY_KEYS:
        value = args.get(key)
        if isinstance(value, str | int) and str(value).strip():
            return f"{key}: {' '.join(str(value).split())[:120]}"
    return ""


def _all_calls(nodes: list[Node]):  # type: ignore[no-untyped-def]
    for node in nodes:
        for call in node.tool_calls:
            yield call
            yield from _all_calls(call.nested)


def _created(call: ToolCall) -> bool:
    result = (call.result or "").lower()
    if "created" in result or "new file" in result:
        return True
    return call.name.lower().startswith("create")  # a "create_file" tool, whatever it printed


def summarize_changes(turns: list[Turn]) -> dict[str, Any]:
    files: dict[str, FileChange] = {}
    shell: list[ShellWrite] = []
    external: list[ExternalCall] = []
    read_calls = 0
    for turn in turns:
        for call in _all_calls(turn.nodes):
            name = call.name
            if name.lower() in FILE_WRITE_TOOLS:
                path = _path_of(call.arguments)
                if path:
                    action = "created" if _created(call) else "modified"
                    entry = files.get(path)
                    if entry is None:
                        files[path] = FileChange(path, action, 1, [name])
                    else:
                        entry.count += 1
                        entry.action = (
                            "created" if "created" in (entry.action, action) else "modified"
                        )
                        if name not in entry.tools:
                            entry.tools.append(name)
                continue
            mcp = split_mcp_name(name)
            if mcp is not None:
                if is_external_write(mcp[1]):
                    external.append(
                        ExternalCall(
                            mcp[0], mcp[1], _summary_of(call.arguments), call.result is not None
                        )
                    )
                else:
                    read_calls += 1
                continue
            command = call.arguments.get("command")
            if name.lower() in ("bash", "shell", "powershell", "run_shell_command") and isinstance(
                command, str
            ):
                shell.extend(_classify_shell(command))
    return {
        "files": [vars_of(f) for f in sorted(files.values(), key=lambda f: f.path)],
        "shell_writes": [vars_of(s) for s in shell],
        "external": [vars_of(e) for e in external],
        "external_reads": read_calls,
    }


def vars_of(obj: Any) -> dict[str, Any]:
    return {name: getattr(obj, name) for name in obj.__slots__}


def _classify_shell(command: str) -> list[ShellWrite]:
    out = [
        ShellWrite(command.strip()[:400], kind, True)
        for kind, rx in _SHELL_EXTERNAL
        if rx.search(command)
    ]
    if out:
        return out[:1]  # one entry per command: the external kind is the one that matters
    for kind, rx in _SHELL_LOCAL:
        if rx.search(command):
            return [ShellWrite(command.strip()[:400], kind, False)]
    return []
