// Pure helpers for the session Details panel.
import type { ExternalCall, FileChange } from "./api";

export function fmtDuration(seconds: number | null): string {
  if (seconds === null) return "unknown";
  if (seconds < 60) return `${seconds} s`;
  const mins = Math.floor(seconds / 60);
  if (mins < 60) return `${mins} min`;
  const hours = Math.floor(mins / 60);
  if (hours < 48) return `${hours} h ${mins % 60} min`;
  return `${Math.floor(hours / 24)} d ${hours % 24} h`;
}

export const fmtNumber = (n: number) => n.toLocaleString("en-US");

// External writes grouped by the system they went to, busiest first.
export function groupByServer(calls: ExternalCall[]): { server: string; calls: ExternalCall[] }[] {
  const groups = new Map<string, ExternalCall[]>();
  for (const c of calls) groups.set(c.server, [...(groups.get(c.server) ?? []), c]);
  return [...groups].map(([server, list]) => ({ server, calls: list })).sort((a, b) => b.calls.length - a.calls.length || a.server.localeCompare(b.server));
}

export function splitFiles(files: FileChange[]): { created: FileChange[]; modified: FileChange[] } {
  return { created: files.filter((f) => f.action === "created"), modified: files.filter((f) => f.action === "modified") };
}

// The last two path parts, for a compact label: "/a/b/c/d.py" -> "c/d.py".
export function shortPath(path: string): string {
  const parts = path.split("/").filter(Boolean);
  return parts.slice(-2).join("/") || path;
}

// Tools by use, most used first (the API already sorts, but a client must not rely on object order).
export const topTools = (tools: Record<string, number>, limit = 12) =>
  Object.entries(tools).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, limit);
