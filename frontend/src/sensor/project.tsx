import { CircleCheck, Layers, Search, Send, TriangleAlert, X } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import type { Category, Finding, Session } from "@/lib/types";
import { useFixAll } from "./actions";
import { sentState, useBoard, useLoadOlder, useSessionsIssues } from "./board";
import { CATEGORIES, CATEGORY_IDS } from "./categories";
import { filtered, kept, useFilters } from "./filters";
import { projectTitle } from "./format";
import { byProject, ordered, rows } from "./grouping";
import { useNav } from "./nav";
import { AgentTag, BackBar, PopUp, Tile } from "./parts";
import { SessionIssues } from "./rows";

/** A category and how recent: the issues a project's page shows, kept between launches. */
function Controls() {
  const filters = useFilters();
  return (
    <div className="sensor-controls">
      <PopUp<Category | "all">
        label="Category"
        value={filters.category}
        options={[
          ["all", "All categories"],
          ...CATEGORY_IDS.map((key): [Category, string] => [key, CATEGORIES[key].label]),
        ]}
        onChange={(category) => filters.set({ category })}
      />
      <PopUp<0 | 1 | 7>
        label="Time"
        value={filters.days}
        options={[
          [0, "Any time"],
          [1, "Today"],
          [7, "Last 7 days"],
        ]}
        onChange={(days) => filters.set({ days })}
      />
      {filtered(filters) ? (
        <button type="button" className="sensor-clear-filters" onClick={filters.clear}>
          <X aria-hidden="true" /> Clear
        </button>
      ) : null}
    </div>
  );
}

/** A project, with one agent: its sessions with open issues, newest first, each with its issues
 * under it, open ones first, narrowed by the filters. An issue opens at a click; a session has no
 * page of its own. Fix all, on a session, sends the fixes for its open issues shown in one prompt:
 * the ones not sent yet, and the ones the agent stopped without fixing. The sessions without open
 * issues stay out of the way, a click away. */
export function ProjectPage() {
  const key = useNav((state) => state.project);
  // The session a search result pointed to: shown even when it has nothing open.
  const pointed = useNav((state) => state.session);
  const sessions = useBoard((state) => state.sessions);
  const findings = useBoard((state) => state.findings);
  const older = useBoard((state) => state.older);
  const category = useFilters((state) => state.category);
  const days = useFilters((state) => state.days);
  // Shown for one project at a time: another project starts with them hidden.
  const [quietFor, setQuietFor] = useState<string | null>(null);
  const find = (list: Session[]) => byProject(rows(list, findings)).find((item) => item.key === key);
  // A project with nothing this week, opened from search: its sessions from the months before.
  const group = find(sessions) ?? (older ? find(older) : undefined);
  useLoadOlder(!group && older === null);
  const flagged = group?.rows.filter((row) => row.open.length) ?? [];
  const quiet = group?.rows.filter((row) => !row.open.length) ?? [];
  const showQuiet = Boolean(
    group && (quietFor === group.key || quiet.some((row) => row.session.id === pointed)),
  );
  const shown = showQuiet ? [...flagged, ...quiet] : flagged;
  // Every issue of the sessions shown; until they're loaded, the open ones the board has.
  const loaded = useSessionsIssues(shown.map((row) => row.session.id));
  const fixAll = useFixAll(loaded.markSent);
  if (!group)
    return (
      <div className="sensor-scroll">
        <div className="sensor-page">
          <BackBar to="Overview" />
          <div className="sensor-empty">{older ? <p>Nothing in this project</p> : null}</div>
        </div>
      </div>
    );
  const all = loaded.findings ?? shown.flatMap((row) => row.open);
  /** A session's issues as the filters leave them, open ones first. */
  const issuesOf = (session: Session): Finding[] =>
    ordered(all.filter((item) => item.session === session.id && kept(item, { category, days })));
  const card = (session: Session) => {
    const issues = issuesOf(session);
    const open = issues.filter((item) => item.status === "open");
    // Fix all asks for the ones that aren't with the agent now: when every one is, there's nothing
    // to send until its work on them is over.
    const toFix = open.filter((item) => sentState(item, session) !== "sent");
    return (
      <SessionIssues
        key={session.id}
        session={session}
        issues={issues}
        empty={all.some((item) => item.session === session.id) ? "No matches" : "No issues"}
        end={
          open.length ? (
            <Button
              className="sensor-primary sensor-fix-all px-4"
              disabled={Boolean(fixAll.busy) || !toFix.length}
              onClick={() => fixAll.send(session.id, toFix)}
            >
              <Send /> Fix all
            </Button>
          ) : null
        }
      />
    );
  };
  const narrowed = filtered({ category, days });
  // With the filters on, a session they leave nothing of isn't listed.
  const matching = narrowed ? flagged.filter((row) => issuesOf(row.session).length) : flagged;
  return (
    <div className="sensor-scroll">
      <div className="sensor-page">
        <h1 className="sensor-large-title sensor-wrap">{projectTitle(group.path)}</h1>
        <p className="sensor-subtitle sensor-tags-line">
          <AgentTag source={group.source} />
          <span className="truncate" title={group.path}>
            {group.path}
          </span>
        </p>
        <div className="sensor-tiles two" aria-label="This project">
          <Tile
            icon={<TriangleAlert />}
            label="Open issues"
            value={group.open.toLocaleString()}
            tone={group.open ? "red" : "green"}
          />
          <Tile icon={<Layers />} label="Sessions" value={group.rows.length.toLocaleString()} tone="blue" />
        </div>
        {flagged.length || narrowed ? <Controls /> : null}
        {matching.length ? (
          <section className="sensor-section">
            <h2 className="sensor-section-title">Sessions with open issues</h2>
            <div className="sensor-cards">{matching.map((row) => card(row.session))}</div>
          </section>
        ) : flagged.length ? (
          <div className="sensor-empty">
            <Search aria-hidden="true" />
            <p>No matches</p>
            <button type="button" className="sensor-link" onClick={useFilters.getState().clear}>
              Clear filters
            </button>
          </div>
        ) : (
          <div className="sensor-empty">
            <CircleCheck className="text-success" aria-hidden="true" />
            <p>No open issues</p>
          </div>
        )}
        {quiet.length ? (
          <section className="sensor-section">
            <button
              type="button"
              className="sensor-link"
              aria-expanded={showQuiet}
              onClick={() => {
                setQuietFor(showQuiet ? null : group.key);
                // Hidden again, the session a search pointed to included.
                if (showQuiet && pointed) useNav.setState({ session: null });
              }}
            >
              {showQuiet ? "Hide" : "Show"} {quiet.length} {quiet.length === 1 ? "session" : "sessions"}{" "}
              without open issues
            </button>
            {showQuiet ? (
              <div className="sensor-cards mt-3">{quiet.map((row) => card(row.session))}</div>
            ) : null}
          </section>
        ) : null}
      </div>
    </div>
  );
}
