import { useEffect, useState } from "react";
import { SettingsGroup, SettingsRow, SettingsSection } from "@/components/settings-layout";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { checkForUpdate, installUpdate, restartToUpdate, useAppUpdate } from "@/lib/app-update";
import { has, isDesktop } from "@/lib/platform";
import { useAgents } from "../agents";
import { listed } from "../format";

function Updates() {
  const update = useAppUpdate();
  if (!isDesktop() || import.meta.env.DEV) return null;
  if (!has.updates()) {
    return (
      <SettingsSection title="Updates">
        <SettingsGroup>
          {has.debPackage() ? (
            <SettingsRow
              title="Installed from the .deb"
              description="The .deb doesn't update itself. Download the newer one from GitHub Releases and install it with your package manager."
              control={null}
            />
          ) : (
            <SettingsRow
              title="Built from source"
              description="This build doesn't update itself. Pull the latest code and build again to update."
              control={null}
            />
          )}
        </SettingsGroup>
      </SettingsSection>
    );
  }
  const busy = update.status === "checking" || update.status === "installing";
  const title =
    update.status === "available"
      ? `Version ${update.next} is available`
      : update.status === "ready"
        ? `Version ${update.next} is installed`
        : update.status === "installing"
          ? `Installing ${update.next}…`
          : update.status === "current"
            ? "Open Bot Police is up to date"
            : "Updates";
  const description =
    update.status === "error"
      ? `Could not check for updates: ${update.error}`
      : "Open Bot Police checks for new releases on launch and a few times a day.";
  const action =
    update.status === "available"
      ? "Install and restart"
      : update.status === "ready"
        ? "Restart"
        : update.status === "checking"
          ? "Checking…"
          : "Check for updates";
  return (
    <SettingsSection title="Updates">
      <SettingsGroup>
        <SettingsRow
          title={title}
          description={description}
          control={
            <Button
              size="sm"
              variant={update.status === "available" || update.status === "ready" ? "default" : "secondary"}
              disabled={busy}
              onClick={() =>
                void (update.status === "available"
                  ? installUpdate()
                  : update.status === "ready"
                    ? restartToUpdate()
                    : checkForUpdate())
              }
            >
              {action}
            </Button>
          }
        />
        {update.status === "available" && update.notes ? (
          <div className="max-h-64 overflow-y-auto px-4 py-3 text-xs leading-5 whitespace-pre-wrap text-muted-foreground">
            {update.notes}
          </div>
        ) : null}
      </SettingsGroup>
    </SettingsSection>
  );
}

/** Settings › About: the version, data folder, and in-app updates. */
export function AboutSection() {
  const agents = useAgents();
  const update = useAppUpdate();
  const [dataDir, setDataDir] = useState("");
  useEffect(() => {
    void api
      .health()
      .then((health) => setDataDir(health.data_dir))
      .catch(() => undefined);
  }, []);
  return (
    <>
      <SettingsSection title="Open Bot Police">
        <div className="sensor-group space-y-2 px-4 py-3.5 text-sm">
          <p>Version {update.version ?? __APP_VERSION__}</p>
          <p className="text-xs text-muted-foreground">
            Reviews {listed(agents.map((agent) => agent.name)) || "coding agents'"} sessions with a second
            model. MIT licensed.
          </p>
          {dataDir ? <p className="break-all text-xs text-muted-foreground">Data: {dataDir}</p> : null}
        </div>
      </SettingsSection>
      <Updates />
    </>
  );
}
