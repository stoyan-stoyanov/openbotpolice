import { ChevronRight, SearchX } from "lucide-react";
import { Fragment, useDeferredValue, useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import type { Finding, Session } from "@/lib/types";
import { OLDER_LIMIT, sentState, useBoard, useSession } from "./board";
import { CATEGORIES } from "./categories";
import { SEARCH_SUBMIT } from "./chrome";
import { useFilters } from "./filters";
import { IssueIcon, SeverityIcon } from "./finding";
import { issueState, placeName, projectTitle, sessionLabel, timeAgo } from "./format";
import { searchTree, type ProjectHit, type SessionHit } from "./grouping";
import { useNav } from "./nav";
import { AgentTag } from "./parts";
import { ListRow } from "./rows";
import { useNow } from "./store";

/** The text with every part that matches the query marked. */
export function Highlight({ text, query }: { text: string; query: string }) {
  const needle = query.trim().toLowerCase();
  const lower = text.toLowerCase();
  // Marked only where lower-casing kept the length, so the marks line up with the text.
  if (!needle || lower.length !== text.length) return <>{text}</>;
  const parts: ReactNode[] = [];
  let at = 0;
  for (let found = lower.indexOf(needle); found !== -1; found = lower.indexOf(needle, at)) {
    parts.push(text.slice(at, found), <mark key={found}>{text.slice(found, found + needle.length)}</mark>);
    at = found + needle.length;
  }
  parts.push(text.slice(at));
  return <>{parts}</>;
}

/** Sessions from the last months and issues of every status, for search: the board's at once,
 * then the rest once loaded. The sessions stay with the board, for the pages a result opens. */
function useSearchData() {
  const boardSessions = useBoard((state) => state.sessions);
  const boardFindings = useBoard((state) => state.findings);
  const [loaded, setLoaded] = useState<{ sessions: Session[]; findings: Finding[] } | null>(null);
  useEffect(() => {
    let cancelled = false;
    // Titles are all search reads: issues without their evidence are a tenth of the size.
    void Promise.all([useBoard.getState().loadOlder(), api.findings({ brief: true, limit: OLDER_LIMIT })])
      .then(([sessions, findings]) => !cancelled && setLoaded({ sessions, findings }))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);
  return loaded ?? { sessions: boardSessions, findings: boardFindings };
}

/** Opens what a result points to, and ends the search. */
function useOpen() {
  const nav = useNav();
  const clear = () => useFilters.getState().set({ query: "" });
  return {
    project: (key: string) => {
      clear();
      nav.openProject(key);
    },
    /** A session's issue; or the session itself, where its issues are listed. */
    session: (id: string, issue?: string) => {
      clear();
      if (issue) nav.openIssue(issue, id);
      else nav.showSession(id);
    },
  };
}

/** How many rows show before "Show all": enough to find most things, few enough to type fast. */
const SHOWN = 60;

/** The tree cut to its first `limit` rows, projects counted too; and whether anything was left. */
function firstRows(tree: ProjectHit[], limit: number): { tree: ProjectHit[]; cut: boolean } {
  let left = limit;
  const kept: ProjectHit[] = [];
  for (const project of tree) {
    if (left <= 0) return { tree: kept, cut: true };
    left -= 1;
    const sessions: SessionHit[] = [];
    for (const hit of project.sessions) {
      if (left <= 0) break;
      left -= 1;
      const issues = hit.issues.slice(0, Math.max(left, 0));
      left -= issues.length;
      sessions.push({ ...hit, issues });
    }
    kept.push({ ...project, sessions });
  }
  const total = tree.reduce(
    (sum, project) => sum + 1 + project.sessions.reduce((n, hit) => n + 1 + hit.issues.length, 0),
    0,
  );
  return { tree: kept, cut: total > limit };
}

/** The first result, which Return opens. */
function openFirst(tree: ProjectHit[], open: ReturnType<typeof useOpen>) {
  const [project] = tree;
  if (!project) return;
  if (project.matched) return open.project(project.key);
  const [hit] = project.sessions;
  if (hit) open.session(hit.session.id, hit.matched ? undefined : hit.issues[0]?.id);
}

/** Search results in place of the page: projects, their sessions, and their issues, with what
 * matched marked. */
export function SearchResults() {
  const typed = useFilters((state) => state.query);
  // Typing stays quick: the results follow a moment behind on a long list.
  const query = useDeferredValue(typed);
  const { sessions, findings } = useSearchData();
  const open = useOpen();
  const [all, setAll] = useState<string | null>(null);
  const whole = useMemo(() => searchTree(sessions, findings, query), [sessions, findings, query]);
  const { tree, cut } = useMemo(
    () => (all === query ? { tree: whole, cut: false } : firstRows(whole, SHOWN)),
    [whole, all, query],
  );
  useEffect(() => {
    // From what's typed now: the results on screen may still be the previous text's.
    const submit = () => openFirst(searchTree(sessions, findings, useFilters.getState().query), open);
    window.addEventListener(SEARCH_SUBMIT, submit);
    return () => window.removeEventListener(SEARCH_SUBMIT, submit);
  });
  const count = whole.reduce(
    (sum, project) => sum + project.sessions.reduce((n, hit) => n + hit.issues.length, 0),
    0,
  );
  return (
    <div className="sensor-scroll">
      <div className="sensor-page sensor-search-results">
        <h1 className="sensor-large-title">Search</h1>
        {tree.length ? (
          <>
            <p className="sensor-search-summary" role="status">
              {[
                `${whole.length} ${whole.length === 1 ? "project" : "projects"}`,
                count ? `${count} ${count === 1 ? "issue" : "issues"}` : "",
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
            {tree.map((project) => (
              <section key={project.key} className="sensor-section" aria-label={placeName(project.path)}>
                <h2 className="sensor-section-title">
                  <button
                    type="button"
                    className="sensor-section-link"
                    title={project.path}
                    onClick={() => open.project(project.key)}
                  >
                    <span className="truncate">
                      <Highlight text={projectTitle(project.path)} query={query} />
                    </span>
                    <AgentTag source={project.source} />
                    <ChevronRight aria-hidden="true" />
                  </button>
                </h2>
                {project.sessions.length ? (
                  <div className="sensor-list" role="list">
                    {project.sessions.map((hit) => (
                      <Fragment key={hit.session.id}>
                        <SessionHitRow hit={hit} query={query} onOpen={() => open.session(hit.session.id)} />
                        {hit.issues.map((finding) => (
                          <IssueHitRow
                            key={finding.id}
                            finding={finding}
                            query={query}
                            onOpen={() => open.session(hit.session.id, finding.id)}
                          />
                        ))}
                      </Fragment>
                    ))}
                  </div>
                ) : null}
              </section>
            ))}
            {cut ? (
              <button type="button" className="sensor-link sensor-search-more" onClick={() => setAll(query)}>
                Show all results
              </button>
            ) : null}
          </>
        ) : (
          <div className="sensor-empty">
            <SearchX aria-hidden="true" />
            <p>No results</p>
            <span>Nothing in your projects, sessions or issues matches “{query.trim()}”.</span>
          </div>
        )}
      </div>
    </div>
  );
}

function SessionHitRow({ hit, query, onOpen }: { hit: SessionHit; query: string; onOpen: () => void }) {
  const { session } = hit;
  const now = useNow();
  const { name } = sessionLabel(session.title, session.project, session.branch);
  const branch = session.title ? session.branch : "";
  return (
    <ListRow
      icon={<SeverityIcon severity={hit.worst?.severity ?? null} />}
      title={<Highlight text={name} query={query} />}
      detail={
        <>
          {branch ? (
            <>
              <Highlight text={branch} query={query} />
              {" · "}
            </>
          ) : null}
          {`active ${timeAgo(session.last_activity, now)}`}
        </>
      }
      onOpen={onOpen}
    />
  );
}

function IssueHitRow({ finding, query, onOpen }: { finding: Finding; query: string; onOpen: () => void }) {
  const now = useNow();
  const session = useSession(finding.session);
  return (
    <ListRow
      icon={<IssueIcon finding={finding} />}
      title={<Highlight text={finding.title} query={query} />}
      detail={`${CATEGORIES[finding.category].label} · ${issueState(finding, now, sentState(finding, session))}`}
      settled={finding.status !== "open"}
      nested
      onOpen={onOpen}
    />
  );
}
