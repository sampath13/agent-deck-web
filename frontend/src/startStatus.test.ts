import { describe, expect, it } from "vitest";
import type { HeldSession } from "./api";
import { startView, startingLabel } from "./startStatus";

const held = (over: Partial<HeldSession>): HeldSession => ({
  id: "i", provider: "claude", working: false, pending: 0, cwd: "/w", mode: "manual", name: "", state: "ready", error: "", starting_for: 0, ...over,
});

describe("startView", () => {
  it("is none when the server does not hold the session", () => {
    expect(startView(undefined, 0, 0)).toEqual({ kind: "none" });
  });
  it("counts seconds while starting, including time since the last poll", () => {
    expect(startView(held({ state: "starting", starting_for: 4.6 }), 3000, 0)).toEqual({ kind: "starting", seconds: 7 });
    expect(startingLabel(7)).toBe("Starting… 7 s");
  });
  it("gives the failure reason, or an honest fallback that points at the log", () => {
    expect(startView(held({ state: "failed", error: "CLINotFoundError: Claude Code not found" }), 0, 0))
      .toEqual({ kind: "failed", reason: "CLINotFoundError: Claude Code not found" });
    const none = startView(held({ state: "failed", error: "  " }), 0, 0);
    expect(none.kind === "failed" && none.reason).toContain("server log");
  });
  it("is ready once started", () => {
    expect(startView(held({}), 0, 0)).toEqual({ kind: "ready" });
  });
});
