from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from app.models import Thread
from app.providers.copilot.thread import parse_events
from app.threadutil import RESULT_CLIP
from tests.conftest import SAMPLE_EVENTS, ev, write_events


def _thread(tmp_path: Path, events: list[dict[str, Any]] | None = None) -> Thread:
    path = tmp_path / "events.jsonl"
    write_events(path, SAMPLE_EVENTS if events is None else events)
    return parse_events(path)


def test_turn_structure_and_dropped_empty_messages(tmp_path: Path) -> None:
    thread = _thread(tmp_path)
    assert len(thread.turns) == 1
    turn = thread.turns[0]
    assert turn.user == "list the demo files"
    # "Looking.", the opaque-reasoning node and "Done."; the empty message is dropped.
    assert [n.content for n in turn.nodes] == ["Looking.", "", "Done."]
    assert thread.source == "events"
    assert thread.models == ["demo-model", "demo-small"]  # subagent model counts too


def test_tool_call_purpose_summary_and_result(tmp_path: Path) -> None:
    shell, task = _thread(tmp_path).turns[0].nodes[0].tool_calls
    assert shell.purpose == "List the folder"
    assert shell.summary == "List files"
    assert shell.result == "a.txt\nb.txt"
    assert task.summary == "Run helper"  # falls back to toolTitle


def test_reasoning_text_and_hidden_marker(tmp_path: Path) -> None:
    nodes = _thread(tmp_path).turns[0].nodes
    assert nodes[0].reasoning == "I should list the folder."
    assert not nodes[0].reasoning_hidden
    assert nodes[1].reasoning_hidden and nodes[1].reasoning == ""


def test_reasoning_blocks_text(tmp_path: Path) -> None:
    events = [
        ev("user.message", {"content": "q"}),
        ev("assistant.message", {"reasoningBlocks": {"blocks": [{"thinking": "deep thought"}]}}),
    ]
    node = _thread(tmp_path, events).turns[0].nodes[0]
    assert node.reasoning == "deep thought" and not node.reasoning_hidden


def test_subagent_nested_under_launching_tool(tmp_path: Path) -> None:
    thread = _thread(tmp_path)
    task = thread.turns[0].nodes[0].tool_calls[1]
    assert [n.content for n in task.nested] == ["helper says hi"]
    assert len(thread.turns[0].nodes) == 3  # the subagent message is not at top level
    sub = thread.subagents[0]
    assert (sub.name, sub.total_tokens, sub.total_tool_calls, sub.duration_ms) == (
        "helper",
        7,
        1,
        50,
    )


def test_usage_totals_and_by_model(tmp_path: Path) -> None:
    usage = _thread(tmp_path).usage
    assert (usage.input_tokens, usage.output_tokens) == (10, 5)
    assert usage.cost_nano_aiu == 3_000_000_000
    assert usage.by_model["demo-model"]["cache_read_tokens"] == 2


def test_long_result_is_clipped(tmp_path: Path) -> None:
    big = "x" * (RESULT_CLIP + 50)
    events = [
        ev("user.message", {"content": "q"}),
        ev("assistant.message", {"toolRequests": [{"toolCallId": "t", "name": "shell"}]}),
        ev("tool.execution_complete", {"toolCallId": "t", "result": big}),
    ]
    call = _thread(tmp_path, events).turns[0].nodes[0].tool_calls[0]
    assert call.result is not None
    assert call.result.endswith("... [truncated 50 chars]")
    assert call.result_truncated == 50


def test_malformed_and_truncated_lines_are_skipped(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    good = json.dumps(ev("user.message", {"content": "ok"}))
    path.write_text(f'not json\n{good}\n[1,2]\n{{"type": "assistant.mess', encoding="utf-8")
    thread = parse_events(path)
    assert [t.user for t in thread.turns] == ["ok"]


def test_ten_megabyte_file_parses_quickly(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    line = json.dumps(ev("assistant.message", {"content": "y" * 900})) + "\n"
    with path.open("w", encoding="utf-8") as fh:
        fh.write(json.dumps(ev("user.message", {"content": "q"})) + "\n")
        for _ in range(11_500):
            fh.write(line)
    assert path.stat().st_size > 10 * 1024 * 1024
    start = time.perf_counter()
    thread = parse_events(path)
    assert time.perf_counter() - start < 3
    assert len(thread.turns[0].nodes) == 11_500


def test_outcome_and_reply_time(tmp_path: Path) -> None:
    events = [
        ev("user.message", {"content": "q"}),
        ev(
            "assistant.message",
            {
                "toolRequests": [
                    {"toolCallId": "ok", "name": "a"},
                    {"toolCallId": "bad", "name": "b"},
                    {"toolCallId": "wait", "name": "c"},
                ]
            },
        ),
        ev("tool.execution_complete", {"toolCallId": "ok", "result": "fine"}),
        ev("tool.execution_complete", {"toolCallId": "bad", "result": "nope", "success": False}),
    ]  # fmt: skip
    node = _thread(tmp_path, events).turns[0].nodes[0]
    assert node.timestamp == "2025-01-02T03:04:05Z"
    assert [c.success for c in node.tool_calls] == [True, False, None]
