import { SettingsError, SettingsGroup, SettingsSection } from "@/components/settings-layout";
import type { Settings } from "@/lib/types";
import { useSave } from "./save";
import { Providers, SensorModel } from "../providers";

/** Settings › Model: the model Sensor reviews with, and the ways to reach one. */
export function ModelSection({ settings }: { settings: Settings }) {
  const { error, save } = useSave();
  return (
    <>
      <SettingsError error={error} />
      <SettingsSection title="Review with">
        <SettingsGroup>
          <SensorModel model={settings.model ?? null} onChange={(model) => save({ model })} />
        </SettingsGroup>
      </SettingsSection>
      <SettingsSection
        title="Sign in or add a key"
        description="Open Bot Police sends a session's work only to the model you pick."
      >
        <Providers />
      </SettingsSection>
    </>
  );
}
