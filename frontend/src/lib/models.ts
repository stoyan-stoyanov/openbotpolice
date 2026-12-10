import type { SecretKey } from "./api";
import type { CatalogueModel, Connections, ModelSpec } from "./types";

export type Provider = ModelSpec["provider"];

/** Providers whose models Sensor lists from their own catalogue, read with the user's key. */
export const CATALOGUE_PROVIDERS = ["openrouter", "vercel", "anthropic", "gemini"] as const;
export type CatalogueProvider = (typeof CATALOGUE_PROVIDERS)[number];

export function isCatalogueProvider(provider: string): provider is CatalogueProvider {
  return CATALOGUE_PROVIDERS.some((item) => item === provider);
}

/** The key a catalogue provider's models are read with. */
export function catalogueSecret(provider: CatalogueProvider): SecretKey {
  return `${provider}_api_key`;
}

/** Which model: its provider and id, as the menu and the analytics name it. */
export function modelKey(model: Pick<ModelSpec, "provider" | "model">): string {
  return `${model.provider}::${model.model}`;
}

/** A model key as people read it: "openrouter · x". */
export function modelLabel(key: string): string {
  return key.replace("::", " · ");
}

/** Which model on which server: what a check or the reasoning options answer for. */
export function endpointKey(model: ModelSpec): string {
  return `${modelKey(model)}::${model.base_url ?? ""}`;
}

/** Providers reached with an API key. A catalogue lists their models; OpenAI's are typed by id. */
export const keyProviders: Array<{
  id: Exclude<Provider, "codex" | "ollama" | "openai-compatible">;
  name: string;
  secret: SecretKey;
  placeholder: string;
  description: string;
}> = [
  {
    id: "openrouter",
    name: "OpenRouter",
    secret: "openrouter_api_key",
    placeholder: "sk-or-…",
    description: "Models from many providers with one key.",
  },
  {
    id: "vercel",
    name: "Vercel AI Gateway",
    secret: "vercel_api_key",
    placeholder: "vck_…",
    description: "Models through Vercel's gateway.",
  },
  {
    id: "anthropic",
    name: "Anthropic",
    secret: "anthropic_api_key",
    placeholder: "sk-ant-…",
    description: "Claude models with an Anthropic key.",
  },
  {
    id: "openai",
    name: "OpenAI",
    secret: "openai_api_key",
    placeholder: "sk-…",
    description: "OpenAI's API with your key.",
  },
  {
    id: "gemini",
    name: "Google Gemini",
    secret: "gemini_api_key",
    placeholder: "AIza…",
    description: "Gemini models with a Google AI Studio key.",
  },
];

export function providerName(provider: Provider): string {
  if (provider === "codex") return "ChatGPT";
  if (provider === "ollama") return "Ollama";
  if (provider === "openai-compatible") return "Local server";
  return keyProviders.find((item) => item.id === provider)?.name ?? provider;
}

export function connected(connections: Connections, provider: Provider): boolean {
  if (provider === "codex") return connections.codex.connected;
  if (provider === "ollama") return Boolean(connections.ollama?.connected);
  if (provider === "openai-compatible") return true;
  const key = keyProviders.find((item) => item.id === provider);
  return Boolean(key && connections.secrets[key.secret]);
}

/** The models a provider offers, as far as the app has read them. */
export function catalogue(
  provider: Provider,
  connections: Connections,
  catalogues: Partial<Record<CatalogueProvider, CatalogueModel[]>>,
): CatalogueModel[] {
  if (provider === "codex") return connections.codex_models;
  if (provider === "ollama") return connections.ollama?.models ?? [];
  if (isCatalogueProvider(provider)) return catalogues[provider] ?? [];
  return [];
}
