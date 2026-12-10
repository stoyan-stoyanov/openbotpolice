import { CircleCheck, Layers, TriangleAlert } from "lucide-react";
import { useState } from "react";
import type { Session } from "@/lib/types";
import { useBoard, useLoadOlder } from "./board";
import { projectTitle } from "./format";
import { byProject, rows } from "./grouping";
import { useNav } from "./nav";
import { AgentTag, BackBar, Tile } from "./parts";
import { SessionRow } from "./rows";

/** A project, with one agent: its sessions with open issues, newest first, each with its count.
 * The ones without stay out of the way, a click away. */
export function ProjectPage() {
  const key = useNav((state) => state.project);
  const sessions = useBoard((state) => state.sessions);
  const findings = useBoard((state) => state.findings);
  const older = useBoard((state) => state.older);
  // Shown for one project at a time: another project starts with them hidden.
  const [quietFor, setQuietFor] = useState<string | null>(null);
  const find = (list: Session[]) => byProject(rows(list, findings)).find((item) => item.key === key);
  // A project with nothing this week, opened from search: its sessions from the months before.
  const group = find(sessions) ?? (older ? find(older) : undefined);
  useLoadOlder(!group && older === null);
  if (!group)
    return (
      <div className="sensor-scroll">
        <div className="sensor-page">
          <BackBar to="Overview" />
          <div className="sensor-empty">{older ? <p>Nothing in this project</p> : null}</div>
        </div>
      </div>
    );
  const flagged = group.rows.filter((row) => row.open.length);
  const quiet = group.rows.filter((row) => !row.open.length);
  const showQuiet = quietFor === group.key;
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
        {flagged.length ? (
          <section className="sensor-section">
            <h2 className="sensor-section-title">Sessions with open issues</h2>
            <div className="sensor-list" role="list">
              {flagged.map((row) => (
                <SessionRow key={row.session.id} row={row} />
              ))}
            </div>
          </section>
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
              onClick={() => setQuietFor(showQuiet ? null : group.key)}
            >
              {showQuiet ? "Hide" : "Show"} {quiet.length} {quiet.length === 1 ? "session" : "sessions"}{" "}
              without open issues
            </button>
            {showQuiet ? (
              <div className="sensor-list mt-3" role="list">
                {quiet.map((row) => (
                  <SessionRow key={row.session.id} row={row} />
                ))}
              </div>
            ) : null}
          </section>
        ) : null}
      </div>
    </div>
  );
}
