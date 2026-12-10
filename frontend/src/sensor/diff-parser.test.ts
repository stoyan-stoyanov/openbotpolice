import { describe, expect, it } from "vitest";
import { parseDiff } from "./diff-parser";

describe("diffs", () => {
  it("number lines from hunk headers, and show Codex patches without them", () => {
    expect(parseDiff("@@ -3,1 +3,1 @@\n-a\n+b").map((line) => [line.kind, line.before, line.after])).toEqual([
      ["hunk", null, null],
      ["delete", 3, null],
      ["add", null, 3],
    ]);
    expect(
      parseDiff("@@ def main():\n-    run(debug=False)\n+    run(debug=True)").map((line) => line.kind),
    ).toEqual(["hunk", "delete", "add"]);
  });
});
