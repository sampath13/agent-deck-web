from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.perms import DEFAULT_RULES, AskPolicy


@pytest.fixture
def policy() -> AskPolicy:
    return AskPolicy.defaults()


@pytest.mark.parametrize(
    "command",
    [
        "git push",
        "git push origin main",
        "git -C ../other push",
        "GIT PUSH --force",
        "cd x && git push",
        "git reset --hard HEAD~1",
        "git -c core.x=1 reset --soft --hard",
        "cat .env",
        "echo SECRET > .env.local",
        "cp a /srv/appsettings.Production.json",
        "echo hi > './.ENV'",
    ],
)
def test_protected_shell_commands_ask(policy: AskPolicy, command: str) -> None:
    assert policy.decide("shell", command) == "ask"


@pytest.mark.parametrize(
    "command",
    [
        "git pull",
        "git status",
        "git pushes",
        "git reset --soft HEAD",
        "ls -la",
        "echo environment",
        "cat env.txt",
    ],
)
def test_ordinary_shell_commands_are_auto(policy: AskPolicy, command: str) -> None:
    assert policy.decide("shell", command) == "auto"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/work/app/.env", "ask"),
        ("/work/app/.ENV", "ask"),
        ("/work/app/.env.production", "ask"),
        ("C:\\x\\appsettings.Production.json", "ask")
        if False
        else ("/x/appsettings.production.json", "ask"),
        ("/work/app/main.py", "auto"),
        ("/work/app/env.py", "auto"),
        ("/work/.environment/readme.md", "auto"),
    ],
)
def test_write_rules_match_basename_case_insensitively(
    policy: AskPolicy, path: str, expected: str
) -> None:
    assert policy.decide("write", path) == expected


def test_other_kinds_are_never_protected_by_rules(policy: AskPolicy) -> None:
    assert policy.decide("other", "git push") == "auto"


def test_unbalanced_quotes_still_checked(policy: AskPolicy) -> None:
    assert policy.decide("shell", "echo 'oops > .env") == "ask"


def test_describe(policy: AskPolicy) -> None:
    assert policy.describe()[:2] == ["shell(git push)", "shell(git reset --hard)"]


def test_creates_file_from_defaults(tmp_path: Path) -> None:
    path = tmp_path / "ask-rules.json"
    AskPolicy.load(path)
    assert json.loads(path.read_text()) == DEFAULT_RULES


def test_migrates_legacy_file(tmp_path: Path) -> None:
    (tmp_path / "deny-rules.json").write_text(json.dumps([{"kind": "shell", "argument": "rm -rf"}]))
    policy = AskPolicy.load(tmp_path / "ask-rules.json")
    assert policy.describe() == ["shell(rm -rf)"]
    assert (tmp_path / "ask-rules.json").exists()


def test_custom_rules_are_used(tmp_path: Path) -> None:
    path = tmp_path / "ask-rules.json"
    path.write_text(json.dumps([{"kind": "shell", "argument": "terraform apply"}]))
    policy = AskPolicy.load(path)
    assert policy.decide("shell", "terraform apply -auto-approve") == "ask"
    assert policy.decide("shell", "git push") == "auto"  # only what the file says


def test_unreadable_rules_fall_back_to_defaults_and_are_not_overwritten(tmp_path: Path) -> None:
    path = tmp_path / "ask-rules.json"
    path.write_text("{ not json")
    policy = AskPolicy.load(path)
    assert policy.decide("shell", "git push") == "ask"  # a broken list never means fewer cards
    assert path.read_text() == "{ not json"
