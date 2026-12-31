import { afterEach, describe, expect, it, vi } from "vitest";
import type { Node, ToolCall } from "./api";
import { copyToClipboard } from "./CopyButton";
import { nodeText, toolText } from "./copyText";

const call = (extra: Partial<ToolCall> = {}): ToolCall => ({
  id: "t1", name: "Bash", purpose: "List the folder", summary: "", arguments: { command: "ls" },
  result: "a.txt\nb.txt", result_truncated: 0, success: true, nested: [], ...extra,
});
const node = (extra: Partial<Node> = {}): Node => ({
  content: "Looking now.", reasoning: "", reasoning_hidden: false, model: "m", tool_calls: [], agent_id: null, timestamp: "", ...extra,
});

describe("card text", () => {
  it("a tool card copies its name, arguments and result", () => {
    const text = toolText(call());
    expect(text).toContain("Bash: List the folder");
    expect(text).toContain('"command": "ls"');
    expect(text).toContain("Result:\na.txt\nb.txt");
  });
  it("omits the result section while a tool is still running", () => {
    expect(toolText(call({ result: null }))).not.toContain("Result:");
  });
  it("a reply copies what the agent said", () => {
    expect(nodeText(node({ tool_calls: [call()] }))).toBe("Looking now.");
  });
  it("a reply with only tool calls copies the calls", () => {
    expect(nodeText(node({ content: "  ", tool_calls: [call()] }))).toContain("Bash: List the folder");
  });
});

describe("copyToClipboard", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("uses the clipboard API", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    expect(await copyToClipboard("hello")).toBe(true);
    expect(writeText).toHaveBeenCalledWith("hello");
  });

  it("reports failure instead of throwing when nothing works", async () => {
    vi.stubGlobal("navigator", { clipboard: { writeText: vi.fn().mockRejectedValue(new Error("denied")) } });
    expect(await copyToClipboard("hello")).toBe(false); // no DOM here, so the fallback fails too
  });
});
