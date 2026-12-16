// Search alongside the pages it opens, and what it marks.
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { createRoot } from "react-dom/client";
import { describe, expect, it, vi } from "vitest";
import { App } from "@/app";
import { api } from "@/lib/api";
import { finding, session, state } from "@/test/fixture";
import { SEARCH_SUBMIT } from "./chrome";
import { useFilters } from "./filters";
import { useNav } from "./nav";
import { Highlight, SearchResults } from "./search";

async function app(sessions = [session("claude:s1", { title: "Fix the invoice totals" })]) {
  vi.spyOn(api, "state").mockImplementation(async () => state({ sessions, counts: { open: 1 } }));
  vi.spyOn(api, "sessions").mockResolvedValue(sessions);
  vi.spyOn(api, "findings").mockResolvedValue([
    finding("f1", "claude:s1", "Retry loop swallows payment errors"),
  ]);
  render(<App />);
  await screen.findByRole("heading", { name: "Overview" });
}

describe("search", () => {
  it("ends when the sidebar opens a project", async () => {
    await app();
    act(() => useFilters.getState().set({ query: "invoice" }));
    await screen.findByRole("heading", { name: "Search" });
    fireEvent.click(
      within(screen.getByRole("navigation", { name: "Projects" })).getByRole("button", { name: /billing/ }),
    );
    expect(useFilters.getState().query).toBe("");
    expect(screen.queryByRole("heading", { name: "Search", level: 1 })).toBeNull();
  });

  it("ends when a notification opens an issue", async () => {
    await app();
    act(() => useFilters.getState().set({ query: "invoice" }));
    await screen.findByRole("heading", { name: "Search" });
    act(() => useNav.getState().openIssue("f1", "claude:s1"));
    expect(screen.queryByRole("heading", { name: "Search", level: 1 })).toBeNull();
  });

  it("stays while Settings opens", async () => {
    await app();
    act(() => useFilters.getState().set({ query: "invoice" }));
    act(() => useNav.getState().open("settings"));
    expect(useFilters.getState().query).toBe("invoice");
    act(() => useNav.getState().back());
    expect(await screen.findByRole("heading", { name: "Search", level: 1 })).toBeInTheDocument();
  });

  it("opens a session from before the week where it's listed: its project's page", async () => {
    const old = session("claude:old", {
      title: "Migrate the ledger",
      project: "/work/ledger",
      repo: "/work/ledger",
      last_activity: new Date(Date.now() - 30 * 86_400_000).toISOString(),
    });
    vi.spyOn(api, "state").mockImplementation(async () => state());
    vi.spyOn(api, "sessions").mockImplementation(async (days) => (days > 7 ? [old] : []));
    vi.spyOn(api, "findings").mockResolvedValue([]);
    render(<App />);
    await screen.findByRole("heading", { name: "Overview" });
    act(() => useFilters.getState().set({ query: "ledger" }));
    fireEvent.click(await screen.findByRole("button", { name: /Migrate the ledger/ }));
    // A session has no page of its own. Its project's shows it, though nothing of it is open.
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("ledger");
    expect(screen.getByRole("list", { name: "Migrate the ledger" })).toHaveTextContent("No issues");
    expect(screen.getByRole("button", { name: "Hide 1 session without open issues" })).toBeInTheDocument();
  });

  it("opens the first result of what's typed on Return, before the results catch up", async () => {
    // Rendered outside act, so the deferred results really do trail what's typed.
    const react = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean };
    react.IS_REACT_ACT_ENVIRONMENT = false;
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    try {
      const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
      vi.spyOn(api, "sessions").mockResolvedValue([
        session("claude:alpha", { title: "alpha work", project: "/work/one", repo: "/work/one" }),
        session("claude:beta", { title: "beta work", project: "/work/two", repo: "/work/two" }),
      ]);
      vi.spyOn(api, "findings").mockResolvedValue([]);
      useFilters.setState({ query: "alpha" });
      root.render(<SearchResults />);
      for (let i = 0; i < 50 && !host.textContent?.includes("alpha work"); i++) await tick();
      useFilters.getState().set({ query: "beta" });
      await Promise.resolve();
      window.dispatchEvent(new Event(SEARCH_SUBMIT));
      expect(useNav.getState().session).toBe("claude:beta");
    } finally {
      root.unmount();
      host.remove();
      react.IS_REACT_ACT_ENVIRONMENT = true;
    }
  });

  it("marks each part of the text that matches", () => {
    const { container } = render(<Highlight text="Price rounding: the price" query="PRICE" />);
    expect([...container.querySelectorAll("mark")].map((mark) => mark.textContent)).toEqual([
      "Price",
      "price",
    ]);
    expect(container.textContent).toBe("Price rounding: the price");
  });
});
