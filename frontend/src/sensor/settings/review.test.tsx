import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { settings, state } from "@/test/fixture";
import { OpenSessions, ReviewSection, Steering } from "./review";
import { useSensor } from "../store";

const off = {
  enabled: false,
  tools: [
    {
      tool: "claude",
      name: "Claude Code",
      file: "/home/me/.claude/settings.json",
      installed: false,
      enabled: false,
      approval: "",
      received: [],
      adds: "",
    },
    {
      tool: "codex",
      name: "Codex",
      file: "/home/me/.codex/hooks.json",
      installed: false,
      enabled: false,
      approval: "Approve both hooks via /hooks.",
      received: [],
      adds: "",
    },
  ],
};

const waits = {
  tools: [
    {
      tool: "claude",
      name: "Claude Code",
      file: "/home/me/.claude/settings.json",
      installed: true,
      error: "",
      listening: 0,
    },
  ],
};

beforeEach(() => useSensor.setState({ state: state() }));

describe("review settings", () => {
  it("marks bug finding as experimental and disables Checklist when Bugs is off", () => {
    vi.spyOn(api, "steer").mockResolvedValue(off);
    vi.spyOn(api, "wake").mockResolvedValue(waits);
    const alignmentOnly = {
      ...settings,
      categories: [
        "misalignment",
        "weakened_check",
        "unsupported_claim",
        "out_of_scope",
        "security",
      ] as const,
      checklist: false,
    };
    render(<ReviewSection settings={{ ...alignmentOnly, categories: [...alignmentOnly.categories] }} />);
    expect(screen.getByText("Bug finding")).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Misalignment" })).toBeChecked();
    expect(screen.getByRole("switch", { name: "Bugs" })).not.toBeChecked();
    expect(screen.getByRole("switch", { name: "Checklist" })).toBeDisabled();
  });
});

describe("sending to open sessions", () => {
  it("is on without a switch, and says how many sessions take a prompt", async () => {
    const [claude] = waits.tools;
    const get = vi.spyOn(api, "wake").mockResolvedValue(waits);
    render(<OpenSessions />);
    expect(await screen.findByText(/Ready. Sessions you open from now on take a prompt/)).toBeInTheDocument();
    // Nothing to turn on, to approve or to copy.
    expect(screen.queryByRole("switch")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByText(/copied|paste/i)).toBeNull();
    get.mockResolvedValue({ tools: [{ ...claude, listening: 1 }] });
    fireEvent.focus(window);
    expect(await screen.findByText("1 open session takes a prompt now.")).toBeInTheDocument();
    get.mockResolvedValue({ tools: [{ ...claude, listening: 2 }] });
    fireEvent.focus(window);
    expect(await screen.findByText("2 open sessions take a prompt now.")).toBeInTheDocument();
  });

  it("says when the hook isn't there yet, and why it couldn't be added", async () => {
    const [claude] = waits.tools;
    const get = vi.spyOn(api, "wake").mockResolvedValue({ tools: [{ ...claude, installed: false }] });
    render(<OpenSessions />);
    expect(await screen.findByText("Hook not added yet.")).toBeInTheDocument();
    get.mockResolvedValue({ tools: [{ ...claude, installed: false, error: "Permission denied" }] });
    fireEvent.focus(window);
    expect(
      await screen.findByText("Couldn't add the hook to /home/me/.claude/settings.json: Permission denied"),
    ).toBeInTheDocument();
  });
});

describe("steering", () => {
  it("turns on at the click, with nothing to confirm", async () => {
    const [claude, codex] = off.tools;
    const on = { enabled: true, tools: [{ ...claude, installed: true, enabled: true }, codex] };
    const get = vi.spyOn(api, "steer").mockResolvedValue(off);
    const set = vi.spyOn(api, "setSteer").mockResolvedValue(on);
    render(<Steering />);
    const toggle = await screen.findByRole("switch", { name: /Send new issues to Claude Code/ });
    get.mockResolvedValue(on);
    fireEvent.click(toggle);
    expect(set).toHaveBeenCalledWith("claude", true);
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() => expect(toggle).toBeChecked());
    expect(screen.getByText("Hooks installed")).toBeInTheDocument();
  });

  it("says what an agent still wants approved, and keeps the other agent on", async () => {
    const [claude, codex] = off.tools;
    const active = { ...claude, installed: true, enabled: true };
    const before = { enabled: true, tools: [active, codex] };
    const after = { enabled: true, tools: [active, { ...codex, installed: true, enabled: true }] };
    const get = vi.spyOn(api, "steer").mockResolvedValue(before);
    const save = vi.spyOn(api, "setSteer").mockResolvedValue(after);
    render(<Steering />);
    const toggle = await screen.findByRole("switch", { name: /to Codex/ });
    expect(screen.getByText("Requires approval in the agent’s hook settings.")).toBeInTheDocument();
    get.mockResolvedValue(after);
    fireEvent.click(toggle);
    expect(save).toHaveBeenCalledWith("codex", true);
    expect(await screen.findByText(/Waiting for the first hook. Approve both hooks/)).toBeInTheDocument();
    get.mockResolvedValue({
      enabled: true,
      tools: [active, { ...after.tools[1], received: ["PostToolUse", "Stop"] }],
    });
    fireEvent.focus(window);
    expect(await screen.findByText(/Both hooks have run/)).toBeInTheDocument();
    get.mockResolvedValue(before);
    save.mockResolvedValue(before);
    fireEvent.click(toggle);
    await waitFor(() => expect(toggle).not.toBeChecked());
    expect(save).toHaveBeenLastCalledWith("codex", false);
    expect(screen.getByRole("switch", { name: /to Claude Code/ })).toBeChecked();
  });
});
