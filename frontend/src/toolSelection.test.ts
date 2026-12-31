import { describe, expect, it } from "vitest";
import { initialTicks, writingTools } from "./toolSelection";

const tool = (name: string, read_only: boolean, allowed = false) => ({ name, description: "", read_only, allowed });
const TOOLS = [tool("getA", true, true), tool("getB", true), tool("createC", false, true)];

describe("tool selection", () => {
  it("ticks every read-only tool for a new job", () => {
    expect(initialTicks(TOOLS, false)).toEqual(["getA", "getB"]);
  });
  it("on a re-check keeps only what is allowed and read-only", () => {
    expect(initialTicks(TOOLS, true)).toEqual(["getA"]);
  });
  it("names ticked tools that can change things", () => {
    expect(writingTools(TOOLS, ["getA", "createC"])).toEqual(["createC"]);
  });
});
