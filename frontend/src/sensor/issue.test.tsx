import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import type { Finding } from "@/lib/types";
import { state, weakenedEval } from "@/test/fixture";
import { IssuePage } from "./issue";
import { useNav } from "./nav";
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

// The engine's state, with the agents it lists, is loaded before any of these pages shows.
beforeEach(() => useSensor.setState({ state: state() }));

describe("an issue's page", () => {
  it("has its evidence and one thing to do; ignoring the last goes back", async () => {
    const ignore = vi.spyOn(api, "ignore").mockResolvedValue({ ...finding, status: "ignored" });
    await issuePage(finding);
    expect(screen.getByText("tests/test_eval.py:2")).toBeInTheDocument();
    expect(screen.getByText("Asked")).toBeInTheDocument();
    // One thing to do; copying is under More.
    expect(screen.getByRole("button", { name: /Send to Codex/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Copy fix prompt/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Ignore" }));
    await waitFor(() => expect(ignore).toHaveBeenCalledWith("f1"));
    await waitFor(() => expect(useNav.getState().page).toBe("session"));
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

  it("shows the exact prompt before it's sent to the agent, and sends it only on the click", async () => {
    const send = vi
      .spyOn(api, "send")
      .mockResolvedValue({ status: "started", detail: "Codex is working on it in that session." });
    await issuePage(finding);
    fireEvent.click(screen.getByRole("button", { name: /Send to Codex/ }));
    expect(
      screen.getByText(/Open Bot Police flagged: The eval's threshold was lowered to pass/),
    ).toBeInTheDocument();
    expect(send).not.toHaveBeenCalled();
    // The buttons stay where they were: Cancel backs out, Send sends.
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(send).toHaveBeenCalledWith("f1", fixPrompt(finding)));
  });
});
