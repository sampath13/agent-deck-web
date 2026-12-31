"""Thread-building helpers that are not specific to one provider."""

from __future__ import annotations

from typing import Any

from app.models import ToolCall, Usage

RESULT_CLIP = 20000
_PURPOSE_KEYS = ("description", "intent", "reason")


def purpose_from(args: dict[str, Any]) -> str:
    """The model's own explanation of a tool call, if the arguments carry one."""
    return next((str(args[k]) for k in _PURPOSE_KEYS if isinstance(args.get(k), str)), "")


def clip_result(call: ToolCall, text: str) -> None:
    """Store a tool result, cutting it at ``RESULT_CLIP`` characters with a visible marker."""
    if len(text) > RESULT_CLIP:
        cut = len(text) - RESULT_CLIP
        call.result = f"{text[:RESULT_CLIP]}... [truncated {cut} chars]"
        call.result_truncated = cut
    else:
        call.result = text


_USAGE_FIELDS = (
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "cost_nano_aiu",
)


def merge_usage(total: Usage, extra: Usage) -> None:
    """Add ``extra`` into ``total`` (overall and per model): a child's usage rolls up."""
    for name in _USAGE_FIELDS:
        setattr(total, name, getattr(total, name) + getattr(extra, name))
    for model, counts in extra.by_model.items():
        bucket = total.by_model.setdefault(model, {})
        for key, value in counts.items():
            bucket[key] = bucket.get(key, 0) + value
