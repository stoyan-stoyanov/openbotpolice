import { describe, expect, it } from "vitest";
import { finding } from "@/test/fixture";
import { DEFAULTS, filtered, kept } from "./filters";

const now = Date.UTC(2026, 10, 29, 18);
const ago = (hours: number) => new Date(now - hours * 3_600_000).toISOString();

describe("a session page's filters", () => {
  it("keep a category and how recent", () => {
    const old = finding("old", "a", "old", { created_at: ago(24 * 3), category: "weakened_check" });
    const recent = finding("new", "a", "new", { created_at: ago(1) });
    const ids = (filters: typeof DEFAULTS) =>
      [old, recent].filter((item) => kept(item, filters, now)).map((item) => item.id);
    expect(ids(DEFAULTS)).toEqual(["old", "new"]);
    expect(ids({ ...DEFAULTS, days: 1 })).toEqual(["new"]);
    expect(ids({ ...DEFAULTS, category: "weakened_check" })).toEqual(["old"]);
  });

  it("know when anything is filtered, so they can offer to clear it", () => {
    expect(filtered(DEFAULTS)).toBe(false);
    expect(filtered({ ...DEFAULTS, days: 7 })).toBe(true);
  });
});
