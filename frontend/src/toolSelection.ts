import type { McpTool } from "./api";

// A new job starts with every read-only tool. A re-check keeps what the job has, but never
// re-ticks a tool that can change things: that takes a deliberate click.
export function initialTicks(tools: McpTool[], recheck: boolean): string[] {
  return tools.filter((t) => t.read_only && (!recheck || t.allowed)).map((t) => t.name);
}

export function writingTools(tools: McpTool[], ticked: string[]): string[] {
  return tools.filter((t) => !t.read_only && ticked.includes(t.name)).map((t) => t.name);
}
