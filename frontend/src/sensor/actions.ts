import { useState } from "react";
import { api } from "@/lib/api";
import type { Finding, Schemas } from "@/lib/types";
import { errorMessage } from "@/lib/utils";
import { agentName } from "./agents";
import { notify } from "./notify";
import { findingMarkdown, fixAllPrompt, fixPrompt } from "./prompts";
import { expectRun } from "./store";

/** Puts text on the clipboard, and says so, or why not. */
async function copy(text: string, done: string) {
  try {
    await navigator.clipboard.writeText(text);
    notify.success(done);
  } catch (error) {
    notify.error(`Couldn't copy it: ${errorMessage(error)}`);
  }
}

/** What the engine did with a prompt, said to the user. True when the session has it, or gets it
 * as soon as it can take it; a prompt with nowhere to go is only said so. */
function reported(result: Schemas["SendResult"]): boolean {
  if (result.status === "failed") {
    notify.error(result.detail);
    return false;
  }
  notify.success(result.detail);
  return true;
}

/** What can be done with one issue: send its fix to the agent, at the click, ignore it or reopen
 * it. An issue counts as sent only once the engine took its prompt for the session. */
export function useIssueActions(
  finding: Finding,
  onChange: (finding: Finding) => void,
  onSent: (id: string) => void,
) {
  const [busy, setBusy] = useState(false);
  const agent = agentName(finding.source);
  const act = (action: "ignore" | "reopen") => {
    setBusy(true);
    void api[action](finding.id)
      .then(onChange)
      .catch((error: unknown) => notify.error(errorMessage(error)))
      .finally(() => setBusy(false));
  };
  // The engine decides how: an open session takes the prompt where it's open, once its turn is
  // over; a closed one is run with it.
  const send = () => {
    setBusy(true);
    // Before it goes: a run that ends at once is still reported.
    expectRun(finding.session);
    void api
      .send(finding.id, fixPrompt(finding))
      .then((result) => {
        if (reported(result)) onSent(finding.id);
      })
      .catch((error: unknown) => notify.error(errorMessage(error)))
      .finally(() => setBusy(false));
  };
  return {
    busy,
    agent,
    ignore: () => act("ignore"),
    reopen: () => act("reopen"),
    copyMarkdown: () => void copy(findingMarkdown(finding), "Copied as Markdown"),
    send,
  };
}

/** Fix all: a session's open issues in one prompt, sent into the session at the click. `busy` is
 * the session it's being sent to. */
export function useFixAll(onSent: (ids: string[]) => void) {
  const [busy, setBusy] = useState<string | null>(null);
  return {
    busy,
    /** Sends the fixes for these issues of the session, in this order. */
    send: (session: string, open: Finding[]) => {
      if (!open.length) return;
      setBusy(session);
      expectRun(session);
      void api
        // A list's issues come without their evidence, which the prompt quotes.
        .findings({ session, status: "open" })
        .then((full) => {
          const whole = open.flatMap((item) => full.filter((found) => found.id === item.id));
          if (!whole.length) throw new Error("These issues aren't open any more.");
          const ids = whole.map((finding) => finding.id);
          return api.sendAll(session, fixAllPrompt(whole), ids).then((result) => {
            if (reported(result)) onSent(ids);
          });
        })
        .catch((error: unknown) => notify.error(errorMessage(error)))
        .finally(() => setBusy(null));
    },
  };
}
