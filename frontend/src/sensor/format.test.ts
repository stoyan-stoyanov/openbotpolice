import { describe, expect, it } from "vitest";
import { cost } from "./format";

describe("costs", () => {
  it("never shows a review without a price as free", () => {
    expect(cost({ value: null, known: 0 }, 3).value).toBe("No price");
    expect(cost({ value: 0.25, known: 1 }, 3)).toEqual({
      value: "$0.25",
      detail: "Priced for 1 of 3 reviews",
    });
  });
});
