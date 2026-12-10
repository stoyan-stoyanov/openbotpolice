import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { finding, session } from "@/test/fixture";
import { useBoard } from "./board";
import { useNav } from "./nav";
import { ProjectPage } from "./project";

const codex = (id: string, title: string) =>
  session(id, { source: "codex", project: "/work/agentcouch", repo: "/work/agentcouch", title });

describe("a project's page", () => {
  it("lists the sessions with open issues, and the rest only when asked", () => {
    useBoard.setState({
      sessions: [codex("codex:busy", "Find new users"), codex("codex:quiet", "Watch prod")],
      findings: [finding("f1", "codex:busy", "A bug", { source: "codex" })],
    });
    useNav.setState({ page: "project", project: "codex:/work/agentcouch" });
    render(<ProjectPage />);
    const lists = () => screen.getAllByRole("list");
    expect(lists()).toHaveLength(1);
    expect(within(lists()[0]).getByText("Find new users")).toBeInTheDocument();
    expect(screen.queryByText("Watch prod")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show 1 session without open issues" }));
    expect(within(lists()[1]).getByText("Watch prod")).toBeInTheDocument();
  });
});
