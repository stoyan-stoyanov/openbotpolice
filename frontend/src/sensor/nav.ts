import { create } from "zustand";
import { findSession } from "./board";
import { useFilters } from "./filters";
import { projectKey } from "./grouping";

export type Page = "home" | "project" | "session" | "issue" | "settings";
export type Section = "general" | "model" | "sources" | "review" | "notifications" | "analytics" | "about";

/** Where the user is: the overview, a project's sessions (with one agent: `project` is the sidebar
 * item's key), a session's issues, one issue, or Settings; and where Back goes from each. */
export const useNav = create<{
  page: Page;
  section: Section;
  project: string | null;
  session: string | null;
  issue: string | null;
  previous: Page;
  open: (page: Page) => void;
  openSection: (section: Section) => void;
  openProject: (project: string) => void;
  openSession: (session: string, issue?: string) => void;
  openIssue: (issue: string) => void;
  back: () => void;
  /** After a reset: Back from Settings goes to the overview, as nothing else is left. */
  forget: () => void;
}>((set, get) => {
  /** Any page but Settings opened while searching ends the search: its results would stay over
   * the page. */
  const change: typeof set = (next) => {
    set(next);
    if (get().page !== "settings" && useFilters.getState().query) useFilters.getState().set({ query: "" });
  };
  return {
    page: "home",
    section: "general",
    project: null,
    session: null,
    issue: null,
    previous: "home",
    open: (page) =>
      change((state) => ({
        page,
        previous: page === "settings" && state.page !== "settings" ? state.page : state.previous,
      })),
    openSection: (section) =>
      change((state) => ({
        page: "settings",
        section,
        previous: state.page === "settings" ? state.previous : state.page,
      })),
    openProject: (project) => change({ page: "project", project }),
    openSession: (session, issue) => {
      const known = findSession(session);
      change((state) => ({
        page: issue ? "issue" : "session",
        session,
        issue: issue ?? null,
        project: known ? projectKey(known) : state.project,
      }));
    },
    openIssue: (issue) => change({ page: "issue", issue }),
    back: () => {
      const { page, previous, session } = get();
      // Back to where the user was, a search with its results included.
      if (page === "settings") set({ page: previous });
      else if (page === "issue") change({ page: "session" });
      else if (page === "session") {
        // The session's project as the board knows it now: one opened from a notification may not
        // have been on the board when it was opened.
        const known = findSession(session);
        change(known ? { page: "project", project: projectKey(known) } : { page: "home" });
      } else if (page === "project") change({ page: "home" });
    },
    forget: () => change({ page: "settings", previous: "home", project: null, session: null, issue: null }),
  };
});
