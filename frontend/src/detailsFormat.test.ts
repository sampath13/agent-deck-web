import { describe, expect, it } from "vitest";
import type { ExternalCall, FileChange } from "./api";
import { fmtDuration, groupByServer, shortPath, splitFiles, topTools } from "./detailsFormat";

const ext = (server: string, tool: string): ExternalCall => ({ server, tool, summary: "", has_result: true });

describe("details formatting", () => {
  it("formats durations", () => {
    expect(fmtDuration(null)).toBe("unknown");
    expect(fmtDuration(42)).toBe("42 s");
    expect(fmtDuration(5400)).toBe("1 h 30 min");
    expect(fmtDuration(45 * 60)).toBe("45 min");
    expect(fmtDuration(3 * 3600 + 120)).toBe("3 h 2 min");
    expect(fmtDuration(3 * 86400 + 5 * 3600)).toBe("3 d 5 h");
  });
  it("groups external writes by system, busiest first", () => {
    const groups = groupByServer([ext("jira", "a"), ext("wiki", "b"), ext("jira", "c")]);
    expect(groups.map((g) => [g.server, g.calls.length])).toEqual([["jira", 2], ["wiki", 1]]);
  });
  it("splits files into created and modified", () => {
    const f = (path: string, action: FileChange["action"]): FileChange => ({ path, action, count: 1, tools: [] });
    const { created, modified } = splitFiles([f("a", "created"), f("b", "modified"), f("c", "modified")]);
    expect([created.length, modified.length]).toEqual([1, 2]);
  });
  it("shortens paths and ranks tools", () => {
    expect(shortPath("/a/b/c/d.py")).toBe("c/d.py");
    expect(shortPath("/")).toBe("/");
    expect(topTools({ Read: 2, Bash: 9, Edit: 2 }, 2)).toEqual([["Bash", 9], ["Edit", 2]]);
  });
});
