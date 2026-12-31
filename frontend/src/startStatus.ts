import type { HeldSession } from "./api";

// What the person should see about a session this server holds. Pure, so it is easy to test.
export type StartView =
  | { kind: "none" } // not held here (or not known yet)
  | { kind: "starting"; seconds: number }
  | { kind: "failed"; reason: string }
  | { kind: "ready" };

const FALLBACK_REASON = "The agent did not start, and gave no reason. Check the server log (logs/server.log).";

export function startView(held: HeldSession | undefined, now: number, seenAt: number): StartView {
  if (!held) return { kind: "none" };
  if (held.state === "failed") return { kind: "failed", reason: held.error.trim() || FALLBACK_REASON };
  if (held.state === "starting") {
    // The server's own count is only as fresh as the last poll; add the time since we read it.
    return { kind: "starting", seconds: Math.max(0, Math.floor(held.starting_for + (now - seenAt) / 1000)) };
  }
  return { kind: "ready" };
}

export const startingLabel = (seconds: number) => `Starting… ${seconds} s`;
