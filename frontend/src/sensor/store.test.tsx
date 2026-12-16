// The page's state against the engine's: saves it refuses or queues, polls it never answers, runs
// it reports, relative times while nothing changes, and the board following a session.
import { act, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { App } from "@/app";
import { api } from "@/lib/api";
import { finding, session, settings, state } from "@/test/fixture";
import { useBoard } from "./board";
import { notify } from "./notify";
import { OverviewPage } from "./overview";
import { expectRun, reportRuns, useClock, useSensor } from "./store";

describe("saves", () => {
  it("go one after another, so a quick second change keeps the first", async () => {
    useSensor.setState({ state: state({ settings: { ...settings, enabled: true, reasoning: false } }) });
    const bodies: unknown[] = [];
    vi.spyOn(api, "saveSettings").mockImplementation(async (body) => {
      bodies.push(body);
      return body;
    });
    const { save } = useSensor.getState();
    await Promise.all([save({ enabled: false }), save({ reasoning: true })]);
    expect(bodies[1]).toMatchObject({ enabled: false, reasoning: true });
    expect(useSensor.getState().state?.settings).toMatchObject({ enabled: false, reasoning: true });
  });
});

describe("saves the engine refuses", () => {
  it("put back the engine's settings", async () => {
    const engine = state({ settings: { ...settings, categories: ["bug"] } });
    vi.spyOn(api, "state").mockImplementation(async () => structuredClone(engine));
    await useSensor.getState().refresh();
    vi.spyOn(api, "saveSettings").mockRejectedValue(
      new Error("Pick at least one thing for Sensor to look for."),
    );
    await expect(useSensor.getState().save({ categories: [] })).rejects.toThrow("Pick at least one");
    await useSensor.getState().refresh();
    expect(useSensor.getState().state?.settings.categories).toEqual(["bug"]);
  });

  it("don't finish onboarding", async () => {
    const engine = state({ settings: { ...settings, onboarded: false } });
    vi.spyOn(api, "state").mockImplementation(async () => structuredClone(engine));
    await useSensor.getState().refresh();
    vi.spyOn(api, "saveSettings").mockRejectedValue(new Error("Request failed (500)"));
    await expect(useSensor.getState().save({ onboarded: true })).rejects.toThrow();
    expect(useSensor.getState().state?.settings.onboarded).toBe(false);
  });
});

describe("a poll the engine never answers", () => {
  it("is given up, and polling goes on", async () => {
    vi.useFakeTimers();
    const call = vi.spyOn(api, "state").mockImplementationOnce(() => new Promise(() => undefined));
    const hung = useSensor.getState().refresh();
    await vi.advanceTimersByTimeAsync(10_000);
    await hung;
    expect(useSensor.getState().error).toBe("Open Bot Police's engine isn't answering.");
    call.mockResolvedValue(state({ counts: { open: 7 } }));
    await useSensor.getState().refresh();
    expect(useSensor.getState().state?.counts.open).toBe(7);
    expect(useSensor.getState().error).toBeNull();
  });
});

describe("a run Sensor started", () => {
  const run = (status: "running" | "failed", started_at: string) => ({
    session: "claude:s1",
    agent: "Claude Code",
    status,
    detail: status === "failed" ? "API Error: 401" : "",
    started_at,
    ended_at: status === "running" ? null : "2026-11-30T15:00:06+00:00",
  });

  it("is reported when it ended before a poll saw it working", () => {
    const error = vi.spyOn(notify, "error").mockImplementation(() => undefined);
    const sessions = [session("claude:s1")];
    // A run of an earlier send, still listed: not news.
    reportRuns(state({ sessions, runs: [run("failed", "2026-11-30T14:00:04+00:00")] }));
    expectRun("claude:s1", Date.parse("2026-11-30T15:00:00Z"));
    reportRuns(state({ sessions, runs: [] }));
    const ended = state({ sessions, runs: [run("failed", "2026-11-30T15:00:04.123456+00:00")] });
    reportRuns(ended);
    reportRuns(ended);
    expect(error).toHaveBeenCalledTimes(1);
    expect(error).toHaveBeenCalledWith("Claude Code stopped in Session claude:s1: API Error: 401");
  });
});

describe("a prompt waiting for an open session's turn to end", () => {
  const waiting = (status: "queued" | "sent" | "unsent", detail = "") => ({
    session: "claude:s1",
    agent: "Claude Code",
    status,
    detail,
    started_at: "2026-11-30T16:00:04+00:00",
    ended_at: status === "queued" ? null : "2026-11-30T16:00:30+00:00",
  });
  const sessions = [session("claude:s1")];

  it("is reported once, when the agent has it", () => {
    const success = vi.spyOn(notify, "success").mockImplementation(() => undefined);
    reportRuns(state({ sessions, runs: [waiting("queued")] }));
    expect(success).not.toHaveBeenCalled();
    const taken = state({ sessions, runs: [waiting("sent")] });
    reportRuns(taken);
    reportRuns(taken);
    expect(success).toHaveBeenCalledTimes(1);
    expect(success).toHaveBeenCalledWith("Claude Code is working on the fix in Session claude:s1.");
  });

  it("says so when the session closed first", () => {
    const error = vi.spyOn(notify, "error").mockImplementation(() => undefined);
    reportRuns(state({ sessions, runs: [waiting("queued")] }));
    reportRuns(state({ sessions, runs: [waiting("unsent", "That session closed before its turn ended.")] }));
    expect(error).toHaveBeenCalledWith(
      "Not sent to Session claude:s1. That session closed before its turn ended.",
    );
  });
});

describe("relative times", () => {
  it("move on while the engine has nothing new", async () => {
    const now = Date.now();
    const s1 = session("claude:s1", { last_activity: new Date(now).toISOString() });
    vi.spyOn(api, "state").mockResolvedValue(state({ sessions: [s1], counts: { open: 1 } }));
    await act(() => useSensor.getState().refresh());
    useBoard.setState({ sessions: [s1], findings: [finding("f1", "claude:s1", "A bug")] });
    useClock.setState({ now });
    render(<OverviewPage />);
    // The session's own line, at the head of its issues.
    const head = () => screen.getAllByRole("listitem")[0];
    expect(head()).toHaveTextContent("active just now");
    act(() => useClock.setState({ now: now + 60 * 60_000 }));
    expect(head()).toHaveTextContent("active 1 h ago");
  });
});

describe("the board", () => {
  it("follows a session's new name, and its review working again", async () => {
    const failing = session("claude:s1", {
      error: "Sensor couldn't review this session. 401",
      title: "Old title",
    });
    let live = [failing];
    vi.spyOn(api, "state").mockImplementation(async () => state({ sessions: live, counts: { open: 1 } }));
    vi.spyOn(api, "sessions").mockImplementation(async () => live);
    vi.spyOn(api, "findings").mockResolvedValue([finding("f1", "claude:s1", "A bug")]);
    render(<App />);
    await screen.findByLabelText("Sensor couldn't review this session. 401");
    live = [{ ...failing, error: null, title: "New title" }];
    await act(() => useSensor.getState().refresh());
    await waitFor(() =>
      expect(screen.queryByLabelText("Sensor couldn't review this session. 401")).toBeNull(),
    );
    expect(screen.getAllByRole("listitem")[0]).toHaveTextContent("New title");
  });
});
