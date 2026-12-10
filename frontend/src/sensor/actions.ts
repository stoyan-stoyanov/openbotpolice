import { useState } from "react";
import { api } from "@/lib/api";
import type { Finding, Schemas } from "@/lib/types";
import { errorMessage } from "@/lib/utils";
import { agentName, copiesInUse } from "./agents";
import { notify } from "./notify";
import { findingMarkdown, fixAllPrompt, fixPrompt } from "./prompts";
import { expectRun } from "./store";

/** Puts text on the clipboard; true once it's there. Says so, or why not. */
export async function copy(text: string, done: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    notify.success(done);
    return true;
  } catch (error) {
    notify.error(`Couldn't copy it: ${errorMessage(error)}`);
    return false;
  }
}

/** What the engine did with a prompt, said to the user; a prompt it didn't deliver goes on the
 * clipboard to paste. True when it reached the session, or is on the clipboard to be pasted. */
async function reported(result: Schemas["SendResult"], prompt: string): Promise<boolean> {
  if (result.status === "started" || result.status === "queued") {
    notify.success(result.detail);
    return true;
  }
  const copied = await navigator.clipboard.writeText(prompt).then(
    () => true,
    () => false,
  );
  if (result.status === "copy" && copied) {
    notify.info(result.detail);
    return true;
  }
  notify.error(
    result.status === "copy"
      ? "Open Bot Police couldn't send it or copy it. Use More › Copy fix prompt."
      : `${result.detail}${copied ? " The prompt was copied." : ""}`,
  );
  return false;
}

/** What can be done with one issue: send its fix to the agent (shown first), copy it, ignore it or
 * reopen it. A session in use of an agent that copies takes no second process: its fix is copied
 * instead. An issue counts as sent only once its prompt reached the session or the clipboard. */
export function useIssueActions(
  finding: Finding,
  sessionInUse: boolean,
  onChange: (finding: Finding) => void,
  onSent: (id: string) => void,
) {
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const agent = agentName(finding.source);
  const prompt = fixPrompt(finding);
  const copies = sessionInUse && copiesInUse(finding.source);
  const pasteIt = `Copied. Paste it into ${agent} to fix it.`;
  const act = (action: "ignore" | "reopen") => {
    setBusy(true);
    void api[action](finding.id)
      .then(onChange)
      .catch((error: unknown) => notify.error(errorMessage(error)))
      .finally(() => setBusy(false));
  };
  // The engine decides: a session in use gets the prompt copied, and one in the Claude app opens
  // there too.
  const send = () => {
    setBusy(true);
    // Before it goes: a run that ends at once is still reported.
    expectRun(finding.session);
    void api
      .send(finding.id, prompt)
      .then(async (result) => {
        setConfirming(false);
        if (await reported(result, prompt)) onSent(finding.id);
      })
      .catch((error: unknown) => notify.error(errorMessage(error)))
      .finally(() => setBusy(false));
  };
  return {
    busy,
    confirming,
    setConfirming,
    agent,
    prompt,
    copies,
    ignore: () => act("ignore"),
    reopen: () => act("reopen"),
    copyPrompt: () => void copy(prompt, pasteIt),
    copyMarkdown: () => void copy(findingMarkdown(finding), "Copied as Markdown"),
    /** Copies the prompt shown in place of sending it: sent, once it's on the clipboard. */
    copyInstead: () =>
      void copy(prompt, pasteIt).then((ok) => {
        if (!ok) return;
        setConfirming(false);
        onSent(finding.id);
      }),
    send,
    /** The one thing to do: show the prompt, send it once shown, or copy it. */
    primary: () => {
      if (confirming || copies) send();
      else setConfirming(true);
    },
  };
}

/** Fix all: every open issue of a session in one prompt, shown first, then sent into the session
 * (or copied, when the session is in use and its agent copies). The prompt is fixed when it's shown,
 * so what goes out is what the user read, however the list changes meanwhile. */
export function useFixAll(session: string, sessionInUse: boolean, onSent: (ids: string[]) => void) {
  const [busy, setBusy] = useState(false);
  const [shown, setShown] = useState<{ prompt: string; ids: string[]; agent: string } | null>(null);
  const done = (ids: string[]) => {
    setShown(null);
    onSent(ids);
  };
  const deliver = (prompt: string, ids: string[]) => {
    setBusy(true);
    expectRun(session);
    void api
      .sendAll(session, prompt)
      .then(async (result) => {
        if (await reported(result, prompt)) done(ids);
        else setShown(null);
      })
      .catch((error: unknown) => notify.error(errorMessage(error)))
      .finally(() => setBusy(false));
  };
  return {
    busy,
    shown,
    cancel: () => setShown(null),
    /** Shows the prompt for these issues, or copies it straight away for a session in use. */
    start: (open: Finding[]) => {
      if (!open.length) return;
      const agent = agentName(open[0].source);
      const prompt = fixAllPrompt(open);
      const ids = open.map((finding) => finding.id);
      if (sessionInUse && copiesInUse(open[0].source)) deliver(prompt, ids);
      else setShown({ prompt, ids, agent });
    },
    copyInstead: () => {
      if (!shown) return;
      void copy(shown.prompt, `Copied. Paste it into ${shown.agent} to fix them.`).then(
        (ok) => ok && done(shown.ids),
      );
    },
    send: () => shown && deliver(shown.prompt, shown.ids),
  };
}
