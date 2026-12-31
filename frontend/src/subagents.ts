// Pure helpers for subagent calls (kept out of the components so they can be unit-tested).
import type { Node, Subagent, ToolCall, Turn } from "./api";

function walkCalls(turns: Turn[], visit: (call: ToolCall) => boolean | void): void {
  const walk = (n: Node): boolean => {
    for (const c of n.tool_calls) {
      if (visit(c) === true || c.nested.some(walk)) return true;
    }
    return false;
  };
  turns.some((t) => t.nodes.some(walk));
}

// The tool call that launched a subagent, found by id at any depth.
export function findCall(turns: Turn[], id: string): ToolCall | null {
  let found: ToolCall | null = null;
  walkCalls(turns, (c) => {
    if (c.id === id) { found = c; return true; }
  });
  return found;
}

const text = (v: unknown) => (typeof v === "string" ? v.trim() : "");

// What the parent asked the subagent to do: its prompt, else its description.
export function taskPrompt(call: ToolCall): string {
  return text(call.arguments.prompt) || text(call.arguments.description) || call.purpose || call.summary || "(no task text recorded)";
}

// Tool calls made inside a subagent, including any subagents it launched in turn.
export const countTools = (call: ToolCall): number =>
  call.nested.reduce((sum, n) => sum + n.tool_calls.reduce((s, c) => s + 1 + countTools(c), 0), 0);

// Subagent info by the tool call that launched it.
export const subagentsByCall = (list: Subagent[]): Record<string, Subagent> =>
  Object.fromEntries(list.map((s) => [s.tool_call_id || s.id, s]));

// Every tool call that launched a subagent with recorded replies, in the order they happened.
export function subagentCalls(turns: Turn[]): ToolCall[] {
  const calls: ToolCall[] = [];
  walkCalls(turns, (c) => { if (c.nested.length) calls.push(c); });
  return calls;
}

// A subagent counts as "working" if it wrote something this recently. Agents pause for long tool calls,
// so this is generous.
export const WORKING_WINDOW_MS = 90_000;

// idle = finished (or its parent closed), live = running but quiet, working = running and active.
export function subagentState(sub: Subagent | undefined, parentLive: boolean, now: number): "idle" | "live" | "working" {
  if (!parentLive || sub?.done) return "idle";
  const last = sub?.last_activity ? Date.parse(sub.last_activity) : NaN;
  return !Number.isNaN(last) && now - last <= WORKING_WINDOW_MS ? "working" : "live";
}
