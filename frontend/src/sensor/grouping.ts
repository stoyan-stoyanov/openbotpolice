import type { Finding, Session, Source } from "@/lib/types";
import { agentOrder } from "./agents";
import { placeName, sessionLabel } from "./format";

/** Severities, worst first. */
export const RANK = { high: 0, medium: 1, low: 2 } as const;
/** Statuses, open first. */
const STATUS_ORDER = { open: 0, resolved: 1, ignored: 2 } as const;

const worstFirst = (a: Finding, b: Finding) => RANK[a.severity] - RANK[b.severity];
const newestFirst = (a: Finding, b: Finding) => b.created_at.localeCompare(a.created_at);
const openFirst = (a: Finding, b: Finding) => STATUS_ORDER[a.status] - STATUS_ORDER[b.status];
/** Whether `finding` is worse than `than`, or there's nothing to compare with. */
const worse = (finding: Finding, than: Finding | null | undefined) =>
  !than || RANK[finding.severity] < RANK[than.severity];

/** Projects by name, then by path, then their agents in the engine's order: an order that doesn't
 * move as sessions come and go. */
function byPlace(a: { path: string; source: Source }, b: { path: string; source: Source }) {
  return (
    placeName(a.path).localeCompare(placeName(b.path), undefined, { sensitivity: "base" }) ||
    a.path.localeCompare(b.path) ||
    agentOrder(a.source) - agentOrder(b.source) ||
    a.source.localeCompare(b.source)
  );
}

/** The project a session belongs to: its repository, or its folder. */
export function projectOf(session: Session | undefined): string {
  return session ? session.repo || session.project : "";
}

/** A sidebar item's key: a project, with one agent. */
export const groupKey = (path: string, source: Source) => `${source}:${path}`;

/** The sidebar item a session belongs under. */
export const projectKey = (session: Session) => groupKey(projectOf(session), session.source);

/** Open issues worst first, then the fixed and ignored ones, newest first. */
export function ordered(findings: Finding[]): Finding[] {
  const open = findings.filter((item) => item.status === "open");
  const settled = findings.filter((item) => item.status !== "open");
  return [...open.sort((a, b) => worstFirst(a, b) || newestFirst(a, b)), ...settled.sort(newestFirst)];
}

/** After `done`, the next open issue that still waits on the user (`sent`: the ones that wait on
 * their agent instead), or none. */
export function nextWaiting(list: Finding[], sent: Set<string>, done: string): Finding | undefined {
  const left = list.filter((item) => item.status === "open" && !sent.has(item.id) && item.id !== done);
  const at = list.findIndex((item) => item.id === done);
  return left.find((item) => list.indexOf(item) > at) ?? left[0];
}

export type Row = { session: Session; open: Finding[]; worst: Finding | null };

/** The sessions with their open issues, newest started first, so a session keeps its place as it
 * works. */
export function rows(sessions: Session[], findings: Finding[]): Row[] {
  const result: Row[] = [];
  for (const session of sessions) {
    const open = findings
      .filter((finding) => finding.session === session.id && finding.status === "open")
      .sort((a, b) => worstFirst(a, b) || newestFirst(a, b));
    result.push({ session, open, worst: open[0] ?? null });
  }
  return result.sort(
    (a, b) =>
      b.session.started_at.localeCompare(a.session.started_at) || a.session.id.localeCompare(b.session.id),
  );
}

export type ProjectGroup = {
  /** The repository and the agent: one sidebar item. */
  key: string;
  path: string;
  source: Source;
  rows: Row[];
  open: number;
  worst: Finding | null;
};

/** The rows by repository (a worktree's sessions with its main checkout's) and agent, in an order
 * that doesn't move. */
export function byProject(list: Row[]): ProjectGroup[] {
  const groups = new Map<string, ProjectGroup>();
  for (const row of list) {
    const key = projectKey(row.session);
    const group = groups.get(key) ?? {
      key,
      path: projectOf(row.session),
      source: row.session.source,
      rows: [],
      open: 0,
      worst: null,
    };
    group.rows.push(row);
    group.open += row.open.length;
    if (row.worst && worse(row.worst, group.worst)) group.worst = row.worst;
    groups.set(key, group);
  }
  return [...groups.values()].sort(byPlace);
}

export type SessionHit = { session: Session; matched: boolean; issues: Finding[]; worst: Finding | null };
export type ProjectHit = {
  key: string;
  path: string;
  source: Source;
  matched: boolean;
  sessions: SessionHit[];
};

/** Whether `text` holds the query, whatever the case. */
function holds(text: string | null | undefined, needle: string) {
  return Boolean(text && needle && text.toLowerCase().includes(needle));
}

/** What a search finds, as a tree: a project whose name matches; under its project, a session
 * whose name or branch matches; under its session, an issue whose title matches. A project or a
 * session that only holds a match is there to place it. */
export function searchTree(sessions: Session[], findings: Finding[], query: string): ProjectHit[] {
  const needle = query.trim().toLowerCase();
  if (!needle) return [];
  const issues = new Map<string, Finding[]>();
  const worst = new Map<string, Finding>();
  for (const finding of findings) {
    if (holds(finding.title, needle))
      issues.set(finding.session, [...(issues.get(finding.session) ?? []), finding]);
    if (finding.status === "open" && worse(finding, worst.get(finding.session)))
      worst.set(finding.session, finding);
  }
  const projects = new Map<string, ProjectHit>();
  const recent = [...sessions].sort((a, b) => b.last_activity.localeCompare(a.last_activity));
  for (const session of recent) {
    const key = projectKey(session);
    const path = projectOf(session);
    const project = projects.get(key) ?? {
      key,
      path,
      source: session.source,
      matched: holds(placeName(path), needle),
      sessions: [],
    };
    projects.set(key, project);
    const { name } = sessionLabel(session.title, session.project, session.branch);
    const matched = holds(name, needle) || holds(session.branch, needle);
    const found = (issues.get(session.id) ?? []).sort(
      (a, b) => openFirst(a, b) || worstFirst(a, b) || newestFirst(a, b),
    );
    if (matched || found.length)
      project.sessions.push({ session, matched, issues: found, worst: worst.get(session.id) ?? null });
  }
  return [...projects.values()].filter((project) => project.matched || project.sessions.length).sort(byPlace);
}
