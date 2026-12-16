import { useEffect, useState } from "react";
import { create } from "zustand";
import { api } from "@/lib/api";
import type { Finding, Session } from "@/lib/types";
import { useSensor } from "./store";

// Loads begun, so one that answers after a later one doesn't put older data back.
const loads = { findings: 0, sessions: 0, older: 0 };

/** How far back the sidebar and the overview look. */
const WEEK_DAYS = 7;
/** How far back search looks, and the pages it opens: a result older than the week still shows. */
export const OLDER_DAYS = 90;
/** Enough for every session of those months: the engine answers 200 unless asked. */
export const OLDER_LIMIT = 20_000;

/** The issues among these as sent just now: shown at once, before the engine's own time for it is
 * loaded. */
function sentNow(findings: Finding[], ids: string[]): Finding[] {
  const sent = new Date().toISOString();
  return findings.map((item) => (ids.includes(item.id) ? { ...item, sent } : item));
}

/** The last week's sessions and every open issue, which the sidebar and the overview both show,
 * loaded once for both, issues without what only their own page shows; and the last months'
 * sessions, once search or a page needs one from before the week. */
export const useBoard = create<{
  sessions: Session[];
  findings: Finding[];
  older: Session[] | null;
  load: () => Promise<void>;
  loadFindings: () => Promise<void>;
  loadSessions: () => Promise<void>;
  loadOlder: () => Promise<Session[]>;
  replace: (finding: Finding) => void;
  markSent: (ids: string[]) => void;
}>((set, get) => ({
  sessions: [],
  findings: [],
  older: null,
  load: async () => {
    await Promise.all([get().loadFindings(), get().loadSessions()]);
  },
  loadFindings: async () => {
    const load = ++loads.findings;
    const findings = await api.findings({ status: "open", brief: true });
    if (load === loads.findings) set({ findings });
  },
  loadSessions: async () => {
    const load = ++loads.sessions;
    const sessions = await api.sessions(WEEK_DAYS);
    if (load === loads.sessions) set({ sessions });
  },
  loadOlder: async () => {
    const load = ++loads.older;
    const older = await api.sessions(OLDER_DAYS, OLDER_LIMIT);
    if (load === loads.older) set({ older });
    return older;
  },
  replace: (finding) =>
    set((state) => ({ findings: state.findings.map((item) => (item.id === finding.id ? finding : item)) })),
  markSent: (ids) => set((state) => ({ findings: sentNow(state.findings, ids) })),
}));

/** The first of the lists to have the session: the engine's latest, the week's, then the months
 * before when search loaded them. */
function pick(id: string | null, lists: (Session[] | null | undefined)[]): Session | undefined {
  for (const list of lists) {
    const found = list?.find((item) => item.id === id);
    if (found) return found;
  }
  return undefined;
}

/** A session Sensor knows of, by id. */
export function findSession(id: string | null): Session | undefined {
  const { sessions, older } = useBoard.getState();
  return pick(id, [useSensor.getState().state?.sessions, sessions, older]);
}

/** A session Sensor knows of, by id, kept up to date. */
export function useSession(id: string | null): Session | undefined {
  // The store's own lists: a new empty one on each render would render forever.
  const live = useSensor((store) => store.state?.sessions);
  const sessions = useBoard((state) => state.sessions);
  const older = useBoard((state) => state.older);
  return pick(id, [live, sessions, older]);
}

/** Loads the months before the week, once a page needs a session or a project from then. */
export function useLoadOlder(needed: boolean) {
  useEffect(() => {
    if (needed)
      void useBoard
        .getState()
        .loadOlder()
        .catch(() => undefined);
  }, [needed]);
}

/** Where an open issue stands with its agent: not sent to it; sent, by Send, Fix all or Steering,
 * and the agent's work on it isn't over; or sent and still open after the agent came to rest with
 * everything reviewed, so it wasn't fixed. */
export type SentState = "unsent" | "sent" | "unfixed";

export function sentState(finding: Finding, session: Session | undefined): SentState {
  if (!finding.sent) return "unsent";
  const rested = session?.rested;
  return rested && Date.parse(rested) > Date.parse(finding.sent) ? "unfixed" : "sent";
}

/** Several sessions' issues, every status, as a list shows them (without what only an issue's own
 * page shows): loaded again whenever the engine's counts change or it sends one. Null until they
 * are loaded, and when they couldn't be: the open ones are on the board all the same. */
export function useSessionsIssues(sessions: string[]) {
  const counts = useSensor((store) => JSON.stringify(store.state?.counts ?? {}));
  const sends = useSensor((store) => store.state?.sends ?? 0);
  const key = sessions.join("\n");
  const [loaded, setLoaded] = useState<{ key: string; findings: Finding[] } | null>(null);
  useEffect(() => {
    if (!key) return;
    let cancelled = false;
    void Promise.all(
      key
        .split("\n")
        .map((session) =>
          api
            .findings({ session, brief: true })
            .then((found) => found.filter((item) => item.session === session)),
        ),
    )
      .then((lists) => !cancelled && setLoaded({ key, findings: lists.flat() }))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [key, counts, sends]);
  const markSent = (ids: string[]) => {
    setLoaded((state) => state && { ...state, findings: sentNow(state.findings, ids) });
    useBoard.getState().markSent(ids);
  };
  return { findings: loaded && loaded.key === key ? loaded.findings : null, markSent };
}

/** One session's issues, every status, loaded again whenever the engine's counts change or it sends
 * one. Kept with the session they're for, so another session's never show while this one loads; a
 * failed load says so, rather than looking like a session with no issues. */
export function useSessionIssues(session: string | null) {
  const counts = useSensor((store) => JSON.stringify(store.state?.counts ?? {}));
  const sends = useSensor((store) => store.state?.sends ?? 0);
  const [loaded, setLoaded] = useState<{ session: string; findings: Finding[] | null } | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!session) return;
    let cancelled = false;
    void api
      .findings({ session })
      .then((found) => !cancelled && setLoaded({ session, findings: found }))
      .catch(() => !cancelled && setLoaded({ session, findings: null }));
    return () => {
      cancelled = true;
    };
  }, [session, counts, sends, attempt]);
  const mine = loaded && loaded.session === session ? loaded : null;
  const replace = (finding: Finding) => {
    setLoaded(
      (state) =>
        state && {
          ...state,
          findings: state.findings?.map((item) => (item.id === finding.id ? finding : item)) ?? null,
        },
    );
    useBoard.getState().replace(finding);
  };
  const markSent = (ids: string[]) => {
    setLoaded((state) => state && { ...state, findings: state.findings && sentNow(state.findings, ids) });
    useBoard.getState().markSent(ids);
  };
  return {
    findings: mine?.findings ?? null,
    failed: Boolean(mine && mine.findings === null),
    retry: () => setAttempt((count) => count + 1),
    replace,
    markSent,
  };
}
