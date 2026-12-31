# Spec changes proposed during the build

Each item is where the build differs from `docs/SPEC.md`, or where the spec was unclear or out of
date. Every one was found by checking the current SDKs or by a test.

| # | Spec says | Build does | Why |
|---|---|---|---|
| 1 | Sections 3 to 8 use unprefixed routes and `#<id>` | Routes and hashes carry the provider: `/api/sessions/{provider}/{id}`, `#<provider>/<id>` | Section 2A.6 wins; one scheme everywhere |
| 2 | `COPILOT_UI_PORT`, header `X-Requested-With: copilot-ui` | `AGENT_UI_PORT`, `agent-ui` | Two providers now |
| 3 | `SessionProvider` has no `version()` or `session_ids()` | Both added | `/version` polling needs the first; the indexer needs the second to drop deleted sessions |
| 4 | `create(spec)` and `take_over(sid)` | Both also take a `PermissionGate` | The provider must be able to ask the core for a card |
| 5 | Stub rows built from `workspace.yaml` | Such sessions enter the index through `scan` | One code path; no separate stub type |
| 6 | Claude read path via `list_sessions` and `get_session_messages` | Transcripts parsed directly | Both functions exist, but read the global `CLAUDE_CONFIG_DIR`, which is awkward for tests and not thread-safe |
| 7 | A `PreToolUse` hook returning `ask` keeps allow rules from skipping the card | Same, **proven** against the real `claude` binary | Without the hook, a settings allow rule skips the card |
| 8 | Job configs in `config/<job>.json` | `config/jobs/<job>.json`; `*.example.json` ignored | `config/providers.json` already lives in `config/` |
| 9 | Known gap: a partial refresh replaces good data | A refresh below `min_ratio` (default 0.5) of the cache is refused | Completeness check the spec asked for |
| 10 | Enrich passes "merge by key" | An enrich row with no matching base item is ignored | Otherwise it becomes a half-empty item |
| 11 | `find_cli()`, spawned stdio runtime | Still used when a `copilot` CLI is found; otherwise the SDK's own runtime | SDK 2.x can download and manage its own runtime |
| 12 | Session list "stub" and search use Copilot's `search_index` | The app's own FTS5 index only | Section 2A.6 already says so; section 4.1 is stale |
| 13 | `self_when_type` for sub-grouping | Read as "an item whose own `type` equals this is a parent row" | The spec's sample items carry no type of their own |

| 14 | A job config is written by hand from the example | Stories offers a one-form setup that detects the MCP server, and writes `config/jobs/work-items.json` (git-ignored) | People should not have to copy files; the spec's grouping is kept, using status *categories* so no status names are guessed |

| 15 | Search terms are double-quoted, so only whole words match | Each quoted term also matches the start of a word (`authen` finds `authentication`); punctuation-only terms are dropped | Exact words made search look broken while typing. Mid-word text is still not matched |
| 16 | Session list search covers prompts and replies | It also covers title, repository and branch (ranked above content); the index is rebuilt when its schema version changes | Asked for in use |
| 17 | No search inside a session | Search button and Cmd/Ctrl+F in a session: any substring, across the main thread and all subagents, including nested ones; opens and highlights the match | Asked for in use. Headless child sessions are not detected, so are not covered |
| 18 | No way to start a job over | "Reset job" on Stories: keeps the config as `*.json.bak` (git-ignored), clears the cached items and shows the setup form again | Asked for in use |
| 19 | Allow entries name the MCP server literally | `{{server}}` is filled from `server` in the config, else the only Atlassian server detected; none or several stops the refresh. Refused MCP tools are shown, and "no items" after a refusal keeps the old data | Server names differ between machines, and refusals were silent |
| 20 | Composer offers steering during a turn | Only where the provider can steer (Copilot). Otherwise Send waits for the turn to end. A refused message goes back into the box; steering never switches model or agent | Messages typed during a turn were being lost |
| 21 | Allow entries match the tool name as reported | For Copilot, a leading `<server>-` on the tool name is also ignored when matching | Copilot reports `atlassian-getX`, so `get*` matched nothing |
| 22 | Allow lists are name patterns written by hand or by setup | Setup lists the server's tools and writes the exact names the person ticks (read-only ones pre-ticked); "Re-check tools" does it again. Name patterns remain the fallback when listing fails | Tool names differ between servers, and patterns had to be guessed |
| 23 | The generated job lists key, title, status, priority, updated | It also fetches the issue type (so epics are headings only), sprint (new column) and each issue's web address (used when no site is configured; https only) | Asked for after real use |
| 24 | Model picker shows what the SDK lists | Models disabled by policy are hidden, and the list is read again after 60 s | The SDK keeps its first answer until the client closes, so a disabled model stayed in the list |

## Not verified against the real thing

* The Copilot runtime (no `copilot` CLI was available): control code is tested with fake SDK
  objects built from the real SDK dataclasses. `rpc.agent.select`, `rpc.history.compact` and
  `permission_mode_result` follow the SDK 2.0.16 signatures but have not run against a runtime.
* The `events.jsonl` and `inuse.<pid>.lock` shapes, and some `session-store.db` column names,
  were built from the spec.
* Claude Code's status files are undocumented; the keys used were observed in version 2.1.x.

For the full item-by-item scorecard against the spec, including what is not built, see `docs/PARITY.md`.
