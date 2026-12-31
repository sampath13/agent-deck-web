import { describe, expect, it } from "vitest";
import type { McpServerInfo } from "./api";
import { defaultServer, serverKey, siteProblem, suggestModel } from "./setupHelpers";

const s = (name: string, atlassian = false, provider = "claude"): McpServerInfo => ({ provider, name, kind: "url", atlassian });

describe("job setup helpers", () => {
  it("preselects the Atlassian server, else the first, else nothing", () => {
    expect(defaultServer([s("db"), s("atl", true)])?.name).toBe("atl");
    expect(defaultServer([s("db"), s("other")])?.name).toBe("db");
    expect(defaultServer([])).toBeNull();
    expect(serverKey(s("atl", true, "copilot"))).toBe("copilot:atl");
  });
  it("suggests a small fast model when the list has one", () => {
    expect(suggestModel([{ id: "opus" }, { id: "haiku" }, { id: "sonnet" }])).toBe("haiku");
    expect(suggestModel([{ id: "gpt-5-mini" }])).toBe("gpt-5-mini");
    expect(suggestModel([{ id: "opus" }])).toBe("");
  });
  it("accepts a blank site or a host (with or without https), and explains anything else", () => {
    expect(siteProblem("")).toBe("");
    expect(siteProblem("https://acme.atlassian.net/")).toBe("");
    expect(siteProblem("acme.atlassian.net")).toBe("");
    expect(siteProblem("not a host!!")).toContain("yourcompany.atlassian.net");
  });
});
