import { describe, expect, it } from "vitest";
import type { ReleaseNotice } from "./api";
import { noticeText } from "./releaseNotice";

const n = (over: Partial<ReleaseNotice> = {}): ReleaseNotice => ({ kind: "opened-elsewhere", holder: "terminal ttys001 · pid 7", cancelled: true, at: "2025-01-01T10:00:00Z", ...over });

describe("noticeText", () => {
  it("says the running turn was cancelled", () => {
    const t = noticeText(n());
    expect(t).toContain("A terminal opened this session");
    expect(t).toContain("terminal ttys001 · pid 7");
    expect(t).toContain("was cancelled");
  });
  it("says nothing was lost when idle", () => {
    expect(noticeText(n({ cancelled: false }))).toContain("nothing was cancelled");
  });
  it("copes with no holder and a bad time", () => {
    const t = noticeText(n({ holder: "", at: "nope" }));
    expect(t).toBe("A terminal opened this session, so the web let go of it. The turn that was running here was cancelled, and any approval cards were dismissed.");
  });
});
