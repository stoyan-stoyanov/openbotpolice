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
import { useAgents } from "../agents";
import { ALIGNMENT_CATEGORIES, CATEGORIES, EXPERIMENTAL_CATEGORIES } from "../categories";
import { listed } from "../format";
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

/** Steering: shown exactly what goes into each agent's hooks before it's written. */
export function Steering() {
  const agents = useAgents();
  const [steer, setSteer] = useState<Schemas["SteerState"] | null>(null);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    void api
      .steer()
      .then(setSteer)
      .catch(() => undefined);
  }, []);
  const change = (enabled: boolean) => {
    setBusy(true);
    void api
      .setSteer(enabled)
      .then((next) => {
        setSteer(next);
        setAsking(false);
        const files = next.tools.map((tool) => tool.file).join(", ");
        notify.success(
          enabled
            ? `Added Open Bot Police's hooks to ${files}`
            : `Removed Open Bot Police's hooks from ${files}`,
        );
      })
      .catch((error: unknown) => notify.error(errorMessage(error)))
      .finally(() => setBusy(false));
  };
  if (!steer || !steer.tools.length) return null;
  const steered = listed(steer.tools.map((tool) => tool.name));
  const others = listed(agents.filter((agent) => !agent.steerable).map((agent) => agent.name));
  return (
    <SettingsSection
      title={
        <span className="inline-flex items-center gap-2">
          Steer the agent <span className="sensor-badge">Experimental</span>
        </span>
      }
      description="In active research. Off by default."
    >
      <SettingsGroup>
        <SettingsRow
          title={`Send new issues to ${steered} as it works`}
          description={`Medium and high issues go to the agent while it works: up to 3 per note, 12 a turn, and at most 3 held at stops (no new bug review starts after a stop).${others ? ` For ${others}, use Send on an issue.` : ""}`}
          control={
            <Switch
              aria-label={`Send new issues to ${steered} as it works`}
              checked={steer.enabled}
              disabled={busy}
              onCheckedChange={(on) => (on ? setAsking(true) : change(false))}
            />
          }
        />
      </SettingsGroup>
      {asking ? (
        <Dialog open onOpenChange={(open) => !open && setAsking(false)}>
          <DialogContent className="sm:max-w-2xl">
            <DialogHeader>
              <DialogTitle>Add Open Bot Police's hooks to {steered}?</DialogTitle>
              <DialogDescription>
                After each tool call and before it stops, the agent asks Open Bot Police for new issues. If
                Open Bot Police is closed or slow, the agent carries on. Turning this off removes exactly
                these lines.
              </DialogDescription>
            </DialogHeader>
            {steer.tools.map((tool) => (
              <div key={tool.tool} className="min-w-0">
                <p className="mb-1 break-all text-xs text-muted-foreground">Added to {tool.file}</p>
                <pre className="sensor-prompt">{tool.adds}</pre>
              </div>
            ))}
            <DialogFooter>
              <Button variant="outline" onClick={() => setAsking(false)}>
                Cancel
              </Button>
              <Button disabled={busy} onClick={() => change(true)}>
                Add hooks
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      ) : null}
    </SettingsSection>
  );
}
