# Agent Sessions UI (Copilot and Claude Code): requirements and technical spec

Purpose: let another agent rebuild this app from scratch on a Mac. The architecture is also captured as code in `docs/architecture.calm.json` (FINOS CALM 1.0, validated with `npx @finos/calm-cli validate -a docs/architecture.calm.json`). Windows details are kept as written; section 9 lists Mac changes. This document contains no real session data, ticket data or credentials.

Scope: section 2A defines support for both providers. Sections 3 onward were written for Copilot; where they differ, section 2A wins.

## 0. Business requirements

Targets marked (proposed) are starting values to confirm.

### 0.1 Problem and goals
The Copilot session store could not be queried without asking Copilot itself.

| Goal | Measure |
|---|---|
| Find a past session without asking Copilot | Found and opened in under 30 s (proposed) |
| Continue a session from the browser and hand it back | Take over, send, release, then `copilot --resume <id>` keeps the full history |
| Humans stay in control of protected operations | Every ask-list match shows a card; none is auto-approved or silently refused |
| Change job behaviour without code | Query, grouping, columns and filters change through `config/` and prompt files only |

### 0.2 Non-functional targets (proposed)
- Session list and search respond within 1 s for 2000 sessions, after warm-up.
- A thread with a 10 MB `events.jsonl` opens within 3 s.
- First response after a restart within 60 s.
- Reachable from this machine only.

### 0.3 Acceptance criteria
1. The list shows all non-job, non-child sessions; working and live ones rank first.
2. A search term from a past prompt returns that session with a highlighted snippet.
3. A session open in a terminal, including one idle for more than 2 h, is read-only in the web and take-over returns 409. After the terminal exits, take-over works.
4. With Allow all on, `git push` still shows a permission card.
5. A request to any route (for example `/api/sessions`) with a Host other than `localhost` or `127.0.0.1` is rejected.
6. A failed job refresh keeps the previous data.
7. A job session cannot run shell or file tools.
8. After Release, the session resumes in the terminal (`copilot --resume <id>` or `claude --resume <id>`).
9. One list and one search return sessions from both providers, each labelled.
10. A Claude session with a settings allow rule for `git push` still shows a card.
11. With one provider not installed, the other works.
12. Claude job sessions leave no transcript.

### 0.4 Out of scope
- Multiple users, accounts or remote access.
- Web and terminal working on the same session at the same time.
- Editing or deleting session history.
- Integration-specific logic in Python.

## 1. What the app is

A local, single-user web UI over every GitHub Copilot CLI and Claude Code session on the machine.

- Browse and search all sessions (newest first); open one as a Reddit-style threaded conversation (tool calls, subagents, child sessions, usage).
- Companion to the terminal CLI: start, continue, stop and hand over sessions from the browser through the Copilot SDK (one owner at a time: web or terminal).
- Pin sessions. A generic "job results" screen lists items fetched by a cheap read-only agent (for example work items from a tracker), from which sessions can be started with prompts and skills.
- Local use only: binds to 127.0.0.1, no accounts.

Motivation: the Copilot session store could not be queried without asking Copilot itself.

## 2. Architecture

```
Browser (React SPA)
   |  HTTP/JSON + SSE
   v
FastAPI backend (127.0.0.1:8770, also serves frontend/dist)
   |- core:            API, search indexer, permission policy, pins, job runner
   |                   data/index.db, data/pins.json, data/cache/, data/jobs/, config/*, backend/ask-rules.json
   |- Copilot adapter: session-store.db, session-state/<id>/, agent and prompt folders
   |                   Copilot SDK -> Copilot runtime -> Copilot model service, MCP servers
   |- Claude adapter:  ~/.claude/projects/, ~/.claude/sessions/, ~/.claude and <cwd>/.claude
                       Claude Agent SDK -> Claude Code runtime -> Claude model service, MCP servers
Terminals (Copilot CLI, Claude Code) write their own session files; a session they hold is read-only in the web.
```

Backend modules (`backend/app/`; layout in 2A.1):

| Module | Responsibility |
|---|---|
| `main.py` | Read API, status ranks, stub rows, static frontend, startup (job scheduler, indexer, session watcher) |
| `control_api.py` | `/api/control/*` router, guards, error wrapping, request logging |
| `indexer.py`, `models.py` | Search index; provider-neutral types |
| `perms.py` | "Still ask me" rules, matching, session-approval options |
| `jobs.py` | Config-driven agent job runner |
| `pins.py` | Pin storage |
| `providers/copilot/` | `store`, `thread` (`events.jsonl`), `live` (lock files), `children`, `control` (SDK, `find_cli()`), `catalog` |
| `providers/claude/` | `store`, `thread` (transcripts), `live` (status files), `control` (Agent SDK, hook), `catalog` |

