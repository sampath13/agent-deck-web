import { detailOf } from "./apiError";

// Types mirror the backend's JSON. Every request carries the CSRF header the backend requires
// on non-GET calls (harmless on GET).
export interface SessionItem {
  provider: string;
  id: string;
  cwd: string;
  repository: string;
  branch: string;
  title: string;
  created_at: string;
  updated_at: string;
  live: boolean;
  working: boolean;
  owner: "web" | "cli" | null;
  holder: string;
  perm_mode: string; // "manual" / "allow-all" while the web controls it, "" otherwise
  pinned: boolean;
  snippet: string;
  state?: "starting" | "ready" | "failed" | ""; // only for sessions held here that have no transcript yet
}

export interface ToolCall {
  id: string;
  name: string;
  purpose: string;
  summary: string;
  arguments: Record<string, unknown>;
  result: string | null;
  result_truncated: number;
  success: boolean | null; // true worked, false failed, null still running or unknown
  nested: Node[];
}

export interface Node {
  content: string;
  reasoning: string;
  reasoning_hidden: boolean;
  model: string;
  tool_calls: ToolCall[];
  agent_id: string | null;
  timestamp: string;
}

export interface Turn {
  user: string;
  timestamp: string;
  nodes: Node[];
}

export interface Usage {
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  cost_nano_aiu: number;
  by_model: Record<string, Record<string, number>>;
}

export interface Subagent {
  id: string;
  tool_call_id: string;
  name: string;
  model: string;
  total_tokens: number;
  total_tool_calls: number;
  duration_ms: number;
  done: boolean; // finished (completed, failed or stopped)
  last_activity: string; // ISO time of its last recorded activity, "" if unknown
}

export interface SessionMeta {
  title: string;
  cwd: string;
  repository: string;
  branch: string;
  created_at: string;
  updated_at: string;
}

export interface SessionStats {
  turns: number;
  messages: number;
  tool_calls: number;
  tools: Record<string, number>;
  subagents: number;
  subagent_messages: number;
  subagent_tool_calls: number;
  models: string[];
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  cost_nano_aiu: number;
  by_model: Record<string, Record<string, number>>;
  model_calls: Record<string, number>;
  duration_seconds: number | null;
}

export interface FileChange { path: string; action: "created" | "modified"; count: number; tools: string[] }
export interface ShellWrite { command: string; kind: string; external: boolean }
export interface ExternalCall { server: string; tool: string; summary: string; has_result: boolean }
export interface SessionChanges {
  files: FileChange[];
  shell_writes: ShellWrite[];
  external: ExternalCall[];
  external_reads: number;
}

export interface ReleaseNotice {
  kind: "opened-elsewhere";
  holder: string;
  cancelled: boolean; // a turn was running (or waiting for approval) and was stopped
  at: string;
}

export interface SessionDetail {
  notice: ReleaseNotice | null;
  stats: SessionStats;
  changes: SessionChanges;
  provider: string;
  id: string;
  session: SessionMeta | null;
  status: { live: boolean; working: boolean; owner: "web" | "cli" | null; holder: string };
  pinned: boolean;
  source: string;
  version: string;
  thread: {
    turns: Turn[];
    models: string[];
    usage: Usage;
    subagents: Subagent[];
    files: Record<string, unknown>[];
  };
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { "X-Requested-With": "agent-ui", "Content-Type": "application/json", ...init?.headers },
  });
  if (!res.ok) {
    const body: unknown = await res.json().catch(() => null);
    throw new Error(detailOf(body, `${res.status} ${res.statusText}`));
  }
  return (await res.json()) as T;
}

export interface ListQuery {
  q: string;
  provider: string;
  repository: string;
  branch: string;
  limit: number;
}

export function fetchSessions(query: ListQuery): Promise<{ total: number; items: SessionItem[] }> {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) if (v !== "" && v !== 0) params.set(k, String(v));
  return request(`/api/sessions?${params}`);
}

export const fetchFilters = () => request<{ repos: string[]; branches: string[] }>("/api/filters");
export const fetchProviders = () =>
  request<{ providers: { id: string; capabilities?: { steer?: boolean } }[] }>("/api/providers");
export const fetchDetail = (provider: string, id: string) =>
  request<SessionDetail>(`/api/sessions/${provider}/${id}`);
export const fetchVersion = (provider: string, id: string) =>
  request<{ version: string }>(`/api/sessions/${provider}/${id}/version`);
export const setPinned = (provider: string, id: string, pinned: boolean) =>
  request<{ id: string; pinned: boolean }>(`/api/control/sessions/${provider}/${id}/pin`, {
    method: "POST",
    body: JSON.stringify({ pinned }),
  });

// ---- control (milestone 4) ----
export interface HeldSession {
  id: string;
  provider: string;
  working: boolean;
  pending: number;
  cwd: string;
  mode: "manual" | "allow-all";
  name: string;
  state: "starting" | "ready" | "failed";
  error: string; // why a start failed, or why the last message failed
  starting_for: number;
}

export interface PermissionCard {
  id: string;
  kind: "shell" | "write" | "other";
  command: string;
  intention: string;
  tool_call_id: string;
  session_option: string | null;
  protected: boolean;
  sandbox_bypass: boolean;
  detail: string;
}

export type Decision = "allow" | "allow-session" | "deny";

export type StreamEvent =
  | { type: "snapshot"; working: boolean; mode: string; auto: number; error?: string; pending: PermissionCard[] }
  | ({ type: "permission.request" } & PermissionCard)
  | { type: "permission.resolved"; id: string }
  | { type: "permission.auto"; count: number }
  | { type: "permission.mode"; mode: string }
  | { type: "event"; event: string; working?: boolean; error?: string }
  | { type: "released"; reason: string };

