// Search inside one session: the main thread and every subagent, including collapsed content. It
// works on the data, not the page, so text that is not rendered yet is found too.
import type { Node, Subagent, ToolCall, Turn } from "./api";
import { subagentsByCall, taskPrompt } from "./subagents";

export interface Match {
  target: object; // the Turn, Node or ToolCall to mark and scroll to
  reveal: object[]; // what must be expanded to see it
  launcher: string; // the subagent entry holding it ("" = the main thread)
  where: string; // shown beside the counter
}

const has = (q: string, ...texts: (string | null | undefined)[]) => texts.some((t) => !!t && t.toLowerCase().includes(q));
const toolTexts = (c: ToolCall) => [c.name, c.purpose, c.summary, JSON.stringify(c.arguments, null, 2), c.result];

// Matches in reading order. One match per block, however often the text occurs in it.
export function findMatches(turns: Turn[], subagents: Subagent[], query: string): Match[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  const subs = subagentsByCall(subagents);
  const out: Match[] = [];

  const walk = (node: Node, launcher: string, label: string) => {
    const inReasoning = has(q, node.reasoning);
    if (inReasoning || has(q, node.content)) {
      out.push({ target: node, reveal: inReasoning ? [node] : [], launcher, where: `${label} · ${inReasoning ? "reasoning" : "reply"}` });
    }
    for (const call of node.tool_calls) {
      if (call.nested.length === 0) {
        if (has(q, ...toolTexts(call))) out.push({ target: call, reveal: [call], launcher, where: `${label} · ${call.name}` });
        continue;
      }
      // A subagent: its task and result live in its side-panel entry, then everything it did.
      const name = subs[call.id]?.name || "subagent";
      if (has(q, name, taskPrompt(call), call.result)) out.push({ target: call, reveal: [], launcher: call.id, where: `Subagent ${name} · task or result` });
      call.nested.forEach((n) => walk(n, call.id, `Subagent ${name}`));
    }
  };

  turns.forEach((turn, i) => {
    if (has(q, turn.user)) out.push({ target: turn, reveal: [], launcher: "", where: `Turn ${i + 1} · your message` });
    turn.nodes.forEach((n) => walk(n, "", `Turn ${i + 1}`));
  });
  return out;
}

// Previous/next wrap around at both ends.
export const step = (index: number, delta: number, total: number) => (total ? (index + delta + total) % total : 0);
