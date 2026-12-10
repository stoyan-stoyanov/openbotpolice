import { useState } from "react";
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
import { api } from "@/lib/api";
import type { Settings } from "@/lib/types";
import { errorMessage } from "@/lib/utils";
import { useNotificationSettings, useSave } from "./save";
import { useBoard } from "../board";
import { useNav } from "../nav";
import { notify } from "../notify";
import { useSensor } from "../store";

/** Settings › General: watching on or off, the menu bar, and Reset. */
export function GeneralSection({ settings }: { settings: Settings }) {
  const { error, save, attempt } = useSave();
  const { prefs, change } = useNotificationSettings(attempt);
  return (
    <>
      <SettingsError error={error} />
      <SettingsSection title="Open Bot Police">
        <SettingsGroup>
          <SettingsRow
            title="Watch sessions"
            description="Off: Open Bot Police pauses and reviews nothing until you turn it back on."
            control={
              <Switch
                aria-label="Watch sessions"
                checked={settings.enabled}
                onCheckedChange={(enabled) => void save({ enabled })}
              />
            }
          />
          <SettingsRow
            title="Show in the menu bar"
            description="The number of open issues, and a menu to pause or open Open Bot Police."
            control={
              <Switch
                aria-label="Show in the menu bar"
                checked={prefs?.menu_bar ?? true}
                disabled={!prefs}
                onCheckedChange={(menu_bar) => change({ menu_bar })}
              />
            }
          />
        </SettingsGroup>
      </SettingsSection>
      <SettingsSection title="Start over">
        <SettingsGroup>
          <SettingsRow
            title="Reset Open Bot Police"
            description="Forgets every issue, session and project. Your model, sign-ins and settings stay."
            control={<ResetButton />}
          />
        </SettingsGroup>
      </SettingsSection>
    </>
  );
}

/** Reset, asked once more before it's done. */
function ResetButton() {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const open = useSensor((store) => store.state?.counts.open ?? 0);
  const reset = () => {
    setBusy(true);
    void api
      .reset()
      .then(async () => {
        setAsking(false);
        useNav.getState().forget();
        notify.success("Open Bot Police was reset.");
        await useSensor.getState().refresh();
        await useBoard.getState().load();
      })
      .catch((error: unknown) => notify.error(errorMessage(error)))
      .finally(() => setBusy(false));
  };
  return (
    <>
      <Button variant="destructive" className="rounded-full px-4" onClick={() => setAsking(true)}>
        Reset…
      </Button>
      <Dialog open={asking} onOpenChange={setAsking}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Reset Open Bot Police?</DialogTitle>
            <DialogDescription>
              Open Bot Police forgets {open ? `all ${open} open issues and` : "all its issues,"} every session
              and project, and starts again from what your agents do next. This can't be undone.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="ghost" className="sensor-fill-button px-4" onClick={() => setAsking(false)}>
              Cancel
            </Button>
            <Button className="sensor-danger px-4" disabled={busy} onClick={reset}>
              Reset
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
