import { Check, CircleAlert, LoaderCircle } from "lucide-react";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { ProviderLogo } from "@/components/provider-logo";
import { SettingsGroup } from "@/components/settings-layout";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, type SecretKey } from "@/lib/api";
import { connected, endpointKey, keyProviders, type Provider } from "@/lib/models";
import type { ModelSpec } from "@/lib/types";
import { errorMessage } from "@/lib/utils";
import { useProviders } from "./connections";
import { ModelMenu } from "./model-menu";
import { useModelOptions } from "./model-options";

/** How often a ChatGPT sign-in under way is asked about. */
const SIGN_IN_POLL_MS = 1500;

function ProviderRow({
  provider,
  name,
  description,
  status,
  children,
}: {
  provider: Provider;
  name: string;
  description: string;
  status: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="px-4 py-3.5">
      <div className="flex items-center gap-3">
        <ProviderLogo provider={provider} className="size-5" />
        <div className="min-w-0 flex-1">
          <p className="text-base font-medium">{name}</p>
          <p className="text-xs text-muted-foreground">{description}</p>
        </div>
        <div className="shrink-0">{status}</div>
      </div>
      {children ? <div className="mt-3 pl-8">{children}</div> : null}
    </div>
  );
}

function ChatGPT() {
  const status = useProviders((state) => state.connections?.codex);
  const action = useProviders((state) => state.action);
  const loadConnections = useProviders((state) => state.loadConnections);
  const start = useProviders((state) => state.startCodexLogin);
  const cancel = useProviders((state) => state.cancelCodexLogin);
  const signOut = useProviders((state) => state.signOutCodex);
  const signingIn = Boolean(status?.signing_in);
  // The sign-in lands on a listener in the engine, so the only way to see it finish is to ask.
  useEffect(() => {
    if (!signingIn) return;
    const timer = window.setInterval(() => void loadConnections(), SIGN_IN_POLL_MS);
    return () => window.clearInterval(timer);
  }, [signingIn, loadConnections]);
  return (
    <ProviderRow
      provider="codex"
      name="ChatGPT"
      description="Your ChatGPT Plus or Pro subscription."
      status={
        status?.connected ? (
          <span className="inline-flex items-center gap-2">
            <span className="max-w-48 truncate text-xs text-success">{status.email || "Signed in"}</span>
            <Button variant="ghost" size="xs" onClick={() => void signOut().catch(() => undefined)}>
              Sign out
            </Button>
          </span>
        ) : signingIn ? (
          <span className="inline-flex items-center gap-2 text-xs text-muted-foreground">
            <LoaderCircle className="size-3.5 animate-spin" /> Finish in your browser
            <Button variant="ghost" size="xs" onClick={() => void cancel()}>
              Cancel
            </Button>
          </span>
        ) : (
          <Button
            size="sm"
            variant="secondary"
            disabled={action === "signing-in-codex"}
            onClick={() => void start().catch(() => undefined)}
          >
            Sign in
          </Button>
        )
      }
    >
      {status?.error ? (
        <p className="flex items-start gap-1.5 text-xs text-destructive">
          <CircleAlert className="mt-0.5 size-3 shrink-0" /> {status.error}
        </p>
      ) : null}
    </ProviderRow>
  );
}

/** A saved key: Connected, and the way back, Disconnect, which forgets it. */
function Connected({ secret }: { secret: SecretKey }) {
  const forgetKey = useProviders((state) => state.forgetKey);
  const busy = useProviders((state) => state.action === `forgetting-${secret}`);
  return (
    <span className="inline-flex items-center gap-2">
      <span className="text-xs text-success">Connected</span>
      <Button
        type="button"
        variant="ghost"
        size="xs"
        disabled={busy}
        // The banner above carries a failure, such as a key set in the app's environment.
        onClick={() => void forgetKey(secret).catch(() => undefined)}
      >
        {busy ? "Removing…" : "Disconnect"}
      </Button>
    </span>
  );
}

function KeyProvider({ provider }: { provider: (typeof keyProviders)[number] }) {
  const saved = useProviders((state) => Boolean(state.connections?.secrets[provider.secret]));
  const saving = useProviders((state) => state.action === `saving-${provider.secret}`);
  const saveKey = useProviders((state) => state.saveKey);
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState("");
  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      await saveKey(provider.secret, value.trim());
      setValue("");
      setOpen(false);
    } catch {
      // The error shows above the list.
    }
  }
  return (
    <ProviderRow
      provider={provider.id}
      name={provider.name}
      description={provider.description}
      status={
        saved || !open ? (
          saved ? (
            <Connected secret={provider.secret} />
          ) : (
            <Button size="sm" variant="secondary" onClick={() => setOpen(true)}>
              Add key
            </Button>
          )
        ) : null
      }
    >
      {open && !saved ? (
        <form className="flex gap-2" onSubmit={(event) => void submit(event)}>
          <Input
            type="password"
            autoFocus
            value={value}
            placeholder={provider.placeholder}
            aria-label={`${provider.name} API key`}
            onChange={(event) => setValue(event.target.value)}
          />
          <Button type="submit" size="sm" disabled={!value.trim() || saving}>
            {saving ? "Checking…" : "Save"}
          </Button>
          <Button type="button" size="sm" variant="ghost" onClick={() => setOpen(false)}>
            Cancel
          </Button>
        </form>
      ) : null}
    </ProviderRow>
  );
}

