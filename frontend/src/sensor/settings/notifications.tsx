import { SettingsError, SettingsGroup, SettingsRow, SettingsSection } from "@/components/settings-layout";
import { Switch } from "@/components/ui/switch";
import { useNotificationSettings, useSave } from "./save";

/** Settings › Notifications: what happens when Sensor finds an issue. */
export function NotificationsSection() {
  const { error, attempt } = useSave();
  const { prefs, change } = useNotificationSettings(attempt);
  if (!prefs) return null;
  return (
    <>
      <SettingsError error={error} />
      <SettingsSection title="When Open Bot Police finds an issue">
        <SettingsGroup>
          <SettingsRow
            title="Notify me"
            description="A desktop notification for each new issue."
            control={
              <Switch
                aria-label="Notify me"
                checked={prefs.desktop}
                onCheckedChange={(desktop) => change({ desktop })}
              />
            }
          />
          <SettingsRow
            title="Sound"
            description="Play the system sound."
            control={
              <Switch
                aria-label="Sound"
                checked={prefs.sound}
                disabled={!prefs.desktop}
                onCheckedChange={(sound) => change({ sound })}
              />
            }
          />
          <SettingsRow
            title="Show details"
            description="The issue and its session in the notification. Off: only that Open Bot Police found one."
            control={
              <Switch
                aria-label="Show details"
                checked={prefs.previews}
                disabled={!prefs.desktop}
                onCheckedChange={(previews) => change({ previews })}
              />
            }
          />
        </SettingsGroup>
      </SettingsSection>
    </>
  );
}
