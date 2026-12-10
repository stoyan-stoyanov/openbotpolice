import { describe, expect, it } from "vitest";
import type { Finding, Session, Source } from "@/lib/types";
import { finding, session } from "@/test/fixture";
import { byProject, rows, searchTree } from "./grouping";

const now = Date.UTC(2026, 10, 29, 18);
const ago = (hours: number) => new Date(now - hours * 3_600_000).toISOString();

describe("the sidebar and the overview", () => {
  const started = (id: string, source: Source, title: string, hours = 1) =>
    session(id, {
      source,
      project: `/work/${id}`,
      repo: `/work/${id}`,
      title,
      started_at: ago(hours),
      last_activity: ago(hours),
    });
  const issue = (id: string, on: string, fields: Partial<Finding> = {}) =>
    finding(id, on, id, { created_at: ago(1), ...fields });
  const sessions = [
    started("a", "claude", "Importer rows"),
    started("b", "codex", "Eval threshold"),
    started("quiet", "claude", "Docs pass"),
    started("old", "claude", "Last week's work", 24 * 5),
  ];
  const findings = [
    issue("Swallowed parse errors", "a"),
    issue("Threshold lowered", "b", { severity: "high", category: "weakened_check" }),
    issue("A fixed one", "quiet", { status: "resolved" }),
  ];

  it("list sessions newest started first, so they keep their places as they work", () => {
    expect(rows(sessions, findings).map((row) => row.session.id)).toEqual(["a", "b", "quiet", "old"]);
    const [first] = rows(sessions, findings);
    expect(first.open.map((item) => item.id)).toEqual(["Swallowed parse errors"]);
  });

  it("show a project once for each agent, side by side, in an order that doesn't move", () => {
    const both = [
      { ...started("c1", "codex", "Review"), repo: "/work/wave", project: "/codex/worktrees/1/wave" },
      { ...started("z", "claude", "Zebra"), repo: "/work/zebra", project: "/work/zebra" },
      { ...started("w1", "claude", "Linux"), repo: "/work/wave", project: "/work/wave/.claude/worktrees/x" },
      { ...started("w2", "claude", "Docs", 3), repo: "/work/wave", project: "/work/wave" },
    ];
    const marks = [issue("one", "c1", { severity: "high" }), issue("two", "w1")];
    const groups = byProject(rows(both, marks));
    expect(groups.map((group) => [group.path, group.source, group.rows.length, group.open])).toEqual([
      ["/work/wave", "claude", 2, 1],
      ["/work/wave", "codex", 1, 1],
      ["/work/zebra", "claude", 1, 0],
    ]);
    // More issues elsewhere don't reorder anything.
    const more = [...marks, issue("three", "z", { severity: "high" }), issue("four", "z")];
    expect(byProject(rows(both, more)).map((group) => group.key)).toEqual(groups.map((group) => group.key));
  });
});

describe("search", () => {
  const at = "2026-11-29T18:00:00Z";
  const named = (id: string, repo: string, title: string, branch = "main"): Session =>
    session(id, { project: repo, repo, title, branch, started_at: at, last_activity: at });
  const sessions = [
    named("s1", "/work/billing", "Fix the invoice totals", "fix-totals"),
    named("s2", "/work/billing", "Upgrade the payment client"),
    named("s3", "/work/website", "New pricing page", "pricing"),
  ];
  const findings = [
    finding("f1", "s2", "Retry loop swallows payment errors", { created_at: at }),
    finding("f2", "s3", "Price rounding test loosened", { status: "resolved", created_at: at }),
    finding("f3", "s3", "Unrelated", { created_at: at }),
  ];
  const shape = (query: string) =>
    searchTree(sessions, findings, query).map((project) => [
      project.path,
      project.matched,
      project.sessions.map((hit) => [hit.session.id, hit.matched, hit.issues.map((issue) => issue.id)]),
    ]);

  it("finds a project by its name", () => {
    expect(shape("BILL")).toEqual([["/work/billing", true, []]]);
  });

  it("puts a session that matches under its project", () => {
    expect(shape("invoice")).toEqual([["/work/billing", false, [["s1", true, []]]]]);
    // By its branch too.
    expect(shape("fix-totals")).toEqual([["/work/billing", false, [["s1", true, []]]]]);
  });

  it("puts an issue that matches under its session and project, whatever its status", () => {
    expect(shape("payment errors")).toEqual([["/work/billing", false, [["s2", false, ["f1"]]]]]);
    expect(shape("rounding")).toEqual([["/work/website", false, [["s3", false, ["f2"]]]]]);
  });

  it("keeps every level that matches", () => {
    expect(shape("pric")).toEqual([["/work/website", false, [["s3", true, ["f2"]]]]]);
  });

  it("finds nothing for an empty search", () => {
    expect(shape("  ")).toEqual([]);
  });
});
