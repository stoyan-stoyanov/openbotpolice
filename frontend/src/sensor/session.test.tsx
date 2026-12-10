import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { finding, session, state } from "@/test/fixture";
import { useBoard } from "./board";
import { useFilters } from "./filters";
import { useNav } from "./nav";
import { fixAllPrompt } from "./prompts";
import { SessionPage } from "./session";
import { useSensor } from "./store";

const at = (hour: number) => new Date(Date.UTC(2026, 10, 29, hour)).toISOString();
const issue = (id: string, title: string, hour: number, fields = {}) =>
  finding(id, "claude:s1", title, {
    session_title: "Skip bad rows",
    session_branch: "main",
    project: "/work/importer",
    summary: "Errors are swallowed.",
    evidence: { source: "diff", path: "importer.py", line: 5, quote: ["pass"] },
    created_at: at(hour),
    ...fields,
  });
const findings = [
  issue("fixed", "A fixed one", 14, { status: "resolved" }),
  issue("medium", "A medium one", 13),
  issue("high", "A high one", 11, { severity: "high" }),
];

async function page() {
  vi.spyOn(api, "findings").mockResolvedValue(findings);
  useNav.getState().openSession("claude:s1");
  render(<SessionPage />);
  await screen.findByText("A high one");
}

// The engine's state, with the agents it lists, is loaded before any of these pages shows.
beforeEach(() => useSensor.setState({ state: state() }));

describe("a session's page", () => {
  it("lists its open issues worst first, and the fixed and ignored ones apart", async () => {
    await page();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Skip bad rows");
    const [open, settled] = screen.getAllByRole("list");
    expect(
      within(open)
        .getAllByRole("listitem")
        .map((row) => row.textContent),
    ).toEqual([expect.stringContaining("A high one"), expect.stringContaining("A medium one")]);
    expect(within(settled).getByRole("listitem")).toHaveTextContent("A fixed one");
  });

  it("opens an issue on its own page", async () => {
    await page();
    fireEvent.click(screen.getByText("A medium one"));
    expect(useNav.getState()).toMatchObject({ page: "issue", issue: "medium" });
  });

  it("goes back to its project, for a session from before the week too", async () => {
    const old = session("claude:s1", { project: "/work/ledger/.claude/worktrees/x", repo: "/work/ledger" });
    useBoard.setState({ older: [old] });
    await page();
    expect(screen.getByRole("button", { name: "ledger" })).toBeInTheDocument();
  });

  it("fixes all its open issues in one prompt, shown first", async () => {
    const sendAll = vi
      .spyOn(api, "sendAll")
      .mockResolvedValue({ status: "started", detail: "Working on it." });
    await page();
    fireEvent.click(screen.getByRole("button", { name: /Fix all/ }));
    expect(screen.getByText("Send 2 fixes to Claude Code")).toBeInTheDocument();
    expect(sendAll).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const open = findings.filter((item) => item.status === "open").reverse();
    await waitFor(() => expect(sendAll).toHaveBeenCalledWith("claude:s1", fixAllPrompt(open)));
    await waitFor(() => expect(useBoard.getState().handled).toEqual(new Set(["high", "medium"])));
  });

  it("sends what Fix all showed, even when the filters change meanwhile", async () => {
    const sendAll = vi
      .spyOn(api, "sendAll")
      .mockResolvedValue({ status: "started", detail: "Working on it." });
    await page();
    fireEvent.click(screen.getByRole("button", { name: /Fix all/ }));
    act(() => useFilters.setState({ category: "security" }));
    expect(screen.getByText("Send 2 fixes to Claude Code")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const open = findings.filter((item) => item.status === "open").reverse();
    await waitFor(() => expect(sendAll).toHaveBeenCalledWith("claude:s1", fixAllPrompt(open)));
  });
});
