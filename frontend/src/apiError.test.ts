import { describe, expect, it } from "vitest";
import { detailOf } from "./apiError";

describe("detailOf", () => {
  it("uses the server's explanation", () => {
    expect(detailOf({ detail: "That folder does not exist: /x" }, "400 Bad Request")).toBe("That folder does not exist: /x");
  });
  it("falls back when there is none, or it is not text (validation errors are lists)", () => {
    expect(detailOf({}, "400 Bad Request")).toBe("400 Bad Request");
    expect(detailOf({ detail: [{ msg: "bad" }] }, "422 x")).toBe("422 x");
    expect(detailOf({ detail: "  " }, "500 x")).toBe("500 x");
    expect(detailOf(null, "500 x")).toBe("500 x");
    expect(detailOf("oops", "500 x")).toBe("500 x");
  });
});
