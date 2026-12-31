// What each card puts on the clipboard. Pure functions, so they are easy to test.
import type { Node, ToolCall } from "./api";

export function toolText(call: ToolCall): string {
  const label = call.purpose || call.summary;
  const parts = [label ? `${call.name}: ${label}` : call.name, `Arguments:\n${JSON.stringify(call.arguments, null, 2)}`];
  if (call.result !== null) parts.push(`Result:\n${call.result}`);
  return parts.join("\n\n");
}

// An agent reply copies what it said; a reply that only made tool calls copies those instead.
export function nodeText(node: Node): string {
  const said = node.content.trim();
  return said || node.tool_calls.map(toolText).join("\n\n");
}
