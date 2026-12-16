import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import type { Finding } from "@/lib/types";
import { finding, iso, session, state } from "@/test/fixture";
import { useBoard } from "./board";
import { useFilters } from "./filters";
import { useNav } from "./nav";
import { notify } from "./notify";
import { ProjectPage } from "./project";
import { fixAllPrompt } from "./prompts";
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
const importer = (id: string, title: string, fields = {}) =>
  session(id, { project: "/work/importer", repo: "/work/importer", title, ...fields });

/** The project's page, with one session that has `list` and one with nothing open. */
async function page(list: Finding[] = findings, busy = importer("claude:s1", "Skip bad rows")) {
  vi.spyOn(api, "findings").mockImplementation(async ({ session: of } = {}) =>
    list.filter((item) => !of || item.session === of),
  );
  useSensor.setState({ state: state({ sessions: [busy] }) });
  useBoard.setState({
    sessions: [busy, importer("claude:quiet", "Watch prod")],
    findings: list.filter((item) => item.status === "open"),
  });
  useNav.getState().openProject("claude:/work/importer");
  render(<ProjectPage />);
  await screen.findByText("A fixed one");
}

const card = (name: string) => screen.getByRole("list", { name });
const lines = (name: string) =>
  within(card(name))
    .getAllByRole("listitem")
    .map((row) => row.textContent);

// The engine's state, with the agents it lists, is loaded before any of these pages shows.
beforeEach(() => useSensor.setState({ state: state() }));

describe("a project's page", () => {
  it("lists each session with open issues and its issues under it, worst first, then the settled ones", async () => {
    await page();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("importer");
    expect(lines("Skip bad rows")).toEqual([
      expect.stringContaining("Skip bad rows"),
      expect.stringContaining("A high one"),
      expect.stringContaining("A medium one"),
      expect.stringContaining("A fixed one"),
    ]);
    // The session's own line opens nothing: there is no page of a session to go to.
    expect(within(card("Skip bad rows")).queryByRole("button", { name: /Skip bad rows/ })).toBeNull();
  });

  it("opens an issue at one click, and Back returns here", async () => {
    await page();
    fireEvent.click(screen.getByText("A medium one"));
    expect(useNav.getState()).toMatchObject({ page: "issue", issue: "medium", session: "claude:s1" });
    useNav.getState().back();
    expect(useNav.getState()).toMatchObject({ page: "project", project: "claude:/work/importer" });
  });

  it("keeps the sessions with nothing open out of the way until asked", async () => {
    await page();
    expect(screen.queryByText("Watch prod")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show 1 session without open issues" }));
    expect(await screen.findByRole("list", { name: "Watch prod" })).toHaveTextContent("No issues");
  });

  it("shows the open issues at once, before the rest is loaded", () => {
    vi.spyOn(api, "findings").mockReturnValue(new Promise(() => undefined));
    const busy = importer("claude:s1", "Skip bad rows");
    useBoard.setState({ sessions: [busy], findings: findings.filter((item) => item.status === "open") });
    useNav.getState().openProject("claude:/work/importer");
    render(<ProjectPage />);
    expect(lines("Skip bad rows")).toHaveLength(3);
  });

  it("narrows the issues by the filters, and says when nothing matches", async () => {
    await page();
    fireEvent.change(screen.getByRole("combobox", { name: "Category" }), { target: { value: "security" } });
    expect(screen.queryByRole("list", { name: "Skip bad rows" })).toBeNull();
    expect(screen.getByText("No matches")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(lines("Skip bad rows")).toHaveLength(4);
    expect(useFilters.getState().category).toBe("all");
  });

  it("fixes all of a session's open issues in one prompt, at the click, and then says they're sent", async () => {
    const sendAll = vi
      .spyOn(api, "sendAll")
      .mockResolvedValue({ status: "started", detail: "Working on it." });
    vi.spyOn(notify, "success").mockImplementation(() => undefined);
    await page();
    fireEvent.click(within(card("Skip bad rows")).getByRole("button", { name: /Fix all/ }));
    // Nothing is shown first to confirm, and nothing is copied.
    expect(screen.queryByRole("button", { name: /^(Send|Cancel)$/ })).toBeNull();
    expect(screen.queryByText(/copy/i)).toBeNull();
    const open = findings.filter((item) => item.status === "open").reverse();
    await waitFor(() =>
      expect(sendAll).toHaveBeenCalledWith("claude:s1", fixAllPrompt(open), ["high", "medium"]),
    );
    // Both are with the agent now: each line says so, and there's nothing left for Fix all.
    await waitFor(() => expect(screen.getAllByText(/Bug · Sent/)).toHaveLength(2));
    expect(screen.getByRole("button", { name: /Fix all/ })).toBeDisabled();
  });

  it("fixes only what isn't with the agent: not sent yet, or sent and not fixed when it stopped", async () => {
    const sendAll = vi
      .spyOn(api, "sendAll")
      .mockResolvedValue({ status: "queued", detail: "It runs them next." });
    vi.spyOn(notify, "success").mockImplementation(() => undefined);
    const [fixed, medium, high] = findings;
    const waiting = issue("waiting", "One the agent works on", 12, { sent: iso(1_000) });
    const unfixed = { ...high, sent: iso(120_000) };
    // The agent came to rest a minute ago: after the high one was sent, before the waiting one.
    const rested = importer("claude:s1", "Skip bad rows", { rested: iso(60_000) });
    await page([fixed, medium, unfixed, waiting], rested);
    expect(screen.getByText(/Bug · Not fixed/)).toBeInTheDocument();
    expect(screen.getByText(/Bug · Sent/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Fix all/ }));
    await waitFor(() =>
      expect(sendAll).toHaveBeenCalledWith("claude:s1", fixAllPrompt([unfixed, medium]), ["high", "medium"]),
    );
  });

  it("has nothing for Fix all while every open issue is with the agent", async () => {
    const [fixed, medium, high] = findings;
    await page([fixed, { ...medium, sent: iso(1_000) }, { ...high, sent: iso(2_000) }]);
    expect(screen.getByRole("button", { name: /Fix all/ })).toBeDisabled();
  });

  it("fixes only the issues the filters show", async () => {
    const sendAll = vi
      .spyOn(api, "sendAll")
      .mockResolvedValue({ status: "started", detail: "Working on it." });
    vi.spyOn(notify, "success").mockImplementation(() => undefined);
    const [fixed, medium, high] = findings;
    const leak = { ...high, id: "leak", title: "A key is logged", category: "security" as const };
    await page([fixed, medium, high, leak]);
    fireEvent.change(screen.getByRole("combobox", { name: "Category" }), { target: { value: "security" } });
    fireEvent.click(screen.getByRole("button", { name: /Fix all/ }));
    await waitFor(() => expect(sendAll).toHaveBeenCalledWith("claude:s1", fixAllPrompt([leak]), ["leak"]));
  });
});