function Ollama() {
  const ollama = useProviders((state) => state.connections?.ollama);
  const busy = useProviders((state) => state.action === "connecting-ollama");
  const connect = useProviders((state) => state.connectOllama);
  const [address, setAddress] = useState(ollama?.base_url ?? "http://127.0.0.1:11434");
  return (
    <ProviderRow
      provider="ollama"
      name="Ollama"
      description="Models running on this computer or your own server."
      status={
        ollama?.connected ? (
          <span className="text-xs text-success">
            {ollama.models.length === 1 ? "1 model" : `${ollama.models.length} models`}
          </span>
        ) : null
      }
    >
      <form
        className="flex gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          void connect(address.trim()).catch(() => undefined);
        }}
      >
        <Input
          value={address}
          aria-label="Ollama address"
          onChange={(event) => setAddress(event.target.value)}
        />
        <Button type="submit" size="sm" variant="secondary" disabled={busy || !address.trim()}>
          {busy ? "Connecting…" : ollama?.connected ? "Refresh" : "Connect"}
        </Button>
      </form>
    </ProviderRow>
  );
}

/** Every way to reach a model: sign in to ChatGPT, add a key, or connect a local server. */
export function Providers() {
  const error = useProviders((state) => state.error);
  const loadConnections = useProviders((state) => state.loadConnections);
  useEffect(() => {
    void loadConnections();
  }, [loadConnections]);
  return (
    <>
      {error ? (
        <p role="alert" className="mb-3 text-sm text-destructive">
          {error}
        </p>
      ) : null}
      <SettingsGroup>
        <ChatGPT />
        {keyProviders.map((provider) => (
          <KeyProvider key={provider.id} provider={provider} />
        ))}
        <Ollama />
      </SettingsGroup>
    </>
  );
}

/** A model typed by id: OpenAI's, or one on a local OpenAI-compatible server. */
function TypedModel({ onChoose }: { onChoose: (model: ModelSpec) => void }) {
  const openai = useProviders((state) =>
    state.connections ? connected(state.connections, "openai") : false,
  );
  const [id, setId] = useState("");
  const [server, setServer] = useState("");
  const local = !openai || server.trim() !== "";
  return (
    <form
      className="mt-3 flex flex-wrap gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        onChoose(
          local
            ? { provider: "openai-compatible", model: id.trim(), base_url: server.trim() }
            : { provider: "openai", model: id.trim() },
        );
      }}
    >
      <Input
        className="min-w-40 flex-1"
        value={id}
        aria-label="Model id"
        placeholder={openai ? "OpenAI model id, e.g. gpt-5.2" : "Model id"}
        onChange={(event) => setId(event.target.value)}
      />
      <Input
        className="min-w-40 flex-1"
        value={server}
        aria-label="Server address"
        placeholder={openai ? "Or a local server's address" : "Local server, e.g. http://127.0.0.1:1234/v1"}
        onChange={(event) => setServer(event.target.value)}
      />
      <Button type="submit" size="sm" variant="secondary" disabled={!id.trim() || (local && !server.trim())}>
        Use
      </Button>
    </form>
  );
}

/** Which model Sensor reviews with, and whether it answers. */
export function SensorModel({
  model,
  onChange,
}: {
  model: ModelSpec | null;
  onChange: (model: ModelSpec) => Promise<unknown>;
}) {
  const { options, selectedKey, selectedName, specFor, loading } = useModelOptions(model);
  type TestResult = { ok: boolean; error: string | null } | "checking";
  const key = model ? endpointKey(model) : "";
  // A test answers for the model it was run on; choosing another clears it.
  const [checked, setChecked] = useState<{ key: string; result: TestResult } | null>(null);
  const check = checked?.key === key ? checked.result : null;
  const setCheck = (result: TestResult) => setChecked({ key, result });
  async function choose(next: ModelSpec) {
    await onChange(next);
  }
  async function test() {
    if (!model) return;
    setCheck("checking");
    setCheck(
      await api.checkModel(model).catch((error: unknown) => ({ ok: false, error: errorMessage(error) })),
    );
  }
  return (
    <div className="px-4 py-3.5">
      <div className="flex items-center justify-between gap-4">
        <div className="min-w-0">
          <p className="text-base font-medium">Model</p>
          <p className="text-xs text-muted-foreground">
            Best from a different provider than the agents you watch.
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {model ? (
            <Button size="sm" variant="ghost" disabled={check === "checking"} onClick={() => void test()}>
              {check === "checking" ? "Checking…" : "Test"}
            </Button>
          ) : null}
          <ModelMenu
            options={options}
            loading={loading}
            selectedKey={selectedKey}
            selectedName={model ? selectedName : "Choose a model"}
            onChange={(choice) => {
              const spec = specFor(choice);
              if (spec) void choose(spec);
            }}
            currentModel={model ?? undefined}
            onReasoningChange={
              model ? (effort) => choose({ ...model, reasoning_effort: effort ?? null }) : undefined
            }
            label="Reviewer model"
            align="end"
            className="max-w-56"
          />
        </div>
      </div>
      {check && check !== "checking" ? (
        <p
          className={`mt-2 flex items-start gap-1.5 text-xs ${check.ok ? "text-success" : "text-destructive"}`}
        >
          {check.ok ? (
            <Check className="mt-0.5 size-3 shrink-0" />
          ) : (
            <CircleAlert className="mt-0.5 size-3 shrink-0" />
          )}
          {check.ok ? "The model answered." : check.error}
        </p>
      ) : null}
      <TypedModel onChoose={(next) => void choose(next)} />
    </div>
  );
}
