import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { project, settings, state } from "@/test/fixture";
import { SourcesSection } from "./sources";
import { useSensor } from "../store";

beforeEach(() => useSensor.setState({ state: state() }));

describe("a project's switch", () => {
  it("says why when the engine refuses it", async () => {
    vi.spyOn(api, "projects").mockResolvedValue([project("/work/billing", "/work/billing")]);
    vi.spyOn(api, "setProjects").mockRejectedValue(new Error("Sensor couldn't save the projects."));
    render(<SourcesSection settings={settings} />);
    fireEvent.click(await screen.findByRole("switch", { name: "Watch billing" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Sensor couldn't save the projects.");
    expect(screen.getByRole("switch", { name: "Watch billing" })).toBeChecked();
  });
});
