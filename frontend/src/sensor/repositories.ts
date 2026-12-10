import type { Project } from "@/lib/types";
import { placeName } from "./format";

export type RepositoryGroup = {
  key: string;
  name: string;
  /** The repository; empty for the temporary folders. */
  path: string;
  folders: Project[];
  /** Any of its folders watched: off turns them all off. */
  watched: boolean;
  /** Some of its folders watched, not all. */
  partly: boolean;
  lastSeen: string;
};

/** The folders sessions ran in, one row per repository (its checkout, worktrees and folders
 * inside), by name, and the temporary folders, such as benchmark runs, together at the end. */
export function byRepository(projects: Project[]): RepositoryGroup[] {
  const groups = new Map<string, Project[]>();
  for (const project of projects) {
    const key = project.temporary ? "" : project.repo || project.path;
    groups.set(key, [...(groups.get(key) ?? []), project]);
  }
  return [...groups.entries()]
    .map(([key, folders]) => ({
      key: key || "temporary",
      name: key ? placeName(key) || key : "Temporary folders",
      path: key,
      folders,
      watched: folders.some((folder) => folder.watched),
      partly: folders.some((folder) => folder.watched) && !folders.every((folder) => folder.watched),
      lastSeen:
        folders
          .map((folder) => folder.last_seen)
          .sort()
          .at(-1) ?? "",
    }))
    .sort(
      (a, b) =>
        Number(!a.path) - Number(!b.path) ||
        a.name.localeCompare(b.name, undefined, { sensitivity: "base" }) ||
        a.path.localeCompare(b.path),
    );
}
