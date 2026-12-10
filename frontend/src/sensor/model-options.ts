import { useEffect, useMemo } from "react";
import { catalogue, connected, modelKey, providerName, type Provider } from "@/lib/models";
import type { ModelSpec } from "@/lib/types";
import { useProviders } from "./connections";

/** A model in the menu: its key, what it's called, and the provider it's listed under. */
export interface ModelOption {
  key: string;
  provider: ModelSpec["provider"];
  model: string;
  name: string;
  detail: string;
  group: string;
}

/** The providers whose models the menu lists, in its order. */
const LISTED: Provider[] = ["codex", "anthropic", "openrouter", "vercel", "gemini", "ollama"];

/** Every connected provider's models as rows, with `current` always among them. */
export function useModelOptions(current: ModelSpec | null) {
  const connections = useProviders((state) => state.connections);
  const catalogues = useProviders((state) => state.catalogues);
  const loadConnections = useProviders((state) => state.loadConnections);
  const loadCatalogues = useProviders((state) => state.loadCatalogues);
  const secrets = JSON.stringify(connections?.secrets ?? {});

  useEffect(() => {
    void loadConnections();
  }, [loadConnections]);
  useEffect(() => {
    if (secrets !== "{}") void loadCatalogues();
  }, [secrets, loadCatalogues]);

  const options = useMemo(() => {
    const rows: ModelOption[] = [];
    if (connections) {
      for (const provider of LISTED) {
        if (!connected(connections, provider)) continue;
        for (const item of catalogue(provider, connections, catalogues)) {
          rows.push({
            key: modelKey({ provider, model: item.id }),
            provider,
            model: item.id,
            name: item.name || item.id,
            detail: `${providerName(provider)} · ${item.id}`,
            group: providerName(provider),
          });
        }
      }
    }
    if (current && !rows.some((row) => row.key === modelKey(current))) {
      rows.unshift({
        key: modelKey(current),
        provider: current.provider,
        model: current.model,
        name: current.model,
        detail: providerName(current.provider),
        group: "Chosen",
      });
    }
    return rows;
  }, [connections, catalogues, current]);

  const selectedKey = current ? modelKey(current) : "";
  const selectedName =
    options.find((option) => option.key === selectedKey)?.name ?? current?.model ?? "Choose a model";

  function specFor(key: string): ModelSpec | null {
    const option = options.find((item) => item.key === key);
    if (!option) return null;
    const same = current && modelKey(current) === key;
    return {
      provider: option.provider,
      model: option.model,
      base_url: same ? (current.base_url ?? null) : null,
      reasoning_effort: same ? (current.reasoning_effort ?? null) : null,
    };
  }

  return { options, selectedKey, selectedName, specFor, loading: !connections };
}
