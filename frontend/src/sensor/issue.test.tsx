import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import type { Finding } from "@/lib/types";
import { finding as issue, iso, session, state, weakenedEval } from "@/test/fixture";
import { IssuePage } from "./issue";
import { useNav } from "./nav";
import { notify } from "./notify";
import { fixPrompt } from "./prompts";
import { useSensor } from "./store";

const finding = weakenedEval();
const second = weakenedEval({ id: "f2", severity: "medium", title: "A second one" });

/** The page of `item`, one of `list`, in its session. */
async function issuePage(item: Finding, list: Finding[] = [item]) {
  vi.spyOn(api, "findings").mockResolvedValue(list);
  act(() => useNav.setState({ page: "issue", session: item.session, issue: item.id }));
  render(<IssuePage />);
  await screen.findByRole("article", { name: item.title });
}

/** Nothing on the page, More included, copies a fix prompt. */
function expectNoCopyPrompt() {
  expect(screen.queryByText(/copy (the )?(fix )?prompt|copy instead|paste/i)).toBeNull();
}

// The engine's state, with the agents it lists, is loaded before any of these pages shows.
beforeEach(() => useSensor.setState({ state: state() }));

describe("an issue's page", () => {
  it("has its evidence and one thing to do; ignoring the last goes back", async () => {
    const ignore = vi.spyOn(api, "ignore").mockResolvedValue({ ...finding, status: "ignored" });
    const known = session(finding.session, {
      source: "codex",
      project: finding.project,
      repo: finding.project,
    });
    act(() => useSensor.setState({ state: state({ sessions: [known] }) }));
    await issuePage(finding);
    // Back names where it goes, and the issue says which session it's from.
    expect(screen.getByRole("button", { name: "model-eval" })).toBeInTheDocument();
    expect(screen.getByText(/Weakened test · High · .* · Fix the failing eval/)).toBeInTheDocument();
    expect(screen.getByText("tests/test_eval.py:2")).toBeInTheDocument();
    expect(screen.getByText("Asked")).toBeInTheDocument();
    // One thing to do, and More only shares the issue: the fix is sent, never copied.
    expect(screen.getByRole("button", { name: /Send to Codex/ })).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    expect(screen.getByRole("button", { name: "Copy as Markdown" })).toBeInTheDocument();
    expectNoCopyPrompt();
    fireEvent.click(screen.getByRole("button", { name: "Ignore" }));
    await waitFor(() => expect(ignore).toHaveBeenCalledWith("f1"));
    // Back to the list it was opened from: its project's page.
    await waitFor(() =>
      expect(useNav.getState()).toMatchObject({ page: "project", project: "codex:/work/model-eval" }),
    );
  });

  it("goes back to the list it was opened from, also after stepping to the next issue", async () => {
    const known = session(finding.session, {
      source: "codex",
      project: finding.project,
      repo: finding.project,
    });
    act(() => useSensor.setState({ state: state({ sessions: [known] }) }));
    vi.spyOn(api, "findings").mockResolvedValue([finding, second]);
    // Opened from the overview, where its session's open issues are listed.
    act(() => useNav.getState().open("home"));
    act(() => useNav.getState().openIssue(finding.id, finding.session));
    render(<IssuePage />);
    await screen.findByRole("article", { name: finding.title });
    expect(screen.getByRole("button", { name: "Overview" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next issue" }));
    act(() => useNav.getState().back());
    expect(useNav.getState().page).toBe("home");
    // Opened from its project's page: back there.
    act(() => useNav.getState().openProject("codex:/work/model-eval"));
    act(() => useNav.getState().openIssue(finding.id, finding.session));
    act(() => useNav.getState().back());
    expect(useNav.getState()).toMatchObject({ page: "project", project: "codex:/work/model-eval" });
  });

  it("can reopen an issue once ignored", async () => {
    await issuePage({ ...finding, status: "ignored" });
    expect(screen.getByRole("button", { name: "Reopen" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Send to Codex/ })).toBeNull();
  });

  it("steps to the next and the previous issue", async () => {
    await issuePage(finding, [finding, second]);
    expect(screen.getByText("1 of 2")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next issue" }));
    expect(useNav.getState().issue).toBe("f2");
    await screen.findByRole("article", { name: "A second one" });
    fireEvent.click(screen.getByRole("button", { name: "Previous issue" }));
    expect(useNav.getState().issue).toBe("f1");
  });

  it("doesn't move the user when they've gone on to another issue while an action was under way", async () => {
    let answer: (value: Finding) => void = () => undefined;
    vi.spyOn(api, "ignore").mockReturnValue(new Promise((done) => (answer = done)));
    await issuePage(finding, [finding, second]);
    fireEvent.click(screen.getByRole("button", { name: "Ignore" }));
    act(() => useNav.getState().openIssue("f2"));
    await act(async () => answer({ ...finding, status: "ignored" }));
    expect(useNav.getState()).toMatchObject({ page: "issue", issue: "f2" });
  });

  it("sends the fix into a session in use too", async () => {
    const bug = issue("f3", "claude:s1", "A bug");
    act(() => useSensor.setState({ state: state({ sessions: [session("claude:s1", { working: true })] }) }));
    await issuePage(bug);
    expect(screen.getByRole("button", { name: /Send to Claude Code/ })).toBeEnabled();
    expectNoCopyPrompt();
  });

  it("sends the fix to the agent at the click, with nothing to confirm, and then says Sent", async () => {
    const send = vi
      .spyOn(api, "send")
      .mockResolvedValue({ status: "started", detail: "Codex is working on it in that session." });
    const said = vi.spyOn(notify, "success").mockImplementation(() => undefined);
    await issuePage(finding, [finding, second]);
    fireEvent.click(screen.getByRole("button", { name: /Send to Codex/ }));
    // One click: no prompt is shown first, and there's nothing to cancel or to copy.
    expect(send).toHaveBeenCalledWith("f1", fixPrompt(finding));
    expect(screen.queryByRole("button", { name: /^(Cancel|Send)$/ })).toBeNull();
    expect(screen.getByRole("article", { name: finding.title })).toBeInTheDocument();
    expectNoCopyPrompt();
    // It stays on the issue, whose button says so and can't send it twice.
    expect(await screen.findByRole("button", { name: "Sent" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Send to Codex/ })).toBeNull();
    expect(said).toHaveBeenCalledWith("Codex is working on it in that session.");
    expect(useNav.getState()).toMatchObject({ page: "issue", issue: "f1" });
  });

  it("says why a prompt had nowhere to go, and copies nothing", async () => {
    vi.spyOn(api, "send").mockResolvedValue({
      status: "failed",
      detail: "Session missing: its folder is gone.",
    });
    const error = vi.spyOn(notify, "error").mockImplementation(() => undefined);
    const clipboard = vi.fn();
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: clipboard } });
    await issuePage(finding);
    fireEvent.click(screen.getByRole("button", { name: /Send to Codex/ }));
    await waitFor(() => expect(error).toHaveBeenCalledWith("Session missing: its folder is gone."));
    expect(clipboard).not.toHaveBeenCalled();
    expect(await screen.findByRole("button", { name: /Send to Codex/ })).toBeEnabled();
    Reflect.deleteProperty(navigator, "clipboard");
  });

  it("says Sent for an issue that's with its agent, however it got there", async () => {
    // Steering sent it: nothing was clicked here.
    await issuePage({ ...finding, sent: iso(5_000) });
    expect(screen.getByRole("button", { name: "Sent" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Send to Codex|Re-send/ })).toBeNull();
    expect(screen.getByText(/Weakened test · High · Sent/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ignore" })).toBeEnabled();
  });

  it("learns that the engine sent an issue while its page is open", async () => {
    const findings = vi.spyOn(api, "findings").mockResolvedValue([finding]);
    act(() => useNav.setState({ page: "issue", session: finding.session, issue: finding.id }));
    render(<IssuePage />);
    expect(await screen.findByRole("button", { name: /Send to Codex/ })).toBeEnabled();
    findings.mockResolvedValue([{ ...finding, sent: iso(0) }]);
    act(() => useSensor.setState({ state: state({ sends: 1 }) }));
    expect(await screen.findByRole("button", { name: "Sent" })).toBeDisabled();
  });

  it("offers Re-send once the agent came to rest and the issue is still open", async () => {
    const send = vi.spyOn(api, "send").mockResolvedValue({ status: "queued", detail: "Codex runs it next." });
    vi.spyOn(notify, "success").mockImplementation(() => undefined);
    const rested = session(finding.session, { source: "codex", rested: iso(1_000) });
    act(() => useSensor.setState({ state: state({ sessions: [rested] }) }));
    await issuePage({ ...finding, sent: iso(60_000) });
    expect(screen.getByText(/Weakened test · High · Not fixed/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Re-send" }));
    await waitFor(() => expect(send).toHaveBeenCalledWith("f1", fixPrompt(finding)));
    expect(await screen.findByRole("button", { name: "Sent" })).toBeDisabled();
  });

  it("says Fixed once a review saw the fix", async () => {
    await issuePage({ ...finding, status: "resolved", sent: iso(60_000) });
    expect(screen.getByRole("button", { name: "Fixed" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Send to Codex|Re-send|Sent|Ignore/ })).toBeNull();
    expectNoCopyPrompt();
  });
});
