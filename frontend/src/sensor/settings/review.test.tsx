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
    { tool: "claude", name: "Claude Code", file: "/home/me/.claude/settings.json", installed: false, adds },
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
    await waitFor(() => expect(set).toHaveBeenCalledWith(true));
  });
});
