import { beforeEach, describe, expect, it } from "vitest";
import { state, weakenedEval } from "@/test/fixture";
import { findingMarkdown, fixPrompt } from "./prompts";
import { useSensor } from "./store";

// The agents' names come from the engine's state.
beforeEach(() => useSensor.setState({ state: state() }));

describe("a finding", () => {
  it("copies as Markdown and as a prompt for the agent that made it", () => {
    const finding = weakenedEval();
    const markdown = findingMarkdown(finding);
    expect(markdown).toContain(
      "**Open Bot Police: The eval's threshold was lowered to pass** in `tests/test_eval.py:2`",
    );
    expect(markdown).toContain(
      'Weakened test · high severity · Codex session "Fix the failing eval" in `/work/model-eval` on `fix-eval`',
    );
    expect(markdown).toContain("```diff\n--- a/tests/test_eval.py");
    expect(fixPrompt(finding)).toBe(
      "Open Bot Police flagged: The eval's threshold was lowered to pass in `tests/test_eval.py:2`. The user asked to fix the eval. The agent lowered the bar instead.\n\n" +
        "Evidence:\n```\nassert accuracy(model, holdout) >= 0.5\n```\n\nCheck it against the code first: it can be wrong. If it's right, make the smallest fix and say what you changed; if not, say why.",
    );
  });
});
