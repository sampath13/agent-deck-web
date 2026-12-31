// Small display formatters shared by every screen.

export function relativeTime(iso: string, now = Date.now()): string {
  const ms = now - Date.parse(iso);
  if (Number.isNaN(ms)) return iso;
  const mins = Math.round(ms / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.round(mins / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.round(hours / 24)} d ago`;
}

// "1234567" -> "1.2M": token counts are easier to read short.
export function compactNumber(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`;
  return String(n);
}

export const shortId = (id: string) => id.slice(0, 8);

// The last folder of a path: "/work/app/project" -> "project".
export const folderName = (path: string) => path.split("/").filter(Boolean).pop() ?? path;

// How a provider id is shown as an author name.
export const providerLabel = (provider: string) =>
  provider === "claude" ? "Claude" : provider === "copilot" ? "Copilot" : provider;

// "03:04:05" in the reader's time zone; "" for a missing or unreadable time.
export function fmtClock(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString("en-GB", { hour12: false });
}

export function fmtStamp(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleString("en-GB", { hour12: false });
}

// The command that resumes a session in a terminal (what Release hands back).
export const resumeCommand = (provider: string, id: string) =>
  `${provider === "claude" ? "claude" : provider === "copilot" ? "copilot" : provider} --resume ${id}`;
