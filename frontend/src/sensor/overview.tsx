import { ChevronRight, CircleCheck, Coins, Layers, Pause, Radar, TriangleAlert } from "lucide-react";
import { useBoard } from "./board";
import { cost, placeName, projectTitle } from "./format";
import { byProject, rows } from "./grouping";
import { useNav } from "./nav";
import { AgentTag, Tile } from "./parts";
import { SessionIssues } from "./rows";
import { useSensor } from "./store";

/** Today's figures, then the sessions with open issues, by project and agent, in the sidebar's
 * order, each with its open issues under it: an issue opens at a click. */
export function OverviewPage() {
  const state = useSensor((store) => store.state);
  const save = useSensor((store) => store.save);
  const sessions = useBoard((store) => store.sessions);
  const findings = useBoard((store) => store.findings);
  const openProject = useNav((store) => store.openProject);
  if (!state) return null;

  const projects = byProject(rows(sessions, findings).filter((row) => row.open.length));
  const failing = state.sessions.find((session) => session.error);
  const open = state.counts.open ?? 0;
  const usage = state.usage_today;
  // The state lists the last day's sessions; today's are those at work since midnight.
  const midnight = new Date().setHours(0, 0, 0, 0);
  const today = state.sessions.filter((session) => Date.parse(session.last_activity) >= midnight).length;
  const price = cost({ value: usage.cost ?? null, known: usage.priced }, usage.reviews).value;
  return (
    <div className="sensor-scroll">
      <div className="sensor-page sensor-overview">
        <h1 className="sensor-large-title">Overview</h1>
        {state.settings.enabled ? null : (
          <div className="sensor-notice" role="status">
            <Pause aria-hidden="true" />
            <span className="flex-1">Open Bot Police is paused</span>
            <button type="button" className="sensor-link" onClick={() => void save({ enabled: true })}>
              Resume
            </button>
          </div>
        )}
        {failing?.error ? (
          <div className="sensor-notice high" role="alert" title={failing.error}>
            <TriangleAlert aria-hidden="true" />
            <span className="min-w-0 flex-1 truncate">{failing.error}</span>
          </div>
        ) : null}
        <div className="sensor-tiles" aria-label="Today">
          <Tile
            icon={<TriangleAlert />}
            label="Open issues"
            value={open.toLocaleString()}
            tone={open ? "red" : "green"}
          />
          <Tile icon={<Layers />} label="Sessions today" value={today.toLocaleString()} tone="blue" />
          <Tile icon={<Radar />} label="Reviews today" value={usage.reviews.toLocaleString()} tone="purple" />
          <Tile icon={<Coins />} label="Cost today" value={price} tone="gray" />
        </div>
        {projects.length ? (
          projects.map((project) => (
            <section key={project.key} className="sensor-section" aria-label={placeName(project.path)}>
              <h2 className="sensor-section-title">
                <button
                  type="button"
                  className="sensor-section-link"
                  title={project.path}
                  onClick={() => openProject(project.key)}
                >
                  <span className="truncate">{projectTitle(project.path)}</span>
                  <AgentTag source={project.source} />
                  <ChevronRight aria-hidden="true" />
                </button>
                <span className="sensor-section-note">{project.open} open</span>
              </h2>
              <div className="sensor-cards">
                {project.rows.map((row) => (
                  <SessionIssues key={row.session.id} session={row.session} issues={row.open} />
                ))}
              </div>
            </section>
          ))
        ) : (
          <div className="sensor-empty">
            <CircleCheck className="text-success" aria-hidden="true" />
            <p>All clear</p>
            <span>Nothing needs your attention.</span>
          </div>
        )}
      </div>
    </div>
  );
}
