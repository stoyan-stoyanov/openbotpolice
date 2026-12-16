import { useEffect, useState } from "react";
import { SettingsError, SettingsGroup, SettingsRow, SettingsSection } from "@/components/settings-layout";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";
import type { Category, Schemas, Settings } from "@/lib/types";
import { errorMessage } from "@/lib/utils";
import { useSave } from "./save";
import { ALIGNMENT_CATEGORIES, CATEGORIES, EXPERIMENTAL_CATEGORIES } from "../categories";
import { notify } from "../notify";
import { PopUp } from "../parts";

/** Settings › Review: Steering first, the one thing to turn on, then what Sensor looks for, and when. */
export function ReviewSection({ settings }: { settings: Settings }) {
  const { error, save } = useSave();
  const [extra, setExtra] = useState<string | null>(null);
  const toggle = (category: Category, on: boolean) =>
    void save({
      categories: on
        ? [...settings.categories, category]
        : settings.categories.filter((item) => item !== category),
    });
  const bugsOn = settings.categories.includes("bug");
  return (
    <>
      <SettingsError error={error} />
      <Steering />
      <SettingsSection title="Look for">
        <SettingsGroup>
          {ALIGNMENT_CATEGORIES.map((category) => (
            <SettingsRow
              key={category}
              title={CATEGORIES[category].title}
              description={CATEGORIES[category].description}
              control={
                <Switch
                  aria-label={CATEGORIES[category].title}
                  checked={settings.categories.includes(category)}
                  onCheckedChange={(on) => toggle(category, on)}
                />
              }
            />
          ))}
          <div className="sensor-setting-row block">
            <label className="sensor-setting-title" htmlFor="sensor-extra">
              Also look for
            </label>
            <p className="sensor-setting-description">Anything else, in your own words.</p>
            <Textarea
              id="sensor-extra"
              className="mt-2"
              rows={3}
              maxLength={2000}
              placeholder="Changes to the database migrations, or anything that removes logging"
              value={extra ?? settings.extra}
              onChange={(event) => setExtra(event.target.value)}
              onBlur={() => {
                if (extra !== null && extra !== settings.extra) void save({ extra });
                setExtra(null);
              }}
            />
          </div>
        </SettingsGroup>
      </SettingsSection>
      <SettingsSection title="Reviews">
        <SettingsGroup>
          <SettingsRow
            title="While the agent works"
            description="Off: once when its turn ends."
            control={
              <Switch
                aria-label="While the agent works"
                checked={settings.timing === "working"}
                onCheckedChange={(on) => void save({ timing: on ? "working" : "turn_end" })}
              />
            }
          />
          <SettingsRow
            title="Read the agent's reasoning"
            description="When the transcript has it as text."
            control={
              <Switch
                aria-label="Read the agent's reasoning"
                checked={settings.reasoning}
                onCheckedChange={(reasoning) => void save({ reasoning })}
              />
            }
          />
          <SettingsRow
            title="Minimum severity"
            description="Only issues at or above this level show, count and notify. Lower ones stay in history if you change this later."
            control={
              <PopUp
                label="Minimum severity"
                value={settings.min_severity}
                tinted={false}
                options={[
                  ["high", "High only"],
                  ["medium", "Medium and high"],
                  ["low", "All (including low)"],
                ]}
                onChange={(min_severity) => void save({ min_severity })}
              />
            }
          />
        </SettingsGroup>
      </SettingsSection>
      <SettingsSection
        title={
          <span className="inline-flex items-center gap-2">
            Bug finding <span className="sensor-badge">Experimental</span>
          </span>
        }
        description="In active research. Runs only while the agent works; off by default."
      >
        <SettingsGroup>
          {EXPERIMENTAL_CATEGORIES.map((category) => (
            <SettingsRow
              key={category}
              title={CATEGORIES[category].title}
              description={CATEGORIES[category].description}
              control={
                <Switch
                  aria-label={CATEGORIES[category].title}
                  checked={bugsOn}
                  onCheckedChange={(on) => toggle(category, on)}
                />
              }
            />
          ))}
          <SettingsRow
            title="Checklist"
            description={
              bugsOn
                ? "Also lists what a change has to work with and checks each case, while the agent works. About five times the tokens."
                : "Lists what a change has to work with and checks each case while the agent works. Turn on Bugs to use this."
            }
            control={
              <Switch
                aria-label="Checklist"
                checked={bugsOn && settings.checklist}
                disabled={!bugsOn}
                onCheckedChange={(checklist) => void save({ checklist })}
              />
            }
          />
        </SettingsGroup>
      </SettingsSection>
      <OpenSessions />
    </>
  );
}

