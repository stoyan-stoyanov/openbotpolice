import { create } from "zustand";
import { api, type SecretKey } from "@/lib/api";
import { CATALOGUE_PROVIDERS, catalogueSecret, type CatalogueProvider } from "@/lib/models";
import { openExternal } from "@/lib/platform";
import type { CatalogueModel, Connections } from "@/lib/types";
import { errorMessage } from "@/lib/utils";

const message = (error: unknown) => errorMessage(error, "Something went wrong");

/** The catalogue provider a key is for, if any: saving or forgetting it lists its models again. */
const catalogueOf = (key: SecretKey) =>
  CATALOGUE_PROVIDERS.find((provider) => catalogueSecret(provider) === key);

/** The model providers: what's connected, and the models each connected one offers. */
export const useProviders = create<{
  connections: Connections | null;
  catalogues: Partial<Record<CatalogueProvider, CatalogueModel[]>>;
  action: string | null;
  error: string | null;
  loadConnections: () => Promise<Connections | null>;
  loadCatalogues: () => Promise<void>;
  saveKey: (key: SecretKey, value: string) => Promise<void>;
  forgetKey: (key: SecretKey) => Promise<void>;
  startCodexLogin: () => Promise<void>;
  cancelCodexLogin: () => Promise<void>;
  signOutCodex: () => Promise<void>;
  connectOllama: (baseUrl: string) => Promise<void>;
}>((set, get) => {
  async function act(label: string, run: () => Promise<void>) {
    set({ action: label, error: null });
    try {
      await run();
    } catch (error) {
      set({ error: message(error) });
      throw error;
    } finally {
      set((state) => (state.action === label ? { action: null } : {}));
    }
  }
  async function catalogue(provider: CatalogueProvider) {
    const connections = get().connections;
    const models = connections?.secrets[catalogueSecret(provider)]
      ? await api
          .catalogue(provider)
          .then((reply) => reply.models)
          .catch(() => [])
      : [];
    set((state) => ({ catalogues: { ...state.catalogues, [provider]: models } }));
  }
  return {
    connections: null,
    catalogues: {},
    action: null,
    error: null,
    loadConnections: async () => {
      try {
        const connections = await api.connections();
        set({ connections });
        return connections;
      } catch (error) {
        set({ error: message(error) });
        return null;
      }
    },
    loadCatalogues: async () => {
      await Promise.all(CATALOGUE_PROVIDERS.map(catalogue));
    },
    saveKey: (key, value) =>
      act(`saving-${key}`, async () => {
        await api.saveSecret(key, value);
        await get().loadConnections();
        const provider = catalogueOf(key);
        if (provider) await catalogue(provider);
      }),
    forgetKey: (key) =>
      act(`forgetting-${key}`, async () => {
        await api.deleteSecret(key);
        await get().loadConnections();
        const provider = catalogueOf(key);
        if (provider) await catalogue(provider);
      }),
    startCodexLogin: () =>
      act("signing-in-codex", async () => {
        const { url } = await api.codexLogin();
        // In the user's own browser, where they're already signed in to ChatGPT.
        await openExternal(url);
        await get().loadConnections();
      }),
    cancelCodexLogin: async () => {
      await api.codexCancelLogin().catch(() => undefined);
      await get().loadConnections();
    },
    signOutCodex: () =>
      act("signing-out-codex", async () => {
        await api.codexLogout();
        await get().loadConnections();
      }),
    connectOllama: (baseUrl) =>
      act("connecting-ollama", async () => {
        await api.connectOllama(baseUrl);
        await get().loadConnections();
      }),
  };
});
