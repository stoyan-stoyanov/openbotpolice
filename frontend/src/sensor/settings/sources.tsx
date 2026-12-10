import { useEffect, useState } from "react";
import { SettingsError, SettingsGroup, SettingsRow, SettingsSection } from "@/components/settings-layout";
import { Switch } from "@/components/ui/switch";
import { api } from "@/lib/api";
import type { Project, Settings, Source } from "@/lib/types";
import { useSave } from "./save";
import { useAgents } from "../agents";
import { timeAgo } from "../format";
import { byRepository } from "../repositories";
import { useNow } from "../store";

/** Settings › Sources: which agents and projects Sensor watches. */
export function SourcesSection({ settings }: { settings: Settings }) {
  const now = useNow();
  const { error, save, attempt } = useSave();
  const [projects, setProjects] = useState<Project[] | null>(null);
  useEffect(() => {
    void api
      .projects()
      .then(setProjects)
      .catch(() => setProjects([]));
  }, []);
  return (
    <>
      <SettingsError error={error} />
      <SettingsSection title="Watch">
        <Sources sources={settings.sources} onChange={(sources) => void save({ sources })} />
      </SettingsSection>
      <SettingsSection
        title="Projects"
        description="A project's sessions go to the reviewer model only while it's on here. A repository's worktrees and folders go with it."
      >
        <SettingsGroup>
          <SettingsRow
            title="Watch new projects"
            description="Off: a new project waits until you turn it on. Projects in temporary folders always wait."
            control={
              <Switch
                aria-label="Watch new projects"
                checked={settings.watch_new}
                onCheckedChange={(watch_new) => void save({ watch_new })}
              />
            }
          />
          {byRepository(projects ?? []).map((group) => (
            <SettingsRow
              key={group.key}
              title={<span title={group.path || undefined}>{group.name}</span>}
              description={[
                group.path || "Scripts and headless runs, such as benchmarks. New ones start off.",
                group.partly
                  ? `${group.folders.filter((folder) => folder.watched).length} of ${group.folders.length} folders watched`
                  : `${group.folders.length} ${group.folders.length === 1 ? "folder" : "folders"}`,
                group.lastSeen ? `seen ${timeAgo(group.lastSeen, now)}` : "",
              ]
                .filter(Boolean)
                .join(" · ")}
              control={
                <Switch
                  aria-label={`Watch ${group.name}`}
                  checked={group.watched}
                  onCheckedChange={(watched) =>
                    void attempt(() =>
                      api
                        .setProjects(
                          group.folders.map((folder) => folder.path),
                          watched,
                        )
                        .then(setProjects),
                    )
                  }
                />
              }
            />
          ))}
          {projects && !projects.length ? (
            <p className="px-4 py-3.5 text-xs text-muted-foreground">
              Projects appear here once a session starts.
            </p>
          ) : null}
        </SettingsGroup>
      </SettingsSection>
    </>
  );
}

/** A switch for each agent Sensor can watch, with where it keeps its sessions. Onboarding asks the
 * same. */
export function Sources({ sources, onChange }: { sources: Source[]; onChange: (sources: Source[]) => void }) {
  const agents = useAgents();
  return (
    <SettingsGroup>
      {agents.map((agent) => (
        <label key={agent.id} className="flex items-center gap-4 px-4 py-3.5">
          <div className="min-w-0 flex-1">
            <p className="text-base font-medium">{agent.name}</p>
            <p className="truncate text-xs text-muted-foreground" title={agent.folder}>
              {agent.found ? `Sessions in ${agent.folder}` : "Not found on this computer yet"}
            </p>
          </div>
          <Switch
            aria-label={`Watch ${agent.name}`}
            checked={sources.includes(agent.id)}
            onCheckedChange={(on) =>
              onChange(on ? [...sources, agent.id] : sources.filter((item) => item !== agent.id))
            }
          />
        </label>
      ))}
    </SettingsGroup>
  );
}