/** The engine's answer about its hooks in the agents' hooks files, asked again whenever the window
 * comes to the front: a hooks file is the user's, and can change under the app. */
function useHooks<State>(load: () => Promise<State>, paused = false) {
  const [state, setState] = useState<State | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (paused) return;
    let active = true;
    const refresh = () => {
      void load()
        .then((next) => {
          if (active) {
            setState(next);
            setError("");
          }
        })
        .catch((err: unknown) => {
          if (active) setError(errorMessage(err));
        });
    };
    refresh();
    window.addEventListener("focus", refresh);
    return () => {
      active = false;
      window.removeEventListener("focus", refresh);
    };
  }, [load, paused]);
  return { state, setState, error };
}

type WakeTool = Schemas["WakeTool"];

function waitStatus(tool: WakeTool) {
  if (tool.error) return `Couldn't add the hook to ${tool.file}: ${tool.error}`;
  if (!tool.installed) return "Hook not added yet.";
  if (!tool.listening) return "Ready. Sessions you open from now on take a prompt.";
  return `${tool.listening} open ${tool.listening === 1 ? "session takes" : "sessions take"} a prompt now.`;
}

/** Send and Fix all into a session that's open: Open Bot Police adds the hook that waits there by
 * itself, so this only says how it stands with each agent. */
export function OpenSessions() {
  const { state: wake, error } = useHooks(api.wake);
  if (!wake?.tools.length) return error ? <SettingsError error={error} /> : null;
  return (
    <SettingsSection
      title="Send to open sessions"
      description="Send and Fix all go into the session where you have it open, and the agent fixes it there."
    >
      <SettingsError error={error} />
      <SettingsGroup>
        {wake.tools.map((tool) => (
          <SettingsRow key={tool.tool} title={tool.name} description={waitStatus(tool)} control={null} />
        ))}
      </SettingsGroup>
    </SettingsSection>
  );
}

type SteerTool = Schemas["SteerTool"];

function hookStatus(tool: SteerTool) {
  if (!tool.enabled) return tool.approval ? "Requires approval in the agent’s hook settings." : "Off";
  if (!tool.installed) return "Hooks missing. Turn Steering off and back on to reinstall them.";
  if (!tool.approval) return "Hooks installed";
  if (tool.received.length === 2) return "Both hooks have run since Open Bot Police started.";
  const seen = tool.received.length ? "One hook has run." : "Waiting for the first hook.";
  return `${seen} ${tool.approval}`;
}

/** Steering, an agent at a time: the one thing to turn on, and it's on at the click. */
export function Steering() {
  const [busy, setBusy] = useState(false);
  const { state: steer, setState: setSteer, error } = useHooks(api.steer, busy);

  const change = (tool: SteerTool, enabled: boolean) => {
    setBusy(true);
    void api
      .setSteer(tool.tool, enabled)
      .then(setSteer)
      .catch((err: unknown) => notify.error(errorMessage(err)))
      .finally(() => setBusy(false));
  };

  if (!steer?.tools.length) return error ? <SettingsError error={error} /> : null;
  return (
    <SettingsSection
      title={
        <span className="inline-flex items-center gap-2">
          Steer the agent <span className="sensor-badge">Experimental</span>
        </span>
      }
      description="Send new medium or high severity issues to the agent by itself: while it works, and once more after it stops if one isn't fixed. Off by default."
    >
      <SettingsError error={error} />
      <SettingsGroup>
        {steer.tools.map((tool) => (
          <SettingsRow
            key={tool.tool}
            title={tool.name}
            description={hookStatus(tool)}
            control={
              <Switch
                aria-label={`Send new issues to ${tool.name} by itself`}
                checked={tool.enabled}
                disabled={busy}
                onCheckedChange={(on) => change(tool, on)}
              />
            }
          />
        ))}
      </SettingsGroup>
    </SettingsSection>
  );
}
