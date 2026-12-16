import { describe, expect, it } from "vitest";
import { finding, iso, session } from "@/test/fixture";
import { sentState } from "./board";
import { cost, issueState } from "./format";

describe("costs", () => {
  it("never shows a review without a price as free", () => {
    expect(cost({ value: null, known: 0 }, 3).value).toBe("No price");
    expect(cost({ value: 0.25, known: 1 }, 3)).toEqual({
      value: "$0.25",
      detail: "Priced for 1 of 3 reviews",
    });
  });
});

describe("where an issue stands", () => {
  const now = Date.now();
  const open = finding("f1", "claude:s1", "A bug", { created_at: iso(5 * 60_000) });
  const sent = { ...open, sent: iso(60_000) };

  it("is when it was found, until it's sent", () => {
    expect(sentState(open, session("claude:s1", { rested: iso(0) }))).toBe("unsent");
    expect(issueState(open, now)).toBe("5 min ago");
  });

  it("is sent while its agent has it: working, or not known to have stopped", () => {
    expect(sentState(sent, undefined)).toBe("sent");
    expect(sentState(sent, session("claude:s1"))).toBe("sent");
    // At rest since before it went: that rest says nothing about it.
    expect(sentState(sent, session("claude:s1", { rested: iso(120_000) }))).toBe("sent");
    expect(issueState(sent, now, "sent")).toBe("Sent");
  });

  it("is not fixed once its agent came to rest after it and it's still open", () => {
    expect(sentState(sent, session("claude:s1", { rested: iso(1_000) }))).toBe("unfixed");
    expect(issueState(sent, now, "unfixed")).toBe("Not fixed");
  });

  it("is fixed or ignored whatever was sent", () => {
    expect(issueState({ ...sent, status: "resolved" }, now, "unfixed")).toBe("Fixed");
    expect(issueState({ ...sent, status: "ignored" }, now, "sent")).toBe("Ignored");
  });
});
