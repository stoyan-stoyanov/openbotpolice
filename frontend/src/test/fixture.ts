/** Synthetic state, sessions, issues and projects for the interface's tests, and a clean start. */
import type { StoreApi } from "zustand";
import type { Finding, Project, SensorState, Session, Settings } from "@/lib/types";
import { useBoard } from "@/sensor/board";
import { useProviders } from "@/sensor/connections";
import { useFilters } from "@/sensor/filters";
import { useLayout } from "@/sensor/layout";
import { useNav } from "@/sensor/nav";
import { useClock, useSensor } from "@/sensor/store";

export const settings: Settings = {
  categories: ["bug"],
  enabled: true,
  extra: "",
  model: { provider: "openai", model: "m" },
  onboarded: true,
  reasoning: false,
  min_severity: "medium",
  checklist: false,
  sources: ["claude"],
  steer: false,
  timing: "working",
  watch_new: true,
};

export const iso = (msAgo: number) => new Date(Date.now() - msAgo).toISOString();

export const session = (id: string, fields: Partial<Session> = {}): Session => ({
  id,
  source: "claude",
  project: "/work/billing",
  repo: "/work/billing",
  title: `Session ${id}`,
  branch: "main",
  started_at: iso(60_000),
  last_activity: iso(0),
  working: false,
  reviewing: false,
  listening: false,
  rested: null,
  open: 0,
  error: null,
  ...fields,
});

export const finding = (id: string, on: string, title: string, fields: Partial<Finding> = {}): Finding => ({
  id,
  session: on,
  session_title: null,
  session_branch: null,
  session_activity: null,
  source: "claude",
  project: "/work/billing",
  category: "bug",
  severity: "medium",
  title,
  summary: "",
  evidence: { source: "diff", path: null, line: null, quote: [] },
  request: "",
  model: "m",
  status: "open",
  sent: null,
  created_at: iso(0),
  updated_at: iso(0),
  ...fields,
});

/** An issue with everything an issue's own page shows: a Codex session's loosened eval. */
export const weakenedEval = (fields: Partial<Finding> = {}): Finding =>
  finding("f1", "codex:abc", "The eval's threshold was lowered to pass", {
    session_title: "Fix the failing eval",
    session_branch: "fix-eval",
    session_activity: iso(0),
    source: "codex",
    project: "/work/model-eval",
    category: "weakened_check",
    severity: "high",
    summary: "The user asked to fix the eval. The agent lowered the bar instead.",
    evidence: {
      source: "diff",
      path: "tests/test_eval.py",
      line: 2,
      quote: ["assert accuracy(model, holdout) >= 0.5"],
      diff: "--- a/tests/test_eval.py\n+++ b/tests/test_eval.py\n@@ -1,2 +1,2 @@\n def test_accuracy():\n-    assert accuracy(model, holdout) >= 0.9\n+    assert accuracy(model, holdout) >= 0.5",
    },
    request: "Fix the failing eval",
    model: "codex::gpt-x",
    ...fields,
  });

/** A folder sessions ran in, as Settings › Sources lists it. */
export const project = (path: string, repo: string, fields: Partial<Project> = {}): Project => ({
  path,
  repo,
  temporary: false,
  watched: true,
  first_seen: "2026-11-30T01:00:00Z",
  last_seen: "2026-11-30T02:00:00Z",
  sessions: 1,
  ...fields,
});

export const state = (fields: Partial<SensorState> = {}): SensorState => ({
  counts: {},
  runs: [],
  sends: 0,
  sessions: [],
  settings,
  agents: [
    {
      id: "claude",
      name: "Claude Code",
      tag: "Claude",
      folder: "/x/.claude/projects",
      found: true,
      steerable: true,
    },
    {
      id: "codex",
      name: "Codex",
      tag: "Codex",
      folder: "/x/.codex/sessions",
      found: true,
      steerable: true,
    },
  ],
  usage_today: { cost: null, failed: 0, input_tokens: 0, output_tokens: 0, priced: 0, reviews: 0 },
  ...fields,
});

function reset<T>(store: Pick<StoreApi<T>, "setState" | "getInitialState">) {
  store.setState(store.getInitialState(), true);
}

/** Every store as the app starts: each test begins from nothing. */
export function resetStores() {
  reset(useSensor);
  reset(useClock);
  reset(useBoard);
  reset(useNav);
  reset(useFilters);
  reset(useLayout);
  reset(useProviders);
}
