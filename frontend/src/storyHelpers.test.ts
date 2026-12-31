import { describe, expect, it } from "vitest";
import type { JobItem } from "./api";
import { applyFilters, chooseJob, filterOptions, firstMessage, matchesText, relativeTime, renderTemplate, sessionName } from "./storyHelpers";

const it1 = (key: string, extra: Record<string, unknown> = {}): JobItem => ({ key, group: "todo", title: `T ${key}`, ...extra });

describe("templates", () => {
  it("fills known names and leaves unknown ones", () => {
    expect(renderTemplate("{{a}} {{b}}", { a: 1 })).toBe("1 {{b}}");
  });
  it("builds the first message and session name", () => {
    const items = [it1("A-1", { status: "Open" }), it1("A-2"), it1("A-3"), it1("A-4")];
    const msg = firstMessage("{{instruction}}\n\nItems:\n{{stories}}", "- {{key}}: {{title}}", "Do it", items.slice(0, 2));
    expect(msg).toBe("Do it\n\nItems:\n- A-1: T A-1\n- A-2: T A-2");
    expect(sessionName(items)).toBe("Stories: A-1, A-2, A-3 +1");
    expect(sessionName(items.slice(0, 2))).toBe("Stories: A-1, A-2");
  });
});

describe("filters", () => {
  const items = [it1("A", { v: "9" }), it1("B", { v: "10" }), it1("C", { v: "10" }), it1("D", { v: "" })];
  it("chip options sort by count; select options sort numerically descending", () => {
    expect(filterOptions(items, { field: "v", label: "V" }).map((o) => o.value)).toEqual(["10", "9"]);
    expect(filterOptions(items, { field: "v", label: "V", kind: "select" }).map((o) => o.value)).toEqual(["9", "10", ""].sort((a, b) => b.localeCompare(a, undefined, { numeric: true })));
  });
  it("applies selections", () => {
    expect(applyFilters(items, { v: ["10"] }).map((i) => i.key)).toEqual(["B", "C"]);
    expect(applyFilters(items, { v: [] })).toHaveLength(4);
  });
  it("text search covers column fields", () => {
    expect(matchesText(it1("A-1"), [{ field: "key", label: "Key" }], "a-1")).toBe(true);
    expect(matchesText(it1("A-1"), [{ field: "key", label: "Key" }], "zzz")).toBe(false);
  });
});

describe("relativeTime", () => {
  const now = Date.parse("2025-01-02T12:00:00Z");
  it("formats ages", () => {
    expect(relativeTime("2025-01-02T11:59:50Z", now)).toBe("just now");
    expect(relativeTime("2025-01-02T11:30:00Z", now)).toBe("30 min ago");
    expect(relativeTime("2025-01-02T07:00:00Z", now)).toBe("5 h ago");
    expect(relativeTime("2024-12-30T12:00:00Z", now)).toBe("3 d ago");
    expect(relativeTime("not a date", now)).toBe("not a date");
  });
});

describe("chooseJob", () => {
  const ok = (name: string) => ({ name, problem: "" });
  it("prefers the saved choice, then work-items, then the first usable job", () => {
    expect(chooseJob([ok("a"), ok("work-items"), ok("b")], "b")).toBe("b");
    expect(chooseJob([ok("a"), ok("work-items")], "gone")).toBe("work-items");
    expect(chooseJob([ok("a"), ok("b")], "")).toBe("a");
  });
  it("never picks a broken job, and returns nothing when there is none", () => {
    expect(chooseJob([{ name: "x", problem: "bad json" }, ok("y")], "x")).toBe("y");
    expect(chooseJob([], "")).toBe("");
    expect(chooseJob([{ name: "x", problem: "bad" }], "")).toBe("");
  });
});