Frontend (`frontend/src/`): `App.tsx` (shell, list, new-session dialog, hash routing), `Thread.tsx`, `Control.tsx` (composer, permission cards, owner bar), `Pickers.tsx`, `Stories.tsx` (job results screen), `LiveBadge.tsx`, `api.ts` (types, fetch helpers), `styles.css`.

Principle: no integration-specific logic in Python. What a job fetches, how items are grouped, filtered and displayed is entirely in `config/<job>.json` plus prompt files.

## 2A. Multi-provider design

One provider-neutral core, one adapter per provider. No provider-specific code outside `providers/<name>/`. See `architecture.calm.json`.

### 2A.1 Layout
```
backend/app/
  main.py, control_api.py, jobs.py, pins.py, perms.py, indexer.py, models.py   (core)
  providers/base.py                                                            (contract)
  providers/copilot/{store,thread,live,children,control,catalog}.py
  providers/claude/{store,thread,live,control,catalog}.py
```

### 2A.2 Contract
```python
class SessionProvider(Protocol):
    id: str                                  # "copilot" | "claude"
    capabilities: Capabilities               # steer, compact, switch_agent, context_tier, switch_effort
    def scan(self, known: dict[str, int]) -> Iterable[SessionRecord]: ...
    def thread(self, sid: str) -> Thread: ...
    def status(self, sid: str) -> Status: ...        # live, working, owner: "web" | "cli" | None
    async def catalog(self, cwd: str) -> Catalog: ...
    async def create(self, spec: NewSession) -> ControlledSession: ...
    async def take_over(self, sid: str) -> ControlledSession: ...
    async def run_once(self, job: JobRun) -> str: ...

class ControlledSession(Protocol):
    async def send(self, prompt: str, options: SendOptions) -> None: ...
    async def abort(self) -> None: ...
    async def set_mode(self, mode: str) -> None: ...
    async def release(self) -> str: ...              # returns the resume command
```
`Thread`, `Usage` and the SSE event types are provider-neutral. The UI hides a control when the capability is false. Providers are enabled in `config/providers.json`; one that fails to start is reported and skipped.

### 2A.3 Provider differences
| Concern | Copilot | Claude Code |
|---|---|---|
| Sessions | `session-store.db`, `events.jsonl` | `list_sessions`, `get_session_messages`; transcripts under `~/.claude/projects/`, subagent files |
| Terminal ownership | living pid in `inuse.<pid>.lock` | living pid in `~/.claude/sessions/<pid>.json` for the session id |
| Control | Copilot SDK, one shared runtime | `claude-agent-sdk` `ClaudeSDKClient`, `resume=<id>` |
| Stop | abort | `interrupt()` |
| Capabilities in v1 | steer, compact, switch agent, context tier | none of these; effort is set at start only |
| Usage shown | AI units and tokens | tokens (history); cost only when the SDK reports it |

### 2A.4 Ownership
A session held by any process other than this app's own runtimes is read-only in the web, active or idle. "Own" means the pid is the backend or one of its descendants (`psutil`). The watcher releases a web session when a foreign holder appears. Claude status files are undocumented: keep parsing inside `providers/claude/live.py`, require Claude Code 2.1.269 or later, and disable take-over on older or unreadable data.

### 2A.5 Permissions
`perms.py` holds one policy: given kind (shell, write, other) and command or path, return `auto` or `ask`. Both adapters use it.
- Copilot: the permission handler, as in section 4.5.
- Claude: set `permission_mode="default"` explicitly; never `bypassPermissions`. A `PreToolUse` hook with `on_failure="block"` returns `ask` for ask-list matches, so allow rules in settings cannot skip them; `can_use_tool` shows the card, or approves unprotected calls when Allow all is on. Requires Python `claude-agent-sdk` 0.2.177 or later. Prove with acceptance criterion 10 before relying on it.
- Difference in Manual mode: the user's own Claude allow rules still approve matching unprotected calls without a card.

### 2A.6 Search, routes and data
- The core owns `data/index.db` (FTS5): `sessions(provider, id, cwd, repository, branch, title, created_at, updated_at, source_mtime)` and `search(provider UNINDEXED, id UNINDEXED, content)`. The indexer runs every 10 s and reads only changed sources. It replaces direct queries on Copilot's `search_index`, so ranking and paging cover both providers. Sessions deleted by the provider are removed from the index.
- Claude Code deletes transcripts after 30 days by default; raise `cleanupPeriodDays` to keep history.
- Routes become `/api/sessions/{provider}/{id}` and `/api/control/sessions/{provider}/{sid}/...`; the list and filters accept `provider=`; `POST /api/control/sessions` and `/catalog` take `provider`. Hash routing is `#<provider>/<id>`.
- Pins are keyed `provider:id`. Migrate existing pins to `copilot:<id>`.

