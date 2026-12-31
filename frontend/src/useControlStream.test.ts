import { describe, expect, it } from "vitest";
import type { PermissionCard } from "./api";
import { reduce } from "./useControlStream";

const base = { working: false, mode: "manual", auto: 0, pending: [] as PermissionCard[], released: false, error: "" };
const card: PermissionCard = {
  id: "r1", kind: "shell", command: "git push", intention: "", tool_call_id: "t",
  session_option: null, protected: true, sandbox_bypass: false, detail: "",
};

describe("control stream reducer", () => {
  it("adds and resolves cards", () => {
    const s1 = reduce(base, { type: "permission.request", ...card });
    expect(s1.pending).toHaveLength(1);
    expect(reduce(s1, { type: "permission.resolved", id: "r1" }).pending).toHaveLength(0);
  });
  it("does not duplicate a card delivered twice", () => {
    const s1 = reduce(base, { type: "permission.request", ...card });
    expect(reduce(s1, { type: "permission.request", ...card }).pending).toHaveLength(1);
  });
  it("tracks working, mode and release", () => {
    expect(reduce(base, { type: "event", event: "x", working: true }).working).toBe(true);
    expect(reduce({ ...base, auto: 3 }, { type: "permission.mode", mode: "allow-all" })).toMatchObject({ mode: "allow-all", auto: 0 });
    const gone = reduce({ ...base, pending: [card] }, { type: "released", reason: "x" });
    expect(gone).toMatchObject({ released: true, pending: [], working: false });
  });
  it("keeps a failure reason until the next message starts", () => {
    const failed = reduce(base, { type: "event", event: "turn.error", working: false, error: "login expired" });
    expect(failed.error).toBe("login expired");
    expect(reduce(failed, { type: "event", event: "AssistantMessage", working: true }).error).toBe("login expired");
    expect(reduce(failed, { type: "event", event: "ui.sent", working: true }).error).toBe("");
    expect(reduce(base, { type: "snapshot", working: false, mode: "manual", auto: 0, error: "x", pending: [] }).error).toBe("x");
  });
});