export interface NewSessionBody {
  provider: string;
  cwd: string;
  model: string;
  name: string;
  prompt: string;
  effort?: string;
  mode: "manual" | "allow-all";
}

const ctl = (p: string, id: string, action: string) => `/api/control/sessions/${p}/${id}/${action}`;
const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export const fetchHeld = () => request<HeldSession[]>("/api/control/sessions");
export const createSession = (body: NewSessionBody) => post<{ id: string }>("/api/control/sessions", body);
export const retrySession = (p: string, id: string) => post<{ id: string }>(ctl(p, id, "retry"));
export const takeOver = (p: string, id: string) => post<{ id: string }>(ctl(p, id, "take-over"));
export interface SendSettings { model?: string; effort?: string; tier?: string; compact?: boolean }
export const sendPrompt = (p: string, id: string, prompt: string, steer = false, settings: SendSettings = {}) =>
  post<{ ok: boolean }>(ctl(p, id, "send"), { prompt, steer, ...settings });
export const abortSession = (p: string, id: string) => post<{ ok: boolean }>(ctl(p, id, "abort"));
export const releaseSession = (p: string, id: string) =>
  post<{ ok: boolean; resume: string }>(ctl(p, id, "release"));
export const setPermissionMode = (p: string, id: string, mode: string) =>
  post<{ mode: string; approved_pending: number }>(ctl(p, id, "permission-mode"), { mode });
export const decide = (p: string, id: string, rid: string, decision: Decision) =>
  post<{ ok: boolean }>(`${ctl(p, id, "permissions")}/${rid}`, { decision });
export interface CatalogModel { id: string; name?: string; description?: string; efforts?: string[]; tiers?: { id: string; name?: string }[] }
export interface CatalogSettingSupport { changeable: boolean; reason: string }
export interface PickerItem { name: string; description?: string; body?: string; command?: string; source?: string }
export const fetchCatalog = (provider: string, cwd: string) =>
  request<{
    models: CatalogModel[]; agents: PickerItem[]; prompts: PickerItem[]; skills: PickerItem[];
    settings?: Partial<Record<"model" | "effort" | "tier", CatalogSettingSupport>>; // can it change mid-session?
  }>(
    `/api/control/catalog?provider=${encodeURIComponent(provider)}&cwd=${encodeURIComponent(cwd)}`,
  );

export interface FolderCheck { ok: boolean; path: string; reason: string }
export const checkFolder = (path: string) =>
  request<FolderCheck>(`/api/control/folder/check?path=${encodeURIComponent(path)}`);
export const pickFolder = () => post<{ path: string | null }>("/api/control/folder/pick");
export const fetchRecentFolders = () => request<{ folders: string[] }>("/api/control/folders");
export const streamUrl = (p: string, id: string) => ctl(p, id, "stream");

// ---- job results (milestone 5) ----
export interface JobColumn { field: string; label: string; link?: boolean; kind?: string; empty?: string }
export interface JobFilter { field: string; label: string; kind?: "select"; none_label?: string }
export interface JobItem extends Record<string, unknown> { key: string; group: string; subgroup?: string; url?: string }
export interface JobView {
  name: string;
  title: string;
  columns: JobColumn[];
  groups: { id: string; label: string }[];
  filters: JobFilter[];
  subgroups: { id: string; title: string; latest: string }[];
  ui: { story_line?: string; message_template?: string; default_cwd?: string };
  subgroup?: { none_label?: string; label?: string } | null;
  items: JobItem[];
  fetched_at: number | null;
  took_seconds: number | null;
  running: boolean;
  running_for: number;
  error: string;
  next_auto_refresh: number | null;
  refused?: string[];
  refresh_minutes: number;
}
export interface JobSummary { name: string; title: string; problem: string }
export const fetchJobs = () => request<{ jobs: JobSummary[]; config_dir: string }>("/api/control/jobs");
export const fetchJob = (name: string) => request<JobView>(`/api/control/jobs/${name}`);
export const resetJob = (name: string) => request<{ name: string }>(`/api/control/jobs/${name}`, { method: "DELETE" });
export const refreshJob = (name: string) => post<JobView & { started: boolean }>(`/api/control/jobs/${name}/refresh`);

// ---- settings: where the pickers read global skills, agents and prompts ----
export interface CatalogHome {
  path: string; // what was typed ("" = the default)
  default: string;
  problem: string;
  found: { agents: number; prompts: number; skills: number };
}
export interface AppSettings { catalog_homes: Record<string, CatalogHome> }
export const fetchSettings = () => request<AppSettings>("/api/control/settings");
export const saveSettings = (catalog_homes: Record<string, string>) =>
  request<AppSettings>("/api/control/settings", { method: "PUT", body: JSON.stringify({ catalog_homes }) });

// ---- one-form job setup ----
export interface McpServerInfo { provider: string; name: string; kind: string; atlassian: boolean }
export const fetchJobSetup = () =>
  request<{ servers: McpServerInfo[]; has_job: boolean; suggested: McpServerInfo | null }>("/api/control/jobs/setup");
export interface McpTool { name: string; description: string; read_only: boolean; allowed: boolean }
export interface ToolList { server: string; tools: McpTool[] }
export const fetchServerTools = (provider: string, server: string) => post<ToolList>("/api/control/jobs/tools", { provider, server });
export const fetchJobTools = (name: string) => post<ToolList>(`/api/control/jobs/${name}/tools`);
export const saveJobTools = (name: string, tools: string[]) =>
  request<{ name: string }>(`/api/control/jobs/${name}/allow`, { method: "PUT", body: JSON.stringify({ tools }) });
export const createJob = (body: { provider: string; server: string; model: string; site: string; tools?: string[] }) =>
  post<{ name: string }>("/api/control/jobs/setup", body);
