import { invoke } from "@tauri-apps/api/core";
import { useEffect, useId, useRef } from "react";
import { has } from "@/lib/platform";

export type Command =
  | "settings"
  | "find"
  | "back"
  | "overview"
  | "send"
  | "copy-prompt"
  | "copy-markdown"
  | "ignore"
  | "reopen"
  | "previous"
  | "next"
  | "sidebar";
export type Flags = Partial<Record<Command, boolean>>;
type Entry = { enabled: Flags; run: (command: Command) => void };

// Every part of the page that has commands, by its id: the menu shows what any of them can do.
const entries = new Map<string, Entry>();
let listening = false;

function push() {
  if (!has.menuBar() || !document.hasFocus()) return;
  const enabled: Flags = {};
  for (const entry of entries.values())
    Object.assign(enabled, Object.fromEntries(Object.entries(entry.enabled).filter(([, on]) => on)));
  void invoke("set_menu", { enabled }).catch(() => undefined);
}

function listen() {
  if (listening || !has.menuBar()) return;
  listening = true;
  void import("@tauri-apps/api/webviewWindow").then(({ getCurrentWebviewWindow }) => {
    const window = getCurrentWebviewWindow();
    void window.listen<Command>("menu", ({ payload }) =>
      [...entries.values()].find((entry) => entry.enabled[payload])?.run(payload),
    );
    void window.onFocusChanged(({ payload: focused }) => focused && push());
  });
}

/** A part of the page's commands in the menu bar: which apply now, and what they do. The menu
 * follows the window in front. */
export function useMenu(enabled: Flags, run: (command: Command) => void) {
  const id = useId();
  const latest = useRef(run);
  useEffect(() => {
    latest.current = run;
  });
  const key = JSON.stringify(enabled);
  useEffect(() => {
    const enabled: Flags = JSON.parse(key);
    entries.set(id, { enabled, run: (command) => latest.current(command) });
    listen();
    push();
    return () => {
      entries.delete(id);
      push();
    };
  }, [id, key]);
}
