import { describe, expect, it } from "vitest";
import { project } from "@/test/fixture";
import { byRepository } from "./repositories";

describe("Settings › Sources", () => {
  it("shows a row per repository, and the temporary folders together at the end", () => {
    const groups = byRepository([
      project("/tmp/si/runs/a/repo", "/tmp/si/runs/a/repo", { temporary: true, watched: false }),
      project("/w/webapp/.claude/worktrees/x", "/w/webapp"),
      project("/w/agentcouch", "/w/agentcouch"),
      project("/h/.codex/worktrees/0522/agentcouch", "/w/agentcouch", { watched: false }),
      project("/tmp/si/runs/b/repo", "/tmp/si/runs/b/repo", { temporary: true, watched: false }),
    ]);
    // A repository with some folders on shows as on, and says how many: off turns them all off.
    expect(groups.map((group) => [group.name, group.folders.length, group.watched, group.partly])).toEqual([
      ["agentcouch", 2, true, true],
      ["webapp", 1, true, false],
      ["Temporary folders", 2, false, false],
    ]);
  });
});
