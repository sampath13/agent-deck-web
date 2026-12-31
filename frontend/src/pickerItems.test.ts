import { describe, expect, it } from "vitest";
import { applyPick, filterItems, insertion } from "./pickerItems";

const prompt = { name: "fix", description: "Fix the bug", body: "  Please fix it.\n" };

describe("picker items", () => {
  it("filters by name or description, ignoring case", () => {
    const items = [prompt, { name: "ship", description: "Release notes" }];
    expect(filterItems(items, "BUG").map((i) => i.name)).toEqual(["fix"]);
    expect(filterItems(items, "ship").map((i) => i.name)).toEqual(["ship"]);
    expect(filterItems(items, "  ")).toHaveLength(2);
  });
  it("a prompt inserts its body, a skill its command, an agent a request", () => {
    expect(insertion("prompts", prompt)).toBe("Please fix it.");
    expect(insertion("prompts", { name: "empty" })).toBe("empty");
    expect(insertion("skills", { name: "pdf", command: "/pdf" })).toBe("/pdf ");
    expect(insertion("skills", { name: "pdf" })).toBe("/pdf ");
    expect(insertion("agents", { name: "reviewer" })).toBe("Use the reviewer agent: ");
  });
  it("keeps what was already typed, on its own line", () => {
    expect(applyPick("", "skills", { name: "pdf" })).toBe("/pdf ");
    expect(applyPick("hello  \n", "agents", { name: "r" })).toBe("hello\nUse the r agent: ");
  });
});
