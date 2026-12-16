import { create } from "zustand";
import { api } from "@/lib/api";
import { engineReady } from "@/lib/transport";
import type { SensorState, Settings } from "@/lib/types";
import { errorMessage } from "@/lib/utils";
import { sessionLabel } from "./format";
import { notify } from "./notify";

/** How long a poll waits for the engine before it's given up. */
const POLL_TIMEOUT_MS = 10_000;

/** The state poll under way, and the state it last put on the page. */
const polls = { running: false, last: "" };

/** Saves under way, and how many began: polls of the state step aside for them. */
const saves: { queue: Promise<unknown>; pending: number; count: number } = {
  queue: Promise.resolve(),
  pending: 0,
  count: 0,
};

/** The engine's state, polled while the window is in front, and changes to Sensor's settings. */
export const useSensor = create<{
  state: SensorState | null;
  error: string | null;
  refresh: () => Promise<void>;
  save: (changes: Partial<Settings>) => Promise<Settings>;
}>((set, get) => ({
  state: null,
  error: null,
  refresh: async () => {
    // One poll at a time: a slow engine doesn't pile them up.
    if (polls.running) return;
    polls.running = true;
    const started = saves.count;
    try {
      // A first launch can take a while to start the engine; once it answers, a poll it doesn't
      // answer in time is given up, so the next one goes.
      await engineReady();
      const state = await answered((signal) => api.state(signal), POLL_TIMEOUT_MS);
      // The same state as last time changes nothing, so nothing on the page renders again.
      const text = JSON.stringify(state);
      // A poll that began before a save, or lands while one is on its way, would put back the
      // settings as they were.
      if (started === saves.count && !saves.pending && (text !== polls.last || get().error)) {
        polls.last = text;
        set({ state, error: null });
      }
      reportRuns(state);
    } catch (error) {
      polls.last = "";
      set({ error: errorMessage(error) });
    } finally {
      polls.running = false;
    }
  },
  save: (changes) => {
    // Shown at once, and sent one after another, each with every change made before it.
    saves.count += 1;
    saves.pending += 1;
    // The page now differs from what the last poll brought: the next poll puts the engine's state
    // back even when it hasn't changed, as when it refuses this.
    polls.last = "";
    set((state) => ({
      state: state.state
        ? { ...state.state, settings: { ...state.state.settings, ...changes } }
        : state.state,
    }));
    const run = saves.queue.then(async () => {
      const current = get().state?.settings ?? (await api.settings());
      return api.saveSettings({ ...current, ...changes });
    });
    saves.queue = run.catch(() => undefined);
    return run
      .then((settings) => {
        set((state) => ({ state: state.state ? { ...state.state, settings } : state.state }));
        return settings;
      })
      .finally(() => {
        saves.pending -= 1;
        saves.count += 1;
      })
      .catch(async (error: unknown) => {
        // What was shown at once didn't stick: back to what the engine has.
        await get().refresh();
        throw error;
      });
  },
}));

/** Now, moved on every half minute while the window shows, so "active 5 min ago" keeps up while
 * nothing else on the page changes. */
export const useClock = create<{ now: number }>(() => ({ now: Date.now() }));

export function useNow(): number {
  return useClock((clock) => clock.now);
}

/** Runs seen working, and prompts seen waiting for a turn to end, by session and start: each is
 * reported once, when it ends. */
const working = new Set<string>();

/** Sessions a fix was sent to from here, and when: the run it started is reported even when it
 * ended before a poll saw it working, or while the window was hidden. */
const sent = new Map<string, number>();

/** Notes that a fix is being sent to the session now. */
export function expectRun(session: string, since = Date.now()) {
  sent.set(session, since);
}

/** Says how a fix Sensor started without a window ended (done, or why it stopped), and what
 * became of one that waited for an open session's turn to end: its agent has it, or the session
 * closed first. Only those seen while under way, or started by a send from here, are reported, so
 * opening the window doesn't repeat old news. */
export function reportRuns(state: SensorState) {
  for (const run of state.runs) {
    const key = `${run.session}|${run.started_at}`;
    if (run.status === "running" || run.status === "queued") {
      working.add(key);
      continue;
    }
    const since = sent.get(run.session);
    const expected = since !== undefined && Date.parse(run.started_at) >= since;
    if (!working.delete(key) && !expected) continue;
    if (expected) sent.delete(run.session);
    const session = state.sessions.find((item) => item.id === run.session);
    const name = session ? sessionLabel(session.title, session.project, session.branch).name : "the session";
    if (run.status === "done") notify.success(`${run.agent} finished the fix in ${name}.`);
    else if (run.status === "sent") notify.success(`${run.agent} is working on the fix in ${name}.`);
    else if (run.status === "unsent") notify.error(`Not sent to ${name}. ${run.detail}`);
    else notify.error(`${run.agent} stopped in ${name}: ${run.detail}`);
  }
}

/** What `work` gives, or an error once `ms` pass without it; the request is cancelled then. */
async function answered<T>(work: (signal: AbortSignal) => Promise<T>, ms: number): Promise<T> {
  const controller = new AbortController();
  let timer = 0;
  const late = new Promise<never>((_, reject) => {
    timer = window.setTimeout(() => {
      controller.abort();
      reject(new Error("Open Bot Police's engine isn't answering."));
    }, ms);
  });
  try {
    return await Promise.race([work(controller.signal), late]);
  } finally {
    window.clearTimeout(timer);
  }
}
