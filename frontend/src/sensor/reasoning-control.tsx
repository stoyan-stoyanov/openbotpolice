import { useEffect, useState } from "react";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api } from "@/lib/api";
import { isCatalogueProvider } from "@/lib/models";
import type { ModelSpec } from "@/lib/types";
import { errorMessage } from "@/lib/utils";
import { useProviders } from "./connections";

type Effort = NonNullable<ModelSpec["reasoning_effort"]>;
const labels: Record<Effort, string> = {
  none: "Off",
  enabled: "On",
  minimal: "Minimal",
  low: "Low",
  medium: "Medium",
  high: "High",
  xhigh: "Extra high",
  max: "Maximum",
  ultra: "Ultra",
};

const isEffort = (value: string): value is Effort => value in labels;

/** How hard the chosen model thinks: the levels the engine says it offers, or the provider's
 * default. */
export function ReasoningControl({
  model,
  onChange,
}: {
  model: ModelSpec;
  onChange: (effort: ModelSpec["reasoning_effort"]) => void | Promise<void>;
}) {
  const [options, setOptions] = useState<Effort[] | null | undefined>(undefined);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  // Refresh when catalogue discovery completes after the menu opened.
  const catalogue = useProviders((state) =>
    model.provider === "codex"
      ? state.connections?.codex_models
      : model.provider === "ollama"
        ? state.connections?.ollama
        : isCatalogueProvider(model.provider)
          ? state.catalogues[model.provider]
          : undefined,
  );
  const { provider, model: name, base_url } = model;
  useEffect(() => {
    let cancelled = false;
    void api
      .reasoningOptions({ provider, model: name, base_url })
      .then(({ efforts }) => {
        if (!cancelled) {
          setOptions(efforts);
          setError("");
        }
      })
      .catch(() => {
        if (!cancelled) setError("Could not load reasoning options. Reopen this menu to try again.");
      });
    return () => {
      cancelled = true;
    };
  }, [provider, name, base_url, catalogue]);

  const value = model.reasoning_effort ?? "default";
  const offered: Effort[] =
    options ?? (provider === "ollama" ? ["none", "enabled"] : ["low", "medium", "high"]);
  const unsupported = options?.length === 0;

  async function choose(next: string) {
    setSaving(true);
    setError("");
    try {
      await onChange(isEffort(next) ? next : null);
    } catch (failure) {
      setError(errorMessage(failure, "Could not save reasoning setting."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-2 border-t border-hairline p-3">
      <div className="flex items-center justify-between gap-4">
        <span className="text-xs font-medium">Reasoning effort</span>
        <Select
          value={value}
          onValueChange={(next) => void choose(next)}
          disabled={saving || options === undefined || (unsupported && value === "default")}
        >
          <SelectTrigger aria-label="Reasoning effort" size="sm" className="max-w-44 text-xs">
            <SelectValue />
          </SelectTrigger>
          <SelectContent position="popper" align="end">
            <SelectItem value="default">Provider default</SelectItem>
            {value !== "default" && !offered.includes(value) ? (
              <SelectItem value={value} disabled>
                {labels[value]} (unavailable)
              </SelectItem>
            ) : null}
            {offered.map((effort) => (
              <SelectItem key={effort} value={effort}>
                {labels[effort]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <p className="text-2xs leading-relaxed text-muted-foreground">
        {unsupported
          ? "This model does not offer a reasoning control."
          : options === null
            ? "This model does not advertise its reasoning options. Check that it supports the level you choose."
            : "Higher effort can take longer and use more tokens. Provider default keeps the model’s own setting."}
      </p>
      {error ? (
        <p role="alert" className="text-2xs text-destructive">
          {error}
        </p>
      ) : null}
    </div>
  );
}
