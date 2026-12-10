import { ArrowLeft, Check } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { SettingsGroup } from "@/components/settings-layout";
import { Button } from "@/components/ui/button";
import type { ModelSpec, Source } from "@/lib/types";
import { errorMessage } from "@/lib/utils";
import { useAgents } from "./agents";
import { listed } from "./format";
import { Providers, SensorModel } from "./providers";
import { Sources } from "./settings/sources";
import { useSensor } from "./store";

type Step = "model" | "sources";

function Frame({ step, children }: { step: Step; children: ReactNode }) {
  return (
    <div className="sensor-onboarding">
      <div data-tauri-drag-region className="sensor-titlebar" />
      <div className="mx-auto w-full max-w-2xl px-8 pb-12 pt-6">
        <p className="mb-1 text-xs font-medium text-muted-foreground">Step {step === "model" ? 1 : 2} of 2</p>
        {children}
      </div>
    </div>
  );
}

/** First run: pick Sensor's model, pick what it watches, done. */
export function Onboarding() {
  const state = useSensor((store) => store.state);
  const agents = useAgents();
  const refresh = useSensor((store) => store.refresh);
  const save = useSensor((store) => store.save);
  const [step, setStep] = useState<Step>("model");
  const [model, setModel] = useState<ModelSpec | null>(state?.settings.model ?? null);
  const [sources, setSources] = useState<Source[]>(
    state?.settings.sources ?? state?.agents.map((agent) => agent.id) ?? [],
  );
  const [error, setError] = useState("");
  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function chooseModel(next: ModelSpec) {
    setError("");
    try {
      await save({ model: next });
      setModel(next);
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }

  async function finish() {
    setError("");
    try {
      await save({ model, sources, onboarded: true, enabled: true });
      await refresh();
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }

  if (step === "model")
    return (
      <Frame step="model">
        <h1 className="text-2xl font-semibold tracking-[-0.015em]">Pick a reviewer model</h1>
        <p className="mb-6 mt-1 text-sm text-muted-foreground">
          Open Bot Police watches what {listed(agents.map((agent) => agent.name)) || "coding agents"} do with
          a second model to keep them aligned with what you asked. Sign in or add a key, then choose it.
        </p>
        <Providers />
        <SettingsGroup className="mt-4">
          <SensorModel model={model} onChange={chooseModel} />
        </SettingsGroup>
        {error ? (
          <p role="alert" className="mt-3 text-sm text-destructive">
            {error}
          </p>
        ) : null}
        <div className="mt-6 flex justify-end">
          <Button disabled={!model} onClick={() => setStep("sources")}>
            Continue
          </Button>
        </div>
      </Frame>
    );

  return (
    <Frame step="sources">
      <h1 className="text-2xl font-semibold tracking-[-0.015em]">What to watch</h1>
      <p className="mb-6 mt-1 text-sm text-muted-foreground">
        Open Bot Police reads these sessions on this computer as they're written. It never changes them.
      </p>
      <Sources sources={sources} onChange={setSources} />
      <p className="mt-4 flex items-start gap-1.5 text-xs text-muted-foreground">
        <Check className="mt-0.5 size-3 shrink-0" />
        What a session does goes only to the model you picked. Everything else stays on this computer, and you
        can turn off any project in Settings.
      </p>
      {error ? (
        <p role="alert" className="mt-3 text-sm text-destructive">
          {error}
        </p>
      ) : null}
      <div className="mt-6 flex justify-between">
        <Button variant="ghost" onClick={() => setStep("model")}>
          <ArrowLeft /> Back
        </Button>
        <Button disabled={!sources.length} onClick={() => void finish()}>
          Start watching
        </Button>
      </div>
    </Frame>
  );
}
