# Parity with `docs/SPEC.md`

Where the build matches the original spec, where it differs on purpose, and what is missing. Checked
against the code and the test suite, not from memory. Deliberate deviations are explained in
`docs/SPEC-CHANGES.md`; this file is the complete scorecard.

Legend: ✅ built and tested · 🟡 built but different or partial · ❌ not built · 🔬 built, but only tested
with fakes (no real Copilot runtime was available) · ➖ out of scope or deferred in the spec itself.

## 0.3 Acceptance criteria (12 of 12 covered by automated tests)

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | List shows non-job, non-child sessions; working and live first | ✅ | `test_indexer_and_list.py` (ranking, job hiding); browser list tests |
| 2 | Past-prompt search returns the session with a highlighted snippet | ✅ | `test_indexer_and_list.py`; browser search test |
| 3 | Terminal-held session (even idle > 2 h) is read-only, take-over 409; works after exit | ✅ 🔬 | `test_live.py`, `test_claude_read.py`, `test_criterion_3_…` (Copilot via fakes) |
| 4 | Allow all still shows a `git push` card | ✅ | `test_criterion_4_…` for both providers; browser test |
| 5 | Foreign `Host` rejected on every route | ✅ | `test_host_check.py` (about 90 cases, static files included) |
| 6 | Failed job refresh keeps previous data | ✅ | `test_criterion_6_…`, `test_jobs_api.py` |
| 7 | Job session cannot run shell or file tools | ✅ | `test_criterion_7_…` against the real `claude` binary; Copilot handler tested with fakes |
| 8 | After Release the session resumes in the terminal | ✅ 🔬 | `test_control.py`, `test_claude_control.py` (resume command returned) |
| 9 | One list and one search over both providers, labelled | ✅ | `test_multi_provider.py`; browser tests |
| 10 | Claude settings allow rule for `git push` still shows a card | ✅ | `test_criterion_10_…`, run against the real `claude` binary with a fake API |
| 11 | With one provider not installed the other works | ✅ | `test_multi_provider.py`, `test_api.py` registry tests |
| 12 | Claude job sessions leave no transcript | ✅ | `test_criterion_12_…`, plus a control test showing a transcript is written without the setting |

Non-functional targets (0.2): list and search over 2000 sessions in under 1 s ✅ (tested); 10 MB
thread in under 3 s ✅ (tested); first response within 60 s of restart ✅ (no slow warm-up exists,
since child linking is not built); loopback only ✅.

## 4.1 Session list

| Item | Status |
|---|---|
| Ranking (working 2, live 1, pinned +10, then newest), pinned divider rows | ✅ |
| Search via FTS5, quoted terms, `[[ ]]` snippets, escaped in the UI, filters, paging, "Load more" | ✅ |
| Row: summary, repo @ branch, owner chip, Allow-all chip, pin, live badge | ✅ |
| Job sessions always hidden (path-prefix check, not SQL `LIKE`) | ✅ |
| Stub rows for live or web-held sessions not yet indexed | ✅ (also covers new sessions with no first message) |
| **Child sessions hidden by default, `show_children` toggle, "a parent counts as working if a child is"** | ❌ |
| Left panel collapses to a rail; theme; 10 s refresh; hash routes | ✅ (route is `#<provider>/<id>`, see SPEC-CHANGES 1) |

## 4.2 Thread view

| Item | Status |
|---|---|
| Turns, tool calls (purpose text, arguments, result clipped at 20,000 chars), reasoning and "not recorded" | ✅ |
| Subagents as one-liners with a right panel (resizable, collapsible, width remembered) | ✅ (rebuilt to the design reference) |
| **Child sessions attached to the launching tool call and listed in the parent** | ❌ |
| Sticky header, live badge, pin, owner and permission chips, export, stats | ✅ (stats include subagents; Details panel shows files and external writes: an addition) |
| Live sessions open at the bottom, idle at the top; "Live refresh" polling `/version`; reload after a stream event | ✅ |
| Markdown with GFM and highlighting; links open in a new tab | ✅ |

## 4.3 Status model, 4.4 Control, 4.5 Permissions

| Item | Status |
|---|---|
| Live (< 2 h), working (60 s or tool in flight), ownership separate from live | ✅ |
| One owner at a time; terminal-held session read-only and take-over refused | ✅ |
| New session dialog: folder, name, model, effort, permission mode, first prompt with picker | ✅ |
| New session dialog: **context tier and agent** | ❌ (only the model and effort are offered; tier and agent are available per message, not at creation) |
| Creation as a background task that sends the first prompt; "Starting… Ns" | ✅ (plus failure reasons, Retry and Dismiss) |
| Composer: send, steer, stop (rejects pending permissions), per-send model, effort, tier | ✅ |
| Composer: **per-send agent** | 🟡 (backend supports it; the UI inserts "Use the X agent:" through the picker instead of a select) |
| Compact-and-switch: 409 `NEEDS_COMPACTION`, confirm, resend with `compact` | ✅ 🔬 |
| Take over (checks the lock pid, resets runtime to manual) and Release (returns resume command, Copy CLI command) | ✅ 🔬 |
| Session watcher every 3 s releases a web session a terminal opened | ✅ (now also explains it to the person: an addition) |
| Owner bar, Manual / Allow all (green, bright orange), auto-approved count on hover | ✅ |
| SSE stream: `snapshot`, `permission.request`, `permission.resolved`, `permission.auto`, `permission.mode`, `event` (with `ui.sent`), `released`, keepalive every 15 s | ✅ |
| Cards: Allow once / Deny / Allow for session; Allow all never skips ask-list, managed or sandbox-bypass requests | ✅ |
| Ask list defaults, matching rules, `GET /ask-rules`, legacy `deny-rules.json` migration | ✅ |
| Claude: `bypassPermissions` never used; `PreToolUse` hook plus `can_use_tool` | ✅ (proved against the real binary) |

