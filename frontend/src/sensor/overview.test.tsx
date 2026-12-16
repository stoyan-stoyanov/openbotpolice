import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { finding, session, state } from "@/test/fixture";
import { useBoard } from "./board";
import { useNav } from "./nav";
import { OverviewPage } from "./overview";
import { useSensor } from "./store";

describe("the overview", () => {
  it("lists each session's open issues under it, and opens one at a click", () => {
    const busy = session("claude:s1", { title: "Skip bad rows" });
    useSensor.setState({ state: state({ sessions: [busy], counts: { open: 2 } }) });
    useBoard.setState({
      sessions: [busy, session("claude:quiet", { title: "Watch prod" })],
      findings: [
        finding("medium", "claude:s1", "A medium one"),
        finding("high", "claude:s1", "A high one", { severity: "high" }),
      ],
    });
    render(<OverviewPage />);
    const card = screen.getByRole("list", { name: "Skip bad rows" });
    expect(
      within(card)
        .getAllByRole("listitem")
        .map((row) => row.textContent),
    ).toEqual([
      expect.stringContaining("Skip bad rows"),
      expect.stringContaining("A high one"),
      expect.stringContaining("A medium one"),
    ]);
    // A session with nothing open isn't here, and a session's own line opens nothing.
    expect(screen.queryByText("Watch prod")).toBeNull();
    expect(within(card).queryByRole("button", { name: /Skip bad rows/ })).toBeNull();
    fireEvent.click(screen.getByText("A high one"));
    expect(useNav.getState()).toMatchObject({ page: "issue", issue: "high", session: "claude:s1" });
    // Back returns to the overview, where it was opened from.
    useNav.getState().back();
    expect(useNav.getState().page).toBe("home");
  });
});