### 2A.7 Jobs
`config/<job>.json` gains `"provider"` (default `copilot`) and a model id valid for it. `allow` stays `mcp:<server>/<tool>`; the Claude adapter translates it to `mcp__<server>__<tool>`, and a `PreToolUse` hook denies everything else (with `on_failure="block"`). Set `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1` so job sessions are not saved.

### 2A.8 Sign-in
Each provider uses the local CLI sign-in; the app stores no keys. Claude plan sign-in is for personal use: if the app is offered to others, use API keys.

### 2A.9 Delivery order
| Step | Work | Done when |
|---|---|---|
| 1 | Move Copilot code behind the contract; add the Host check | Existing behaviour unchanged; criterion 5 passes |
| 2 | Add the app index and provider in routes and pins | Search and pins work for Copilot |
| 3 | Claude read path | Criteria 9 and 11 pass |
| 4 | Claude ownership and control | Criteria 3, 4, 8 and 10 pass for Claude |
| 5 | Claude jobs | Criteria 6, 7 and 12 pass |

Deferred: linking headless `claude -p` child sessions to parents.

## 3. Tech stack

- Backend: Python 3.11+, FastAPI, uvicorn, `microsoft-copilot-sdk` 2.x, stdlib `sqlite3`. `requirements.txt`: `claude-agent-sdk>=0.2.177`, `psutil`, `fastapi>=0.115`, `uvicorn[standard]>=0.30`, `microsoft-copilot-sdk>=2.0`.
- Frontend: React 18, TypeScript 5, Vite 5, `react-markdown`, `remark-gfm`, `rehype-highlight`, `highlight.js`. Build: `tsc --noEmit && vite build`.
- Dev: root `package.json` with `concurrently`; backend on 8765 (`uvicorn --reload`), Vite on 5173 proxying `/api` to 8765. `npm start` runs uvicorn on 8765 without reload.
- Production: backend serves `frontend/dist` on port 8770 (env `COPILOT_UI_PORT`) started at logon by a scheduled task running `scripts/serve.py` (windowless, UTF-8 log `logs/server.log`, rotated to `server.log.old` above 5 MB).
- `.npmrc`: `registry=https://registry.npmjs.org/` (the default registry returned 403).
- Env vars: `COPILOT_HOME` (default `~/.copilot`; `catalog.py` ignores it and always uses `~/.copilot`), `COPILOT_UI_PORT`, `COPILOT_SDK_DEFAULT_CONNECTION` (set to `stdio` via `setdefault`), `COPILOT_CLI_PATH` (override for `find_cli()`).
- UI tests used headless Edge via puppeteer-core against a test server on another port.

## 4. Features

### 4.1 Session list
- All sessions ranked: working (2) and live (1) first, pinned adds +10, then `updated_at` descending. A parent counts as working if any child is working. Pinned sessions get divider rows "Pinned (n)" and "Other sessions".
- Search: FTS5 over `search_index`. The query is split with `[\w.\-]+`, each term double-quoted, terms joined by spaces (implicit AND); snippet via `snippet(search_index, 0, '[[', ']]', ' … ', 24)` (the frontend HTML-escapes then turns `[[ ]]` into `<mark>`); top 2000 hits by rank. Filters: repository, branch, `date_from`, `date_to` (YYYY-MM-DD). Paging: `limit` (default 50, max 500) and `offset`; "Load more…".
- Row: summary, repo @ branch, owner chip (`web`/`cli`), `allow-all` chip, pin button, live badge. Live badge: idle = light amber, live = hollow green ring, working = pulsing green dot.
- Hidden always: job sessions (cwd contains the jobs directory). Hidden by default: child sessions (`show_children` toggle).
- On the unfiltered first page, sessions that are live or web-held but not yet in the DB show as "stub" rows built from `workspace.yaml`.
- Left panel collapses to a "Sessions (N)" rail (localStorage `navPanel` = `open`/`closed`). Theme dark (default) or light (`theme`). List refreshes every 10 s.
- Hash routing: `#<session-id>` opens a session, `#stories` the job results screen.

