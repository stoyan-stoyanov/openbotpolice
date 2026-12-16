import type { CatalogueProvider } from "./models";
import { request } from "./transport";
import type {
  Connections,
  Finding,
  FindingFilters,
  ModelSpec,
  Project,
  Schemas,
  SensorState,
  Settings,
} from "./types";

export type SecretKey = keyof Connections["secrets"];

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
});

/** The engine's routes, one function each. */
export const api = {
  health: () => request<Schemas["Health"]>("/health"),
  state: (signal?: AbortSignal) => request<SensorState>("/api/state", { signal }),
  analytics: (days: number) => request<Schemas["Analytics"]>(`/api/analytics?days=${days}`),
  sessions: (days: number, limit?: number) =>
    request<Schemas["Session"][]>(`/api/sessions?days=${days}${limit ? `&limit=${limit}` : ""}`),
  steer: () => request<Schemas["SteerState"]>("/api/steer"),
  setSteer: (tool: string, enabled: boolean) =>
    request<Schemas["SteerState"]>("/api/steer", json("PUT", { tool, enabled })),
  wake: () => request<Schemas["WakeState"]>("/api/wake"),
  settings: () => request<Settings>("/api/settings"),
  saveSettings: (settings: Settings) => request<Settings>("/api/settings", json("PUT", settings)),
  projects: () => request<Project[]>("/api/projects"),
  setProjects: (paths: string[], watched: boolean) =>
    request<Project[]>("/api/projects", json("PUT", { paths, watched })),
  reset: () => request<Schemas["ResetResult"]>("/api/reset", json("POST")),
  /** With `brief`, without what only an issue's own page shows: its evidence, summary and request. */
  findings: (filters: FindingFilters = {}) => {
    const query = new URLSearchParams(
      Object.entries(filters)
        .filter(([, value]) => Boolean(value))
        .map(([key, value]) => [key, String(value)]),
    ).toString();
    return request<Finding[]>(`/api/findings${query ? `?${query}` : ""}`);
  },
  finding: (id: string) => request<Finding>(`/api/findings/${encodeURIComponent(id)}`),
  ignore: (id: string) => request<Finding>(`/api/findings/${encodeURIComponent(id)}/ignore`, json("POST")),
  reopen: (id: string) => request<Finding>(`/api/findings/${encodeURIComponent(id)}/reopen`, json("POST")),
  send: (id: string, prompt: string) =>
    request<Schemas["SendResult"]>(`/api/findings/${encodeURIComponent(id)}/send`, json("POST", { prompt })),
  sendAll: (session: string, prompt: string, ids: string[]) =>
    request<Schemas["SendResult"]>(
      `/api/sessions/${encodeURIComponent(session)}/send`,
      json("POST", { prompt, ids }),
    ),
  notificationSettings: () => request<Schemas["NotificationSettings"]>("/api/notifications/settings"),
  saveNotificationSettings: (settings: Schemas["NotificationSettings"]) =>
    request<Schemas["NotificationSettings"]>("/api/notifications/settings", json("PUT", settings)),

  connections: () => request<Connections>("/api/connections"),
  reasoningOptions: (model: ModelSpec) =>
    request<Schemas["ReasoningOptions"]>("/api/models/reasoning-options", json("POST", model)),
  checkModel: (model: ModelSpec) => request<Schemas["ModelCheck"]>("/api/models/check", json("POST", model)),
  connectOllama: (baseUrl: string) =>
    request<Schemas["OllamaConfig"]>("/api/connections/ollama", json("PUT", { base_url: baseUrl })),
  catalogue: (provider: CatalogueProvider) =>
    request<{ models: Schemas["GatewayModel"][] }>(`/api/${provider}/models`),
  saveSecret: (key: SecretKey, value: string) =>
    request<void>(`/api/connections/secrets/${key}`, json("PUT", { value })),
  deleteSecret: (key: SecretKey) => request<void>(`/api/connections/secrets/${key}`, json("DELETE")),
  codexLogin: () => request<Schemas["CodexLogin"]>("/api/codex/login", json("POST")),
  codexCancelLogin: () => request<void>("/api/codex/login/cancel", json("POST")),
  codexLogout: () => request<void>("/api/codex/logout", json("POST")),
};
