import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { SensorModel } from "./providers";

describe("the model's Test", () => {
  it("says what went wrong in the error's own words", async () => {
    vi.spyOn(api, "connections").mockRejectedValue(new Error("Not now"));
    vi.spyOn(api, "checkModel").mockRejectedValue(new Error("OpenRouter rejected this API key"));
    render(<SensorModel model={{ provider: "openrouter", model: "x/y" }} onChange={async () => undefined} />);
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    expect(await screen.findByText("OpenRouter rejected this API key")).toBeInTheDocument();
    expect(screen.queryByText(/^Error:/)).toBeNull();
  });
});
