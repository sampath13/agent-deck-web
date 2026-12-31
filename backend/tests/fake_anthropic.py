"""A tiny local stand-in for the Anthropic Messages API, used to drive the REAL ``claude`` binary
deterministically and offline.

The first model turn answers with one scripted ``tool_use``; once the tool result comes back it
answers with plain text. Every request body is recorded so a test can see what the CLI sent.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


def _sse(events: list[tuple[str, dict[str, Any]]]) -> bytes:
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events).encode()


def _message_events(
    blocks: list[dict[str, Any]], stop_reason: str
) -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = [
        (
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "id": "msg_fake",
                    "type": "message",
                    "role": "assistant",
                    "model": "claude-fake",
                    "content": [],
                    "stop_reason": None,
                    "usage": {"input_tokens": 1, "output_tokens": 1},
                },
            },
        )
    ]
    for i, block in enumerate(blocks):
        start = {**block, "input": {}} if block["type"] == "tool_use" else {**block, "text": ""}
        out.append(
            (
                "content_block_start",
                {"type": "content_block_start", "index": i, "content_block": start},
            )
        )
        if block["type"] == "tool_use":
            delta = {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
        else:
            delta = {"type": "text_delta", "text": block["text"]}
        out.append(
            ("content_block_delta", {"type": "content_block_delta", "index": i, "delta": delta})
        )
        out.append(("content_block_stop", {"type": "content_block_stop", "index": i}))
    out.append(
        (
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": stop_reason},
                "usage": {"output_tokens": 5},
            },
        )
    )
    out.append(("message_stop", {"type": "message_stop"}))
    return out


class FakeAnthropic:
    def __init__(
        self, tool_name: str, tool_input: dict[str, Any], *, fail_status: int | None = None
    ) -> None:
        self.tool_name = tool_name
        self.fail_status = fail_status  # answer every model call with this HTTP error
        self.tool_input = tool_input
        self.requests: list[dict[str, Any]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:  # silence
                pass

            def _reply(self, status: int, body: bytes, ctype: str = "application/json") -> None:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    body = json.loads(raw)
                except ValueError:
                    body = {}
                if not self.path.split("?")[0].endswith("/v1/messages"):
                    self._reply(200, b"{}")
                    return
                outer.requests.append(body)
                if outer.fail_status is not None:
                    error = {
                        "type": "error",
                        "error": {"type": "authentication_error", "message": "invalid x-api-key"},
                    }
                    self._reply(outer.fail_status, json.dumps(error).encode())
                    return
                has_result = "tool_result" in raw.decode("utf-8", "replace")
                if has_result:
                    blocks: list[dict[str, Any]] = [{"type": "text", "text": "All done."}]
                    stop = "end_turn"
                else:
                    blocks = [
                        {
                            "type": "tool_use",
                            "id": "toolu_fake1",
                            "name": outer.tool_name,
                            "input": outer.tool_input,
                        }
                    ]
                    stop = "tool_use"
                if body.get("stream"):
                    self._reply(200, _sse(_message_events(blocks, stop)), "text/event-stream")
                else:
                    msg: dict[str, Any] = {
                        "id": "msg_fake",
                        "type": "message",
                        "role": "assistant",
                        "model": "claude-fake",
                        "content": [{**b} for b in blocks],
                        "stop_reason": stop,
                        "usage": {"input_tokens": 1, "output_tokens": 1},
                    }
                    self._reply(200, json.dumps(msg).encode())

            def do_GET(self) -> None:  # noqa: N802
                self._reply(200, b"{}")

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> FakeAnthropic:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()
