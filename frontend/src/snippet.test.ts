import { describe, expect, it } from "vitest";
import { snippetToHtml } from "./snippet";

describe("snippetToHtml", () => {
  it("turns markers into mark tags", () => {
    expect(snippetToHtml("a [[b]] c")).toBe("a <mark>b</mark> c");
  });
  it("escapes html from session text", () => {
    expect(snippetToHtml("<img src=x onerror=alert(1)> [[hit]]")).toBe(
      "&lt;img src=x onerror=alert(1)&gt; <mark>hit</mark>",
    );
  });
});