## 4.6 Pickers and catalog

| Item | Status |
|---|---|
| Agents from user and project folders (Copilot adds six built-ins), de-duplicated | ✅ |
| Prompts (`*.prompt.md`, `mode` falls back to `agent`), prompt picker inserts the body | ✅ (composer and New dialog) |
| Skill picker inserts `/<command> ` | ✅ |
| **Skills via the SDK's `skills.discover`** | 🟡 read from `skills/*/SKILL.md` folders instead; skills known only to the runtime are not listed |
| Models: `{id, name, vendor, efforts, default_effort, tiers, context_window, long_context_window, supports_reasoning, price}` | 🟡 `id`, `name`, `efforts`, `tiers` and a `settings` block are provided; the other fields are not |
| Catalog failure is a 500; skills failure is `[]` | ✅ |
| Extra: configurable global folders for these lists (Settings) | ➕ addition |

## 4.7 Pinning and 4.8 Job results screen

| Item | Status |
|---|---|
| Pins in `data/pins.json`, keyed `provider:id`, legacy ids migrate to `copilot:` | ✅ |
| Groups, rules, sub-groups by parent (`hide_self`, `drop_empty_self`, climb to `stop_type`), filters, derive, columns, priority chips | ✅ |
| Everything collapsed by default, search auto-expands, Expand/Collapse all, persisted filters and expansion | ✅ |
| Select rows → Start session with templated first message and session name | ✅ |
| Refresh: scheduler (20 s first tick, then every 60 s), on demand, single flight, retry in 5 min, previous data kept | ✅ |
| Job name hard-coded in the UI | 🟡 now lists real jobs and prefers `work-items`. With none, a one-form setup detects the configured MCP server (Atlassian first), suggests a model, and writes the job with the spec's grouping (In flight / Yet to work / Done by status category, then by epic). Not run against a real Atlassian server. |

## 5 API and 6 Job framework

| Item | Status |
|---|---|
| Read routes, `/version`, `/export.md`, `/filters`, static files with SPA fallback, `TrustedHostMiddleware` | ✅ |
| Control guard: loopback `Origin`, `X-Requested-With` on non-GET (value `agent-ui`, see SPEC-CHANGES 2) | ✅ |
| `GET /api/control/sessions` returns `{id, working, pending, cwd, mode, model, effort, tier, agent}` | 🟡 returns id, provider, working, pending, cwd, mode, state, error; no model, effort, tier or agent |
| Jobs: shards in parallel with `max_parallel`, enrich merge, atomic cache, read-time pipeline, `allow` patterns | ✅ |
| Known gap: partial refresh replaces good data | ✅ fixed (`min_ratio`) |

## 7–10 Data, operations, platforms, bugs

| Item | Status |
|---|---|
| Copilot data: `session-store.db` read-only, `events.jsonl`, `workspace.yaml`, lock files | ✅ 🔬 (shapes built from the spec; the newer `.hold` file was found in real use and is handled) |
| **Child detection (`children.py`)**: headless runs linked to parents | ❌ (the spec lists it as deferred for Claude; the Copilot version was never built) |
| Restart procedure (check, release idle, ask) | 🟡 a manual procedure only; the server does not guard its own restart |
| Mac notes: LaunchAgent, `find_cli`, no `windll`, `.venv/bin/python` | ✅ (macOS first; Linux and Windows untested, see the how-to) |
| Windows task and PowerShell scripts from the original | ➖ replaced by the macOS LaunchAgent, as section 9 says |
| Section 10 bug fixes (ORDER BY, headless children, handler-level Allow all, background create, debounce, watcher, restart safety) | ✅ except the two child-session bugs, which depend on child detection |
| Frontend persisted state: `theme`, `navPanel`, `sidePanel`, `sideWidth`, `storyExpanded`, `storyFilters` | ✅ |

## Summary

- **Acceptance criteria:** 12 of 12 pass, with automated tests. Copilot behaviour is only tested with
  fakes because no Copilot runtime was available.
- **Not built:** child-session detection and everything that hangs on it (the list toggle, parent
  "working" roll-up, thread attachment); creation-time tier and agent selects; the richer model
  catalog fields.
- **Different on purpose:** provider-prefixed routes, `agent-ui`, transcripts parsed directly for
  Claude, skills read from folders, a Settings page, the Details panel, release notices.
- **Additions beyond the spec:** Settings for picker folders, new-session visibility and failure
  reporting, the Details panel, copy buttons, ownership diagnostics.
