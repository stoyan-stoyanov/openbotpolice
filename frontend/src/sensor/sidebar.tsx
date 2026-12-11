import { ArrowUpCircle, LayoutGrid, LoaderCircle, Settings as SettingsIcon } from "lucide-react";
import { installUpdate, restartToUpdate, useAppUpdate } from "@/lib/app-update";
import { useBoard, useSession } from "./board";
import { projectTitle } from "./format";
import { byProject, projectKey, rows } from "./grouping";
import { useNav } from "./nav";
import { AgentTag, Count } from "./parts";
import { useSensor } from "./store";

/** The sidebar: the overview, then each project once for each agent that worked in it, in an order
 * that doesn't move; Settings at the bottom. */
export function ProjectsNav() {
  const page = useNav((state) => state.page);
  const project = useNav((state) => state.project);
  const session = useNav((state) => state.session);
  const openPage = useNav((state) => state.open);
  const openProject = useNav((state) => state.openProject);
  const sessions = useBoard((state) => state.sessions);
  const findings = useBoard((state) => state.findings);
  const openCount = useSensor((state) => state.state?.counts.open ?? 0);
  const projects = byProject(rows(sessions, findings));
  // The item in view: the project chosen, or the one of the session open.
  const known = useSession(session);
  const current =
    page === "project"
      ? project
      : (page === "session" || page === "issue") && known
        ? projectKey(known)
        : null;
  return (
    <>
      <nav className="sensor-side-scroll" aria-label="Projects">
        <button
          type="button"
          className="sensor-side-item"
          aria-current={page === "home" ? "page" : undefined}
          onClick={() => openPage("home")}
        >
          <LayoutGrid className="sensor-glyph accent" aria-hidden="true" />
          <span className="sensor-side-label">Overview</span>
          <Count value={openCount} />
        </button>
        <h2 className="sensor-side-heading">Projects</h2>
        {projects.map((item) => (
          <button
            key={item.key}
            type="button"
            className="sensor-side-item"
            aria-current={item.key === current ? "page" : undefined}
            title={item.path}
            onClick={() => openProject(item.key)}
          >
            <span className="sensor-side-label">{projectTitle(item.path)}</span>
            <AgentTag source={item.source} />
            <Count value={item.open} />
          </button>
        ))}
        {projects.length ? null : <p className="sensor-side-empty">No sessions this week</p>}
      </nav>
      <div className="sensor-side-foot">
        <UpdateButton />
        <button type="button" className="sensor-side-item" onClick={() => openPage("settings")}>
          <SettingsIcon className="sensor-glyph" aria-hidden="true" />
          <span className="sensor-side-label">Settings</span>
        </button>
      </div>
    </>
  );
}

/** Shown only when a newer release is available: installs it and restarts into it. */
function UpdateButton() {
  const update = useAppUpdate();
  if (update.status !== "available" && update.status !== "installing" && update.status !== "ready")
    return null;
  return (
    <button
      type="button"
      className="sensor-side-item sensor-side-update"
      disabled={update.status === "installing"}
      onClick={() => void (update.status === "ready" ? restartToUpdate() : installUpdate())}
    >
      {update.status === "installing" ? (
        <LoaderCircle className="sensor-glyph accent animate-spin" aria-hidden="true" />
      ) : (
        <ArrowUpCircle className="sensor-glyph accent" aria-hidden="true" />
      )}
      <span className="sensor-side-label">
        {update.status === "installing"
          ? `Updating to ${update.next}…`
          : update.status === "ready"
            ? "Restart to finish updating"
            : `Update to ${update.next}`}
      </span>
    </button>
  );
}
