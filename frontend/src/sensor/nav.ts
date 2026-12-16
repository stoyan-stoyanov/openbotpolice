import { create } from "zustand";
import { findSession } from "./board";
import { useFilters } from "./filters";
import { projectKey } from "./grouping";

export type Page = "home" | "project" | "issue" | "settings";
export type Section = "general" | "model" | "sources" | "review" | "notifications" | "analytics" | "about";

/** Where the user is: the overview, a project's sessions and their issues (with one agent:
 * `project` is the sidebar item's key), one issue, or Settings; and where Back goes from each. A
 * session has no page of its own: its issues are listed under it, and each opens at a click. */
export const useNav = create<{
  page: Page;
  section: Section;
  project: string | null;
  session: string | null;
  issue: string | null;
  previous: Page;
  /** The list the open issue was opened from, which Back returns to. */
  from: "home" | "project";
  open: (page: Page) => void;
  openSection: (section: Section) => void;
  openProject: (project: string) => void;
  /** A session where its issues are listed: its project's page. */
  showSession: (session: string) => void;
  /** An issue's page: of `session`, or of the session whose issue is open now. */
  openIssue: (issue: string, session?: string) => void;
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
    from: "project",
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
    openProject: (project) => change({ page: "project", project, session: null }),
    showSession: (session) => {
      const known = findSession(session);
      change((state) => {
        const project = known ? projectKey(known) : state.project;
        return { page: project ? "project" : "home", project, session, issue: null };
      });
    },
    openIssue: (issue, session) => {
      const known = session ? findSession(session) : undefined;
      change((state) => ({
        page: "issue",
        issue,
        session: session ?? state.session,
        project: known ? projectKey(known) : state.project,
        // From one issue to the next, Back still goes to the list the first was opened from.
        from: state.page === "issue" ? state.from : state.page === "home" ? "home" : "project",
      }));
    },
    back: () => {
      const { page, previous, session, from } = get();
      // Back to where the user was, a search with its results included.
      if (page === "settings") set({ page: previous });
      else if (page === "issue") {
        // The session's project as the board knows it now: one opened from a notification may not
        // have been on the board when it was opened.
        const known = findSession(session);
        change(
          from === "project" && known ? { page: "project", project: projectKey(known) } : { page: "home" },
        );
      } else if (page === "project") change({ page: "home" });
    },
    forget: () => change({ page: "settings", previous: "home", project: null, session: null, issue: null }),
  };
});
