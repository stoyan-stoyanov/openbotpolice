import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { settings, state } from "@/test/fixture";
import { ReviewSection, Steering } from "./review";
import { useSensor } from "../store";

const adds = '{\n  "hooks": {\n    "Stop": []\n  }\n}';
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
      adds,
    },
    {
      tool: "codex",
      name: "Codex",
      file: "/home/me/.codex/hooks.json",
      installed: false,
      enabled: false,
      approval: "Approve both hooks via /hooks.",
      received: [],
      adds,
    },
  ],
};

beforeEach(() => useSensor.setState({ state: state() }));

describe("review settings", () => {
  it("marks bug finding as experimental and disables Checklist when Bugs is off", () => {
    vi.spyOn(api, "steer").mockResolvedValue(off);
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

describe("steering", () => {
  it("shows what goes into Claude Code's settings, and writes it only on Add hooks", async () => {
    vi.spyOn(api, "steer").mockResolvedValue(off);
    const set = vi.spyOn(api, "setSteer").mockResolvedValue({ ...off, enabled: true });
    render(<Steering />);
    fireEvent.click(await screen.findByRole("switch", { name: /Send new issues to Claude Code/ }));
    expect(screen.getByText("Added to /home/me/.claude/settings.json")).toBeInTheDocument();
    expect(screen.getByText(/"Stop": \[\]/)).toBeInTheDocument();
    expect(set).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Add hooks" }));
    await waitFor(() => expect(set).toHaveBeenCalledWith("claude", true));
  });

  it("previews only the selected file, waits for approval and keeps the other agent on", async () => {
    const [claude, codex] = off.tools;
    const active = { ...claude, installed: true, enabled: true };
    const before = { enabled: true, tools: [active, codex] };
    const after = { enabled: true, tools: [active, { ...codex, installed: true, enabled: true }] };
    const get = vi.spyOn(api, "steer").mockResolvedValue(before);
    const save = vi.spyOn(api, "setSteer").mockResolvedValue(after);
    render(<Steering />);
    const toggle = await screen.findByRole("switch", { name: /to Codex/ });
    fireEvent.click(toggle);
    expect(screen.getByText(/Added to .*hooks.json/)).toBeInTheDocument();
    expect(screen.queryByText(/settings.json/)).not.toBeInTheDocument();
    expect(screen.getByText(/Approve both hooks/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(save).not.toHaveBeenCalled();
    fireEvent.click(toggle);
    get.mockResolvedValue(after);
    fireEvent.click(screen.getByRole("button", { name: "Add hooks" }));
    expect(await screen.findByText(/Waiting for the first hook/)).toBeInTheDocument();
    expect(save).toHaveBeenCalledWith("codex", true);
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
