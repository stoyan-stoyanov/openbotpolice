import { useEffect, useState } from "react";
import { SettingsError, SettingsGroup, SettingsRow, SettingsSection } from "@/components/settings-layout";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";
import type { Category, Schemas, Settings } from "@/lib/types";
import { errorMessage } from "@/lib/utils";
import { useSave } from "./save";
import { ALIGNMENT_CATEGORIES, CATEGORIES, EXPERIMENTAL_CATEGORIES } from "../categories";
import { notify } from "../notify";
import { PopUp } from "../parts";

/** Settings › Review: what Sensor looks for, and when. */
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
      <Steering />
    </>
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

/** The dialog previews only the file that this switch will change. */
export function Steering() {
  const [steer, setSteer] = useState<Schemas["SteerState"] | null>(null);
  const [asking, setAsking] = useState<SteerTool | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (busy || asking) return;
    let active = true;
    const refresh = () => {
      void api
        .steer()
        .then((next) => {
          if (active) {
            setSteer(next);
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
  }, [asking, busy]);

  const change = (tool: SteerTool, enabled: boolean) => {
    setBusy(true);
    void api
      .setSteer(tool.tool, enabled)
      .then((next) => {
        setSteer(next);
        setAsking(null);
        notify.success(enabled ? `Added hooks to ${tool.file}` : `Removed hooks from ${tool.file}`);
      })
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
      description="Send new medium or high severity issues to the agent while it works. Off by default."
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
                aria-label={`Send new issues to ${tool.name} as it works`}
                checked={tool.enabled}
                disabled={busy}
                onCheckedChange={(on) => (on ? setAsking(tool) : change(tool, false))}
              />
            }
          />
        ))}
      </SettingsGroup>
      {asking ? (
        <Dialog open onOpenChange={(open) => !open && !busy && setAsking(null)}>
          <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
            <DialogHeader>
              <DialogTitle>Add Open Bot Police's hooks to {asking.name}?</DialogTitle>
              <DialogDescription>
                After a tool call and before stopping, {asking.name} can receive findings and act on them with
                its existing permissions. Turning this off removes these hooks.
              </DialogDescription>
            </DialogHeader>
            {asking.approval ? <p className="text-sm">{asking.approval}</p> : null}
            <div className="min-w-0">
              <p className="mb-1 break-all text-xs text-muted-foreground">Added to {asking.file}</p>
              <pre className="sensor-prompt">{asking.adds}</pre>
            </div>
            <DialogFooter>
              <Button variant="outline" disabled={busy} onClick={() => setAsking(null)}>
                Cancel
              </Button>
              <Button disabled={busy} onClick={() => change(asking, true)}>
                Add hooks
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      ) : null}
    </SettingsSection>
  );
}
