import { useSyncExternalStore } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { Update } from "@tauri-apps/plugin-updater";
import { has } from "@/lib/platform";

/** Where the installed app stands against the newest published release. */
export type UpdateState =
  | { status: "idle" | "checking" | "current"; version?: string }
  | { status: "available" | "installing" | "ready"; version?: string; next: string; notes?: string }
  | { status: "error"; version?: string; error: string };

const CHECK_EVERY_MS = 6 * 60 * 60 * 1000;
let state: UpdateState = { status: "idle" };
let pending: Update | null = null;
let inFlight: Promise<void> | null = null;
const listeners = new Set<() => void>();

function set(next: UpdateState) {
  state = { ...next, version: next.version ?? state.version };
  listeners.forEach((listener) => listener());
}

/** Only the packaged app updates itself, and on Linux only the AppImage (`has.updates`). */
const updatable = () => has.updates() && !import.meta.env.DEV;

export function checkForUpdate(): Promise<void> {
  if (!updatable() || state.status === "installing" || state.status === "ready") return Promise.resolve();
  if (inFlight) return inFlight;
  const found = state.status === "available" ? state : null;
  set({ status: "checking" });
  const run = (async () => {
    try {
      const [{ check }, { getVersion }] = await Promise.all([
        import("@tauri-apps/plugin-updater"),
        import("@tauri-apps/api/app"),
      ]);
      const version = await getVersion();
      const next = await check();
      if (state.status === "installing" || state.status === "ready") return;
      pending = next;
      set(
        pending
          ? { status: "available", version, next: pending.version, notes: pending.body }
          : { status: "current", version },
      );
    } catch (error) {
      if (state.status === "installing" || state.status === "ready") return;
      // A re-check that fails (offline, say) leaves an already-found update installable.
      set(
        found && pending
          ? found
          : { status: "error", error: error instanceof Error ? error.message : String(error) },
      );
    } finally {
      inFlight = null;
    }
  })();
  inFlight = run;
  return run;
}

/** Download and install the update, then restart through the normal exit path. */
export async function installUpdate() {
  if (!pending || state.status !== "available") return;
  const next = state.next;
  set({ status: "installing", next });
  try {
    await pending.downloadAndInstall();
    set({ status: "ready", next });
    await restartToUpdate();
  } catch (error) {
    set({ status: "error", error: error instanceof Error ? error.message : String(error) });
  }
}

export const restartToUpdate = () => invoke("restart_app");

let started = false;
/** Check shortly after launch and then a few times a day. */
export function startUpdateChecks() {
  if (started || !updatable()) return;
  started = true;
  setTimeout(() => void checkForUpdate(), 10_000);
  setInterval(() => void checkForUpdate(), CHECK_EVERY_MS);
}

export function useAppUpdate() {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => state,
  );
}