### 4.2 Thread view
- Turns: user message then assistant nodes (content, reasoning, tool calls). A tool call is collapsible: head = tool name, the model's own purpose text if the arguments contain `description`/`intent`/`reason` (shell and task tools do), plus the auto summary; body = arguments and result (results clipped to 20000 chars with a `... [truncated N chars]` suffix).
- Reasoning: collapsible when text exists (`reasoningText`, or `reasoningBlocks.blocks[].thinking`). Claude models record only an encrypted signature, so those nodes show a dim "reasoning · not recorded" line (`reasoning_hidden` is true when `reasoningOpaque`/`reasoningBlocks` exists but no text).
- Subagents: the main canvas shows the orchestrator thread with subagent calls as one-liners. A right panel lists subagents and child sessions (expand/collapse all), is collapsible (`sidePanel`), and resizable by dragging its left edge (double-click resets; width in `sideWidth` px, clamp 260 px to 85% of the window).
- Child sessions are attached to the launching tool call (else to the last top-level assistant node at or before the child's creation time) and listed in the parent.
- Sticky header: title, live badge, pin, owner/permission chips, export, stats (cost as nano-AIU / 1e9 and tokens by model, files touched, refs, checkpoints).
- Live sessions open scrolled to the bottom; idle ones at the top. "Live refresh" checkbox polls `/version` every 5 s and reloads on change (also 600 ms after an SSE `event`).
- Markdown with GFM and highlighting. All links open in a new tab (`target=_blank rel="noopener noreferrer"`). Export: `/api/sessions/{id}/export.md` (attachment `<id>.md`).

### 4.3 Status model
- Live: an `inuse.<pid>.lock` exists and the pid is alive, and `events.jsonl` is less than 2 h old (older = idle, `live=false`).
- Live status and ownership are separate. Live status is about activity (above). Ownership is about the process: if any `inuse.<pid>.lock` has a living pid other than the web app's own runtime, the session is open in a terminal (`owner: cli`), however old `events.jsonl` is.
- Working: events within the last 60 s, or a tool call in flight (a `tool.execution_start` in the last 512 KB with no matching complete), excluding waits on a permission prompt.

### 4.4 Control (SDK companion to the CLI)
- One owner at a time. A session open in a terminal, active or idle, is read-only in the web: the thread can be browsed, the composer and Take over are unavailable, the owner chip shows `cli`, and the API refuses take-over (409 "exit it there, then take over").
- New session dialog: folder (default hard-coded as `DEFAULT_CWD` in `App.tsx`; blank = backend folder; catalog lookups debounced 600 ms and cached per cwd), name, model, reasoning effort, context tier, agent, permission mode (Manual or Allow all with confirm), optional first prompt with prompt/skill picker. Creation runs as a shielded background task that also sends the first prompt; the UI shows "Starting... Ns" and can be closed while it keeps starting. Cold start in a big repo can take minutes (code-search indexing).
- Composer: send, steer (immediate mode, only if already working), stop (abort; rejects pending permissions), per-send model/effort/tier/agent. `send` calls `switch_model` only if model/effort/tier changed; if the runtime needs compaction it returns 409 `NEEDS_COMPACTION:...`, the UI confirms "Compact and switch?" and resends with `compact: true`. Agent change uses `rpc.agent.select`; empty agent deselects.
- Take over: pre-checks ownership (the lock pid, not the live status), resumes via SDK, reads the runtime permission mode and if not manual resets it to manual (shows web Allow all if it was allow-all; if the reset fails, releases and returns 409).
- Release: disconnects, rejects pending permissions, resets mode; returns the resume command (`copilot --resume <id>`); "Copy CLI command" button.
- Session watcher (every 3 s): on its first look it records the lock pids as "ours"; if a new live pid later appears in a web-held session's locks (a terminal opened it; the runtime permits both), the web attachment is released so the UI shows CLI.
- Owner bar: "Controlled by web UI", working indicator, permission segment (Manual selected = green; Allow all selected = bright orange `#ff8c00`; hover shows auto-approved count), Stop, Copy CLI command, Release. No banner (it was removed as too flashy); the orange button and the title chip are the indicators.
- SSE `GET /api/control/sessions/{sid}/stream` (404 if not web-held): `data: <json>` lines, `: keepalive` every 15 s. Event types: `snapshot {working, mode, auto, pending[]}`, `permission.request {id, kind, command, intention, tool_call_id, session_option, protected, sandbox_bypass, detail}`, `permission.resolved {id}`, `permission.auto {count}`, `permission.mode {mode}`, `event {event, agent_id, working}` (includes a synthetic `ui.sent`), `released` (stream closes).

### 4.5 Permissions
- Manual: each request becomes a card: Allow once / Deny, plus "Allow for session" when the runtime offers it (`can_offer_session_approval`; options for write, read, shell command identifiers, MCP per server/tool, URL by domain).
- Allow all is implemented in the web handler, not the runtime (the runtime stays in manual mode so nothing carries over to a terminal). It auto-approves everything except (a) requests matching the ask list and (b) `managed_approval_required` or `request_sandbox_bypass` requests, which still show cards; protected cards offer no "allow for session". Switching to Allow all approves pending non-protected requests; the `auto` count resets on mode change. Requirement from the user: protected operations must ask a human, not be refused.
- Ask list `backend/ask-rules.json` (auto-created from defaults; migrates legacy `deny-rules.json`), format `[{"kind": "shell"|"write", "argument": "..."}]`. Defaults: shell `git push`, shell `git reset --hard`, write `.env`, `.env.*`, `appsettings.Production.json`. Matching: shell rules compile to a word-boundary regex (`git push` also matches `git -C x push`); write rules fnmatch the case-insensitive basename of the target file; a shell command matches a write rule if any token's basename matches (so commands touching `.env` ask; deliberate). `GET /ask-rules` returns `{"rules": ["shell(git push)", ...]}`.

### 4.6 Pickers and catalog
`GET /api/control/catalog`: models `{id, name, vendor, efforts, default_effort, tiers, context_window, long_context_window, supports_reasoning, price}` (tiers fall back to `["default","long_context"]`; failure = 500); agents `{name, description, model, source}` from `~/.copilot/agents/*.md`, `<cwd>/.github/agents/*.md` plus six built-ins, deduped; prompts from `~/.copilot/prompts` and `<cwd>/.github/prompts` (`*.prompt.md`, `agent` falls back to `mode`); skills via the SDK's `skills.discover` filtered to enabled and invocable (`{name, command, description, hint, invocable, source}`; failure = `[]`). A minimal frontmatter parser handles `>-`, `|` and folded lines. Sessions use `enable_config_discovery=True` so agents, skills and MCP servers load as in the CLI. Prompt picker inserts the body (and its model/agent); skill picker inserts `/<command> `.

### 4.7 Pinning
`POST /api/control/sessions/{sid}/pin` with `{pinned: bool}` returns `{id, pinned}`; stored in `data/pins.json` as `{sid: timestamp}`.

### 4.8 Job results screen
- Shows items of one job (the job name is a hard-coded constant in `Stories.tsx`), cached raw and grouped on read, so config changes apply without refetching. Polls every 3 s while a refresh runs, else every 60 s.
- Groups (config order) with ordered rules mapping a status (or status category) to a group; sub-grouping by a parent link (header = parent key as link + parent title; "none" subgroup last; subgroups sorted by latest update); the parent item itself is not listed as a row (`hide_self`) and a parent with no children is dropped (`drop_empty_self`); children of children resolve up to the `stop_type`.
- Everything collapsed by default (expanded ids in `storyExpanded`); text search auto-expands matches; Expand all / Collapse all.
- Filters from config: chip filters (counts, sorted by count desc) and `kind: "select"` dropdowns (options sorted by value desc, numeric-aware, with an optional "none" option for empty values). Selection persisted in `storyFilters` (`{field: string[]}`). A field can be derived from another by regex (`derive`).
- Columns from config: label, `link`, `kind: "datetime"` (relative time with tooltip), `empty` text for blanks; a priority-like column gets color-coded chips (highest red double-up, high orange-red up, medium amber bar, low blue down, lowest grey-blue double-down).
- Select rows then "Start session": the same pickers; the first message is `ui.message_template` filled with the instruction and one `ui.story_line` per item; default folder from `ui.default_cwd`; default session name `Stories: K1, K2, K3 +N`.
- Refresh: automatic every `refresh_minutes` (scheduler first tick after 20 s, then every 60 s) and on demand; single-flight; on failure the previous data stays and it retries after 5 minutes (constant in `jobs.py`).

## 5. API summary

Session routes take the provider as in 2A.6; the paths below omit it.

Read: `GET /api/sessions` returns `{total, items[]}` (store columns, `turn_count`, `nano_aiu`, `snippet`, `live`, `active`, `children_working`, `owner`, `perm_mode`, `pinned`); `GET /api/sessions/{id}` (id regex `^[0-9a-fA-F-]{8,64}$`) returns `{session, files, refs, checkpoints, usage_by_model, thread{turns, models, usage}, source: "events"|"turns", version}` and falls back to the `turns` table without an `events.jsonl`; `GET /api/sessions/{id}/version` (token `<mtime_ns>-<size>-<A|L|I>`, or `0-<flag>`); `GET /api/sessions/{id}/export.md`; `GET /api/filters` (`{repos, branches}`). `/assets` is mounted and `/{path}` falls back to `index.html` when `frontend/dist` exists.

Host validation (required, all routes): add Starlette `TrustedHostMiddleware` with `allowed_hosts=["localhost", "127.0.0.1"]` to the app, so the read API, export and static files are protected against DNS rebinding as well.

Control (`/api/control`): in addition, the guard requires an Origin (when present) with a loopback hostname, and header `X-Requested-With: copilot-ui` on every non-GET request (the frontend sends it on GETs too). Errors are `{detail}` (400 bad input, 404 unknown, 409 in use / `NEEDS_COMPACTION`).
- `GET /catalog`; `GET /sessions` returns `[{id, working, pending, cwd, mode, model, effort, tier, agent}]`
- `POST /sessions` `{cwd, model, name, prompt, effort, tier, agent, mode}` returns `{id}`
- `POST /sessions/{sid}/take-over` returns `{id}`; `/send` `{prompt, steer, model, effort, tier, agent, compact}` returns `{ok}`; `/abort`; `/release` returns `{ok, resume, permissions_reset}`; `/permission-mode` `{mode}` returns `{mode, approved_pending}`; `/pin`
- `POST /sessions/{sid}/permissions/{rid}` `{decision: "allow"|"allow-session"|"deny"}`; `GET /sessions/{sid}/stream` (SSE)
- `GET /ask-rules`; `GET /jobs/{name}` (name regex `^[A-Za-z0-9_-]{1,60}$`) returns `{name, title, columns, groups, ui, filters, subgroup, vars, refresh_minutes, items, fetched_at, took_seconds, running, running_for, error, next_auto_refresh}`; `POST /jobs/{name}/refresh` returns the same plus `started`.

## 6. Job framework

For each pass and shard the runner creates a throwaway SDK session (named `[job] <name>`, cwd `data/jobs`, `enable_config_discovery=True` so the user's signed-in MCP servers load), sends the rendered prompt (`{{var}}` substitution from config `vars` plus the shard's overrides), waits for idle (`timeout_seconds`, default 240), parses the last assistant message as a JSON array (code fences and surrounding prose tolerated; a dict answer is unwrapped via `result_key`, default `items`), then deletes the session. Permission handler: approves only requests matching `allow` patterns (`mcp:<server>/<tool>`, fnmatch), rejects everything else (shell, files, other tools).

- `shards`: a list of var-override objects; each becomes a separate session; they run in parallel, limited by `max_parallel` (default 4), a process-wide semaphore created from the first job config run (changing it needs a restart). Reason: one cheap agent paging through hundreds of rows stops early or times out; small shards are reliable.
- `enrich`: extra passes (own prompt and optional shards) whose rows are merged into the base rows by `merge_on` key. If an enrich pass fails the base data is still cached; if any base shard fails the refresh fails and the old cache is kept.
- Cache `data/cache/<job>.json` = `{fetched_at (epoch s), took_seconds, items}`, written via `.tmp` + `os.replace`.
- Read-time pipeline: `derive` fields (regex, group 1 if present) then classify (first rule whose non-`group` fields all match case-insensitively by list membership, else `default_group`), `url` from `ui.item_url` (vars merged under item fields), subgroup resolution, sort by `sort.field` (string compare), stable sort by group order (unknown groups last).

Neutral example config (`config/work-items.json`; replace names, queries and tool names for your tracker):

```json
{
  "title": "My work items",
  "model": "<cheap-fast-model-id>", "reasoning_effort": "low",
  "timeout_seconds": 600, "max_parallel": 4, "refresh_minutes": 30,
  "prompt_file": "work-items.prompt.md",
  "vars": { "site": "tracker.example.com", "query": "assignee = me", "page_size": 50, "max_pages": 6 },
  "shards": [ { "query": "assignee = me AND done = false" }, { "query": "assignee = me AND done = true" } ],
  "enrich": [ { "prompt_file": "work-items.extra.prompt.md", "merge_on": "key", "shards": [ { "query": "assignee = me AND has_milestone" } ] } ],
  "allow": [ "mcp:<server>/<server>-<search-tool>", "mcp:<server>/<server>-<get-tool>" ],
  "groups": [ { "id": "inflight", "label": "In flight" }, { "id": "todo", "label": "Yet to work" }, { "id": "done", "label": "Done" } ],
  "rules": [
    { "group": "inflight", "status": ["In Progress", "In Review"] },
    { "group": "todo", "status": ["Backlog", "Ready"] },
    { "group": "done", "status_category": ["Done"] }
  ],
  "default_group": "done",
  "derive": [ { "field": "project", "from": "key", "pattern": "^([A-Za-z0-9]+)-" } ],
  "filters": [ { "field": "project", "label": "Project" }, { "field": "milestone", "label": "Milestone", "kind": "select", "none_label": "No milestone" } ],
  "sort": { "field": "updated", "descending": true },
  "subgroup": { "id_field": "parent", "title_field": "parent_title", "type_field": "parent_type", "stop_type": "Epic", "self_when_type": "Epic", "drop_empty_self": true, "hide_self": true, "label": "Epic", "none_label": "No epic" },
  "columns": [
    { "field": "key", "label": "Key", "link": true }, { "field": "title", "label": "Title" },
    { "field": "status", "label": "Status" }, { "field": "priority", "label": "Priority" },
    { "field": "milestone", "label": "Milestone", "empty": "--" }, { "field": "updated", "label": "Updated", "kind": "datetime" }
  ],
  "ui": {
    "item_url": "https://{{site}}/browse/{{key}}",
    "story_line": "- {{key}}: {{title}} [{{status}}] {{url}}",
    "message_template": "{{instruction}}\n\nItems:\n{{stories}}",
    "default_cwd": "/path/to/repo"
  }
}
```

Prompt pattern (`work-items.prompt.md`), proven to work with a cheap model:

```
You are a read-only data fetcher. Use ONLY the <tracker> tools. Do not use any other tool and do not modify anything.
1. Find the site/cloud id for {{site}}.
2. Run this search: `{{query}}`. Request {{page_size}} results per call; follow the next-page token until none or {{max_pages}} calls. Request only the fields you need.
3. Look up parent titles with ONE extra search for all distinct parent keys not yet known. Every item must be included.
4. Answer with ONLY a JSON array, no prose and no code fence, one object per item with exactly these keys: key, title, status, status_category, priority, updated (ISO 8601 as returned), parent (parent key, falling back to an epic-link-style field), parent_title, parent_type.
If there are no items, answer `[]`.
```

The enrich prompt requests only one extra field per item and answers `[{"key", "milestone"}]`. Field ids of custom fields (epic link, sprint) are tracker-specific: discover them once with a single-item lookup that returns field names.

## 7. Data the app depends on

- `~/.copilot/session-store.db` (open read-only): `sessions` (id, cwd, repository, branch, summary, created_at, updated_at), `turns`, `checkpoints`, `session_files`, `session_refs`, FTS5 `search_index`, `assistant_usage_events`. Timestamps mix SQLite and ISO formats; compare with `replace(substr(ts,1,19),'T',' ')`. Never use a bare integer in `ORDER BY` (it means a column position).
- `~/.copilot/session-state/<id>/events.jsonl`: JSON objects with `type`, `timestamp`, `data`, optional `agentId`. Used: `user.message`, `assistant.message` (content, reasoningText, reasoningOpaque, reasoningBlocks, toolRequests[{toolCallId, name, arguments, intentionSummary, toolTitle}], model), `tool.execution_start/complete`, `subagent.started` (agentDisplayName/agentName, model, executionMode) and `subagent.completed` (totalTokens, totalToolCalls, durationMs), `session.usage_record` (usage.inputTokens, outputTokens, cacheReadTokens, cacheWriteTokens, copilotUsage.totalNanoAiu). A tool's title is `intentionSummary`, falling back to `toolTitle`; messages with no content, tools or reasoning are dropped; subagent tool calls nest under the owning tool via an `agentId` container.
- `workspace.yaml`, `inuse.<pid>.lock` (same folder). Runtime logs: `~/.copilot/logs/process-<epochms>-<pid>.log`.
- Child detection (`children.py`): a session is a child if it is headless (its first `user.message` without a `source` field has NO `clientTurnId`; interactive turns carry one) and either its cwd matches `session-state[\\/]<36-char-id>[\\/]` of a different session, or it was created during a >= 10 s shell tool call of another session (the innermost, latest-starting window wins). The shell tool name is hard-coded as `powershell` in the window scan (`"toolName":"powershell"`, command from `arguments.command`). Computed in a background thread, cached 60 s (startup blocks up to 60 s), windows cached per file by `(mtime_ns, size)`; timestamps are converted with `time.mktime`, i.e. naive times are read as local time.

## 8. Operations

- Setup: venv, `pip install -r backend/requirements.txt`, `npm --prefix frontend install`, `npm --prefix frontend run build`.
- Always-on (Windows): `scripts/install-startup.ps1` registers task `CopilotSessionsUI` (at logon, `pythonw.exe scripts\serve.py`, no time limit, restart 3 times at 1 minute); `-Uninstall` removes it.
- Restart procedure: list web-held sessions, release idle ones, never restart while one is working (ask the user), stop/start the task, allow 30 to 60 s for the first response (child-map warm-up). Config and prompt edits need no restart (except `max_parallel`); Python changes do; frontend changes need a rebuild and page reload.
- SDK: `CopilotClient(mode="coding-agent", runtime=RuntimeConnection.for_spawned_stdio(path=cli)).start()` with `COPILOT_SDK_DEFAULT_CONNECTION=stdio` (the npm CLI lacks the in-process native library). Session kwargs: `session_id` (uuid), `permissions={"on_request": handler}`, `enable_config_discovery=True`, `working_directory`, `model`, `name`, `inference={reasoning_effort, context_tier}`, `agents={"selected": agent}`. `find_cli()` searches PATH and the global npm package, since `COPILOT_CLI_PATH` is only set inside Copilot CLI shells. Creating a session with an agent takes about 15 s versus about 2 s without.
- Windows-only SDK behavior to know: runtime spawns hide their window; a resumed session keeps its runtime permission mode.

## 9. Mac notes

- `find_cli()` looks only for `copilot.exe` (PATH and `node_modules/@github/copilot/node_modules/@github/copilot-*/copilot.exe`) and the error text says "copilot.exe". On Mac search for `copilot` (no extension, `<npm prefix>/lib/node_modules/...`); `COPILOT_CLI_PATH` still overrides.
- `live.py:pid_alive` uses `ctypes.windll` (the whole app fails to import on Mac). Use `os.kill(pid, 0)` (treat `PermissionError` as alive) or psutil.
- `children.py` scans for tool name `powershell`; on Mac the shell tool name will differ (probably `bash`), so child linking would silently find nothing. Make the tool names configurable.
- Hard-coded Windows paths: `DEFAULT_CWD` and the dialog placeholder in `App.tsx`, `ui.default_cwd` in job configs.
- Service: replace the scheduled task with a LaunchAgent (`RunAtLoad`, `KeepAlive`, `StandardOutPath` to `logs/server.log`) running `.venv/bin/python scripts/serve.py`; no windowless-launcher trick or UTF-16 log handling is needed.
- Scripts: root `package.json` uses `py -m venv` and `backend\.venv\Scripts\python`; use `python3 -m venv backend/.venv` and `backend/.venv/bin/python`.
- Job-session filter uses `cwd NOT LIKE '%<jobs dir>%'`; `_` or `%` in the install path act as wildcards on any platform. Verify `~/.copilot` has the same layout (assumed).
- Use Chrome/Chromium instead of Edge for browser tests. Stale-lock checks matter more on macOS since open files can be deleted.

## 10. Bugs found and fixes

| Bug | Cause | Fix |
|---|---|---|
| Many unexplained sessions the user never started | Headless `copilot -p` runs spawned by one of the user's own sessions | Child linking (section 7); hidden by default and shown inside the parent |
| User's own session classified as child | Memory-injected first message looked headless | Check the first user message has no `source` and no `clientTurnId` |
| Server died when its console was closed | Started in a visible console | Windowless `pythonw` via scheduled task, UTF-8 log |
| List returned 500 when no session was live | `ORDER BY 0` is a column position | Use an expression like `(s.id IS NULL)` |
| Allow all refused protected commands instead of asking | Runtime deny rules refuse silently | Handler-level Allow all with an ask list that shows a card |
| A new session did not start | Slow cold start plus a dropped browser request lost the session and first prompt (likely, not proven) | Shielded background create that sends the first prompt; logging; "Starting..." UI |
| Dozens of catalog requests while typing a folder | No debounce | 600 ms debounce, per-cwd cache |
| Wrong status buckets in the job screen | Status names were guessed; a category lumped an unrelated status with "To Do" | Query the real statuses; rules name statuses explicitly, category only as fallback |
| Job returned far fewer items than exist; parents vanished into "none" | One cheap agent paging hundreds of rows stops early; a page cap hid rows; an extra heavy field made it slower | Sharded parallel sessions with a concurrency cap, a light enrich pass merged by key, timeout 600 s |
| Items missed their parent | The tracker used an epic-link custom field instead of `parent` | Request that field, fall back to it, one extra lookup for parent titles |
| Parent listed as a row inside its own group | Parents headed their own subgroup and were rows too | `hide_self` |
| UI claimed "web" after the user continued in the CLI | Both attachments coexist; the web one was never dropped | Session watcher releases on a foreign live lock |
| Reasoning rarely visible | Claude returns encrypted thinking only | "not recorded" marker; fallback fields; show the tool `description` as purpose |
| Restarts interrupted held sessions | Web-held sessions live in the server process | Restart procedure: check, release, ask |

Known gap: a refresh that returns many fewer items than before is cached as-is (this once replaced good data with partial data). Add a completeness check or keep the old cache when the new one is much smaller.

## 11. Lessons learned

- Keep integrations config-driven; the user adjusts statuses, grouping, columns, filters and prompts without code changes.
- Cheap models are unreliable for long pagination: shard, keep per-session output small, cap parallelism, keep the previous cache on failure.
- Verify against real data; assumed statuses and field ids were wrong every time.
- The runtime lets several processes attach to one session; ownership must be enforced by the app (lock files, watcher).
- "Ask a human" is different from deny rules or runtime allow-all; implement it in the permission handler.
- Never tie session creation to one HTTP request; cold starts can take minutes.
- Build small increments, run `tsc --noEmit` before deploying, test UI changes in headless-browser runs.
- Persisted UI state (localStorage): `theme`, `navPanel` and `sidePanel` (`open`/`closed`), `sideWidth` (px), `storyExpanded`, `storyFilters`.
- Keep indicators quiet: one per state (button and title chip), no banners.
