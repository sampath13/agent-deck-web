# Agent Sessions UI

A local, single-user web app for browsing, searching and controlling your **GitHub Copilot CLI**
and **Claude Code** sessions in one place. It reads the sessions those tools already write to
disk, and can take over a session from the browser and hand it back to the terminal.

> **Built with AI assistance.** This project was written with Claude (Claude Code) as a learning
> project. Treat it as you would any code you did not write yourself: read it, and run its tests.

## What it does

* **One list, one search** across both providers, each labelled, with filters (provider,
  repository, branch, date), pins, and a thread view (tool calls, subagents, usage, export).
* **Control from the browser.** Take over an idle session, send prompts, stop it, then release it
  so `copilot --resume <id>` or `claude --resume <id>` continues with the full history.
* **Permission cards.** Operations on the *ask list* (`git push`, `git reset --hard`, `.env`
  edits...) always show a card to a human, even in "Allow all" mode.
* **Agent jobs and a results screen.** A cheap read-only agent fetches items (for example
  tracker issues) on a schedule; you group, filter, search and start sessions from them. What a
  job fetches and how it is displayed is configuration, not code.

## Architecture

```
Browser (React SPA) --HTTP/JSON + SSE--> FastAPI backend (127.0.0.1)
                                          |- core: API, search index, permission gate, pins, jobs
                                          |- Copilot adapter  -> ~/.copilot, Copilot SDK
                                          '- Claude adapter   -> ~/.claude,  Claude Agent SDK
```

The core is provider-neutral and talks to each adapter through the `SessionProvider` contract
(`backend/app/providers/base.py`). No provider-specific code lives outside `providers/<name>/`.
The design is in `docs/` (`SPEC.md`, `architecture.calm.json`, the draw.io diagram).
`docs/SPEC-CHANGES.md` lists where the build differs from the spec and why.

## Setup

Starting on a new machine? Follow the step-by-step guide: **[docs/HOWTO-new-machine.md](docs/HOWTO-new-machine.md)** (macOS; it also has a Linux and Windows section, marked untested).

Needs macOS, Python 3.11 or later, and Node.js. The Copilot CLI and Claude Code are optional:
with one missing, the other still works.

```bash
scripts/setup.sh                                   # venv, dependencies, frontend build
backend/.venv/bin/python scripts/serve.py          # http://127.0.0.1:8770
```

Start at login (a macOS LaunchAgent, optional):

```bash
backend/.venv/bin/python scripts/install_startup.py --print       # preview, changes nothing
backend/.venv/bin/python scripts/install_startup.py               # install and start
backend/.venv/bin/python scripts/install_startup.py --uninstall
```

Development: `npm install && npm run dev` (API on 8765 with reload, Vite on 5173). To keep the dev
servers running after you close the terminal, use `scripts/dev-detached.sh start | stop | status`
(they stop at logout; the LaunchAgent above is the one that survives reboots). Run either the
LaunchAgent or the dev servers when you control sessions from the browser, not both at once:
each server treats the other's runtimes as "someone else's", so a session taken over in one
looks read-only in the other.

Configuration: `config/providers.json` enables providers (each entry may set `"home"`);
`backend/ask-rules.json` (created on first run) holds the ask list; job configs go in
`config/jobs/` (see `work-items.example.json`). Sign-in is whatever each CLI already uses; the
app stores no keys. The server logs to `logs/server.log`.

## Security model

* Binds to **127.0.0.1** only, and validates the **Host header on every route**, static files
  included, which blocks DNS rebinding. Anything but `localhost` or `127.0.0.1` gets a 400.
* State-changing routes also need a custom `X-Requested-With` header, and any `Origin` must be
  loopback.
* A session held by a terminal or IDE, active or idle, is **read-only** in the web. Ownership is
  decided by whether a living process other than this app's own runtimes holds the session. If
  ownership cannot be read, the session is treated as held by a terminal (fail closed).
* Ask-list operations always show a card. `bypassPermissions` is never used. For Claude Code, a
  `PreToolUse` hook enforces this before settings allow rules are read, so your own allow rule
  for `git push` cannot skip the card (tested against the real `claude` binary).
* Job agents can run only the MCP tools on their allow list; shell and file tools are refused.
  Claude job sessions are not saved (`CLAUDE_CODE_SKIP_PROMPT_HISTORY=1`).
* Prompts and the context your agents include go to each provider's model service, exactly as
  when you use the CLIs directly.

## Testing

`scripts/verify.sh` runs everything: the frontend build and unit tests, functional tests in
headless Microsoft Edge, `ruff`, `mypy` and `pytest`, and a scan for personal data. Tests use
only synthetic data in temporary folders and never touch your real `~/.copilot` or `~/.claude`.
`scripts/check-clean-clone.sh` clones the repository, runs setup, tests and starts the server
from scratch (needs network).

## Known limits

* **Copilot control is not verified against a real runtime.** No Copilot CLI was available when
  this was built; that code is tested with fake SDK objects. The `events.jsonl` and lock-file
  shapes were built from the spec. Try it on a throwaway session first.
* Claude Code's status files (`~/.claude/sessions/*.json`) are undocumented. Parsing is isolated
  in `providers/claude/live.py`; take-over is refused on unreadable data or Claude Code older
  than 2.1.269.
* A rewound Claude conversation branch still shows in the thread.
* Claude Code deletes transcripts after 30 days unless `cleanupPeriodDays` is raised.
* Not built: child-session linking for headless runs, prompt and skill pickers in the UI, the
  compact-and-switch dialog, the resizable side panel, and the Windows variants in the spec.
* One user, one machine. No accounts and no remote access, by design.

## Licence

No licence has been chosen yet.
