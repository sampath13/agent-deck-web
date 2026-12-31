import { describe, expect, it } from "vitest";
import type { Node, Subagent, ToolCall, Turn } from "./api";
import { findMatches, step } from "./findMatches";

const call = (id: string, over: Partial<ToolCall> = {}): ToolCall => ({
  id, name: "Bash", purpose: "", summary: "", arguments: {}, result: null, result_truncated: 0, success: null, nested: [], ...over,
});
const node = (content = "", tool_calls: ToolCall[] = [], reasoning = ""): Node => ({
  content, reasoning, reasoning_hidden: false, model: "m", tool_calls, agent_id: null, timestamp: "",
});
const sub = (tool_call_id: string, name: string): Subagent => ({
  id: tool_call_id, name, model: "m", tool_call_id, total_tokens: 0, total_tool_calls: 0, duration_ms: 0, done: true, last_activity: "",
});

const inner = call("inner", { name: "Agent", arguments: { prompt: "dig into zebra" }, nested: [node("zebra found deep down")] });
const outer = call("outer", { name: "Agent", arguments: { prompt: "look around" }, nested: [node("", [inner])] });
const ls = call("ls", { arguments: { command: "ls zoo" }, result: "Zebra.txt" });
const reply = node("The Zebra is here", [ls, outer]);
const quiet = node("nothing", [], "thinking about a zebra");
const turns: Turn[] = [{ user: "where is the zebra?", timestamp: "", nodes: [reply, quiet] }];
const subs = [sub("outer", "explorer"), sub("inner", "digger")];

describe("search within a session", () => {
  const found = findMatches(turns, subs, "ZEBRA");

  it("finds prompt, reply, tool result, subagents at any depth and reasoning, in reading order", () => {
    expect(found.map((m) => m.where)).toEqual([
      "Turn 1 · your message",
      "Turn 1 · reply",
      "Turn 1 · Bash",
      "Subagent digger · task or result",
      "Subagent digger · reply",
      "Turn 1 · reasoning",
    ]);
  });
  it("says what to open: the tool body, the reasoning, and which side-panel entry", () => {
    expect(found[2].reveal).toEqual([ls]);
    expect(found[5].reveal).toEqual([quiet]);
    expect(found.map((m) => m.launcher)).toEqual(["", "", "", "inner", "inner", ""]);
    expect(found[3].target).toBe(inner);
  });
  it("matches part of a word, and arguments as well as results", () => {
    expect(findMatches(turns, subs, "ebr").length).toBe(6);
    expect(findMatches(turns, subs, "ls zoo").map((m) => m.target)).toEqual([ls]);
  });
  it("finds a subagent by name, and nothing for a blank or absent query", () => {
    expect(findMatches(turns, subs, "explorer").map((m) => m.launcher)).toEqual(["outer"]);
    expect(findMatches(turns, subs, "   ")).toEqual([]);
    expect(findMatches(turns, subs, "giraffe")).toEqual([]);
  });
  it("previous and next wrap around", () => {
    expect(step(0, -1, 3)).toBe(2);
    expect(step(2, 1, 3)).toBe(0);
    expect(step(0, 1, 0)).toBe(0);
  });
});
