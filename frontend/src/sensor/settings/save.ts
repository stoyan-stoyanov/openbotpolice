import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Schemas, Settings } from "@/lib/types";
import { errorMessage } from "@/lib/utils";
import { useSensor } from "../store";

/** A section's saves, and why the last one failed. */
export function useSave() {
  const save = useSensor((store) => store.save);
  const [error, setError] = useState("");
  /** Does `work`, and says why if it fails. */
  const attempt = async (work: () => Promise<unknown>) => {
    setError("");
    try {
      await work();
    } catch (failure) {
      setError(errorMessage(failure));
    }
  };
  return { error, attempt, save: (changes: Partial<Settings>) => attempt(() => save(changes)) };
}

/** The notification settings, which the engine keeps apart from Sensor's own; a change shows once
 * the engine has it. */
export function useNotificationSettings(attempt: ReturnType<typeof useSave>["attempt"]) {
  const [prefs, setPrefs] = useState<Schemas["NotificationSettings"] | null>(null);
  useEffect(() => {
    void api
      .notificationSettings()
      .then(setPrefs)
      .catch(() => undefined);
  }, []);
  const change = (patch: Partial<Schemas["NotificationSettings"]>) => {
    if (prefs) void attempt(() => api.saveNotificationSettings({ ...prefs, ...patch }).then(setPrefs));
  };
  return { prefs, change };
}
