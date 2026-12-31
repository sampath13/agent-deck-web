import { describe, expect, it } from "vitest";
import type { Node, Subagent, ToolCall, Turn } from "./api";
import { clampSide, defaultSide } from "./sideSizing";
import { countTools, findCall, subagentState, taskPrompt } from "./subagents";

const call = (id: string, nested: Node[] = [], args: Record<string, unknown> = {}): ToolCall => ({
  id, name: "Agent", purpose: "", summary: "", arguments: args, result: null, result_truncated: 0, success: null, nested,
});
const node = (...tool_calls: ToolCall[]): Node => ({
  content: "", reasoning: "", reasoning_hidden: false, model: "m", tool_calls, agent_id: null, timestamp: "",
});
const turn = (...nodes: Node[]): Turn => ({ user: "q", timestamp: "", nodes });

describe("subagent helpers", () => {
  const deep = call("deep", [node(call("bash"))]);
  const outer = call("outer", [node(deep), node()], { prompt: "  Find the files  ", description: "short" });
  const turns = [turn(node(call("plain")), node(outer))];

  it("finds a launching tool call at any depth", () => {
    expect(findCall(turns, "outer")).toBe(outer);
    expect(findCall(turns, "deep")).toBe(deep);
    expect(findCall(turns, "nope")).toBeNull();
  });
  it("describes the task by prompt, then description, then a fallback", () => {
    expect(taskPrompt(outer)).toBe("Find the files");
    expect(taskPrompt(call("x", [], { description: "Dig deeper" }))).toBe("Dig deeper");
    expect(taskPrompt(call("y"))).toBe("(no task text recorded)");
  });
  it("counts tool calls inside a subagent, including nested subagents", () => {
    expect(countTools(outer)).toBe(2); // deep + the bash call inside it
  });
});

describe("side panel width", () => {
  it("dragging never goes below 260 px or above 85% of the window", () => {
    expect(clampSide(100, 1400)).toBe(260);
    expect(clampSide(5000, 1000)).toBe(850);
    expect(clampSide(500, 1400)).toBe(500);
    expect(clampSide(500, 200)).toBe(260); // a tiny window
  });
  it("the default is 46% of the thread area, between 340 and 720", () => {
    expect(defaultSide(1000)).toBe(460);
    expect(defaultSide(500)).toBe(340);
    expect(defaultSide(3000)).toBe(720);
  });
});

describe("subagent live state", () => {
  const now = Date.parse("2025-01-01T12:00:00Z");
  const sub = (over: Partial<Subagent> = {}): Subagent => ({
    id: "a", name: "x", model: "m", tool_call_id: "t", total_tokens: 0, total_tool_calls: 0, duration_ms: 0,
    done: false, last_activity: "2025-01-01T11:59:30Z", ...over,
  });
  it("a running agent that wrote recently is working (the green glowing dot)", () => {
    expect(subagentState(sub(), true, now)).toBe("working");
  });
  it("a running agent that has gone quiet is live (hollow green ring), not idle", () => {
    expect(subagentState(sub({ last_activity: "2025-01-01T11:50:00Z" }), true, now)).toBe("live");
    expect(subagentState(sub({ last_activity: "" }), true, now)).toBe("live");
  });
  it("a finished agent is idle, however recently it wrote", () => {
    expect(subagentState(sub({ done: true }), true, now)).toBe("idle");
  });
  it("nothing is running when the parent session is not live", () => {
    expect(subagentState(sub(), false, now)).toBe("idle");
    expect(subagentState(undefined, false, now)).toBe("idle");
  });
  it("an unknown subagent under a live parent is live, not idle", () => {
    expect(subagentState(undefined, true, now)).toBe("live");
  });
  it("the window is 90 seconds", () => {
    expect(subagentState(sub({ last_activity: "2025-01-01T11:58:30Z" }), true, now)).toBe("working");
    expect(subagentState(sub({ last_activity: "2025-01-01T11:58:29Z" }), true, now)).toBe("live");
  });
});
