"""Render a neutral ``Thread`` as Markdown for ``/export.md``."""

from __future__ import annotations

from app.models import Node, Thread, ToolCall


def _tool(call: ToolCall, out: list[str]) -> None:
    label = call.purpose or call.summary
    out.append(f"- tool `{call.name}`" + (f": {label}" if label else ""))
    for node in call.nested:
        _node(node, out, indent="  ")


def _node(node: Node, out: list[str], indent: str = "") -> None:
    if node.content.strip():
        out.append(f"{indent}{node.content.strip()}")
    for call in node.tool_calls:
        _tool(call, out)


def thread_to_markdown(title: str, thread: Thread) -> str:
    out = [f"# {title or 'Session'}", ""]
    for turn in thread.turns:
        out += ["## User", "", turn.user.strip(), ""]
        for node in turn.nodes:
            out += ["### Assistant", ""]
            _node(node, out)
            out.append("")
    return "\n".join(out).rstrip() + "\n"
