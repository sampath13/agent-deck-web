"""Turn an exception into one short, safe sentence for the person looking at the UI.

Why: the UI used to receive only the exception class name ("ProcessError"), which says nothing a
person can act on. The SDKs already put the useful part (exit code, the CLI's own error output,
the missing path) in the exception message, so we pass that on, with secrets removed and a
length cap so a noisy stderr dump cannot flood the page or the event stream.
"""

from __future__ import annotations

import re

MAX_LEN = 600

# Credentials that can show up in a CLI's error output. Redacted before anything leaves the server.
_SECRETS = (
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"),  # API keys
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-~+/=]{8,}"),  # Authorization headers
    re.compile(r"\b(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{12,}"),  # GitHub tokens
    re.compile(r"(?i)\b([A-Z0-9_]*(?:API_?KEY|TOKEN|SECRET|PASSWORD)[A-Z0-9_]*)\s*[=:]\s*\S+"),
)


def redact(text: str) -> str:
    for pattern in _SECRETS:
        if pattern.groups:  # keep the variable name, drop its value
            text = pattern.sub(lambda m: f"{m.group(1)}=[hidden]", text)
        else:
            text = pattern.sub("[hidden]", text)
    return text


def shorten(text: str, limit: int = MAX_LEN) -> str:
    text = " ".join(text.split())  # one line: stderr dumps are multi-line
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def describe_failure(exc: BaseException) -> str:
    """``CLINotFoundError: Claude Code not found at: /x`` rather than ``CLINotFoundError``."""
    name = type(exc).__name__
    message = str(exc).strip()
    text = f"{name}: {message}" if message and name not in message else message or name
    return shorten(redact(text))
