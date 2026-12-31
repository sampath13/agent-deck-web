import type { McpServerInfo } from "./api";

export const serverKey = (s: McpServerInfo) => `${s.provider}:${s.name}`;

// The server to preselect: the detected Atlassian one, else the first.
export function defaultServer(servers: McpServerInfo[]): McpServerInfo | null {
  return servers.find((s) => s.atlassian) ?? servers[0] ?? null;
}

// A job only reads and summarises, so a small fast model is enough. Suggest one if the list has it.
const CHEAP = /haiku|mini|flash|small|lite|nano/i;
export function suggestModel(models: { id: string }[]): string {
  return models.find((m) => CHEAP.test(m.id))?.id ?? "";
}

// What the person typed for the site, as the server will read it. "" is allowed (no links).
export function siteProblem(site: string): string {
  const s = site.trim().replace(/^https?:\/\//i, "").replace(/\/$/, "");
  return s === "" || /^[A-Za-z0-9.-]{3,100}$/.test(s) ? "" : "Use a name like yourcompany.atlassian.net.";
}
