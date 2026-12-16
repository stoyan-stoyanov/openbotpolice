import type { Finding, Schemas, Session } from "@/lib/types";
import type { SentState } from "./board";

const STATUS_LABELS = { ignored: "Ignored", resolved: "Fixed" } as const;

/** How long ago, as the lists say it: "just now", "5 min ago", "3 h ago", then the date. */
export function timeAgo(iso: string, now = Date.now()): string {
  const seconds = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

/** Where an issue stands, as its line says it: fixed or ignored; or, while open, sent to its agent,
 * not fixed by it, or when it was found. */
export function issueState(finding: Finding, now: number, sent: SentState = "unsent"): string {
  if (finding.status !== "open") return STATUS_LABELS[finding.status];
  if (sent === "sent") return "Sent";
  return sent === "unfixed" ? "Not fixed" : timeAgo(finding.created_at, now);
}

/** "Claude Code and Codex": names in a sentence. */
export function listed(names: string[]): string {
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : (names[0] ?? "");
}

function folderName(path: string): string {
  return path.split("/").filter(Boolean).pop() ?? path;
}

/** A project's folder by name, and a Claude Code worktree by its repository and its own name. */
export function placeName(path: string): string {
  const worktree = /^(.*)\/\.claude\/worktrees\/([^/]+)(\/.+)?$/.exec(path);
  if (worktree?.[1]) return `${folderName(worktree[1])} · worktree ${worktree[2]}${worktree[3] ?? ""}`;
  return folderName(path);
}

/** A project as its title and the sidebar name it. */
export function projectTitle(path: string): string {
  return placeName(path) || "Unknown project";
}

/** A session by its name, with where it works underneath: the folder and the branch. A session
 * with no name yet goes by its folder. */
export function sessionLabel(
  title: string | null | undefined,
  project: string,
  branch: string | null | undefined,
): { name: string; where: string } {
  const place = placeName(project);
  if (title) return { name: title, where: [place, branch].filter(Boolean).join(" · ") };
  return { name: place || "Unnamed session", where: branch ?? "" };
}

/** Where in its repository a session works, when not in the main checkout: a worktree by its name,
 * or a folder inside. */
export function placeInRepository(session: Session): string {
  const { project, repo } = session;
  if (!repo || project === repo) return "";
  const worktree = /\/worktrees\/([^/]+)/.exec(project);
  if (worktree) return `worktree ${worktree[1]}`;
  return project.startsWith(`${repo}/`) ? project.slice(repo.length + 1) : folderName(project);
}

const dollars = new Intl.NumberFormat(undefined, {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 4,
});

/** A price, or why there isn't one: a provider that gives none is never shown as free. */
export function cost(metric: Schemas["Metric"], reviews: number): { value: string; detail: string } {
  if (!reviews) return { value: dollars.format(0), detail: "" };
  if (metric.value === null) return { value: "No price", detail: "The provider didn't report one" };
  const value = metric.value > 0 && metric.value < 0.005 ? "<$0.01" : dollars.format(metric.value);
  return {
    value,
    detail:
      metric.known < reviews
        ? `Priced for ${metric.known.toLocaleString()} of ${reviews.toLocaleString()} reviews`
        : "",
  };
}
