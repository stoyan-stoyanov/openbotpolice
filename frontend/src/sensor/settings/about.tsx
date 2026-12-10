import { useEffect, useState } from "react";
import { SettingsSection } from "@/components/settings-layout";
import { api } from "@/lib/api";
import { useAgents } from "../agents";
import { listed } from "../format";

/** Settings › About: the version, and where Sensor keeps its data. */
export function AboutSection() {
  const agents = useAgents();
  const [dataDir, setDataDir] = useState("");
  useEffect(() => {
    void api
      .health()
      .then((health) => setDataDir(health.data_dir))
      .catch(() => undefined);
  }, []);
  return (
    <SettingsSection title="Open Bot Police">
      <div className="sensor-group space-y-2 px-4 py-3.5 text-sm">
        <p>Version {__APP_VERSION__}</p>
        <p className="text-xs text-muted-foreground">
          Reviews {listed(agents.map((agent) => agent.name)) || "coding agents'"} sessions with a second
          model. MIT licensed.
        </p>
        {dataDir ? <p className="break-all text-xs text-muted-foreground">Data: {dataDir}</p> : null}
      </div>
    </SettingsSection>
  );
}
