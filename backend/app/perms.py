"""The "still ask me" list: one policy both providers use (spec 2A.5, 4.5).

``decide(kind, argument)`` answers ``"ask"`` (a human must see a card, whatever mode is on) or
``"auto"`` (the session's mode decides). Rules live in ``backend/ask-rules.json``:
``[{"kind": "shell" | "write", "argument": "..."}]``.
"""

from __future__ import annotations

import fnmatch
import json
import logging
import os
import re
import shlex
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

log = logging.getLogger(__name__)

DEFAULT_RULES: list[dict[str, str]] = [
    {"kind": "shell", "argument": "git push"},
    {"kind": "shell", "argument": "git reset --hard"},
    {"kind": "write", "argument": ".env"},
    {"kind": "write", "argument": ".env.*"},
    {"kind": "write", "argument": "appsettings.Production.json"},
]


@dataclass(frozen=True, slots=True)
class AskRule:
    kind: Literal["shell", "write"]
    argument: str


def _shell_regex(argument: str) -> re.Pattern[str]:
    """``git push`` also matches ``git -C x push``: words in order, anything between them, and
    each word must stand alone (``git pushes`` does not match)."""
    words = [rf"(?<![\w-]){re.escape(w)}(?![\w-])" for w in argument.split()]
    return re.compile(r"(?:\s+\S+)*?\s+".join(words), re.IGNORECASE)


def _tokens(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()  # unbalanced quotes: still look at the pieces


class AskPolicy:
    def __init__(self, rules: list[AskRule]) -> None:
        self.rules = rules
        self._shell = [
            _shell_regex(r.argument) for r in rules if r.kind == "shell" and r.argument.split()
        ]
        self._write = [r.argument.lower() for r in rules if r.kind == "write"]

    def _write_match(self, name: str) -> bool:
        base = os.path.basename(name.strip("\"'")).lower()
        return bool(base) and any(fnmatch.fnmatchcase(base, pat) for pat in self._write)

    def decide(self, kind: str, argument: str) -> Literal["auto", "ask"]:
        if kind == "shell":
            if any(rx.search(argument) for rx in self._shell):
                return "ask"
            # A shell command that touches a protected file also asks (deliberate, spec 4.5).
            return "ask" if any(self._write_match(t) for t in _tokens(argument)) else "auto"
        if kind == "write":
            return "ask" if self._write_match(argument) else "auto"
        return "auto"

    def describe(self) -> list[str]:
        return [f"{r.kind}({r.argument})" for r in self.rules]

    @classmethod
    def defaults(cls) -> AskPolicy:
        return cls([AskRule(**r) for r in DEFAULT_RULES])  # type: ignore[arg-type]

    @classmethod
    def load(cls, path: Path) -> AskPolicy:
        """Load ``ask-rules.json``, creating it from the defaults (or migrating the legacy
        ``deny-rules.json``) on first use. A file that cannot be read or understood falls back
        to the defaults and is left untouched: a broken list must never mean fewer cards."""
        legacy = path.with_name("deny-rules.json")
        if not path.exists():
            source = legacy if legacy.exists() else None
            try:
                rules = json.loads(source.read_text("utf-8")) if source else DEFAULT_RULES
                path.write_text(json.dumps(rules, indent=2) + "\n", encoding="utf-8")
            except (OSError, ValueError):
                log.warning("could not create %s; using defaults", path.name)
                return cls.defaults()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return cls(
                [
                    AskRule(r["kind"], str(r["argument"]))
                    for r in raw
                    if r["kind"] in ("shell", "write")
                ]
            )
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("could not read %s; using defaults", path.name)
            return cls.defaults()

    def as_json(self) -> list[dict[str, str]]:
        return [asdict(r) for r in self.rules]
