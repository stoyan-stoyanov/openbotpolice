import { LoaderCircle } from "lucide-react";
import { ThemeProvider } from "next-themes";
import { useEffect } from "react";
import { Toaster } from "@/components/ui/sonner";
import { api } from "@/lib/api";
import { isDesktop, isMac } from "@/lib/platform";
import { useBoard } from "@/sensor/board";
import { SEARCH_SUBMIT, SidebarResizer, SidebarToggle, Toolbar } from "@/sensor/chrome";
import { useFilters } from "@/sensor/filters";
import { focusSearch, startGlass, useGlassLayout } from "@/sensor/glass";
import { IssuePage } from "@/sensor/issue";
import { useLayout } from "@/sensor/layout";
import { useMenu, type Command } from "@/sensor/menu";
import { useNav } from "@/sensor/nav";
import { Onboarding } from "@/sensor/onboarding";
import { OverviewPage } from "@/sensor/overview";
import { ProjectPage } from "@/sensor/project";
import { SearchResults } from "@/sensor/search";
import { Settings, SettingsNav } from "@/sensor/settings";
import { ProjectsNav } from "@/sensor/sidebar";
import { useClock, useSensor } from "@/sensor/store";
import "@/sensor/sensor.css";

/** How often the engine's state is asked for, while the window shows. */
const POLL_MS = 3000;
/** How often relative times move on: "active 5 min ago". */
const CLOCK_MS = 30_000;

/** The shortcuts with ⌘ on a Mac and Ctrl elsewhere, by key. */
const SHORTCUTS: Partial<Record<string, Command>> = { f: "find", ",": "settings", "[": "back" };

function run(command: Command) {
  const nav = useNav.getState();
  if (command === "settings") nav.open("settings");
  else if (command === "back") nav.back();
  else if (command === "overview") nav.open("home");
  else if (command === "find") focusSearch();
  else if (command === "sidebar") useLayout.getState().toggle();
}

/** The main window's part of the menu bar: going between the overview, projects, issues and
 * Settings, and search. ⌘F, ⌘, and ⌘[ work in a browser too. */
function useMainMenu(ready: boolean) {
  const page = useNav((state) => state.page);
  useMenu(
    ready
      ? {
          settings: page !== "settings",
          find: page !== "settings",
          back: page !== "home",
          overview: page !== "home",
          sidebar: true,
        }
      : {},
    run,
  );
  useEffect(() => {
    const keys = (event: KeyboardEvent) => {
      // ⌘ on a Mac, where Ctrl moves around in text; Ctrl elsewhere.
      if (!ready || !(isMac ? event.metaKey : event.ctrlKey)) return;
      const sidebar = isMac ? event.ctrlKey && event.key === "s" : event.shiftKey && event.key === "S";
      // Elsewhere there's no menu bar to give Overview its shortcut.
      const overview = !isMac && event.shiftKey && event.key === "H";
      const command = sidebar ? "sidebar" : overview ? "overview" : SHORTCUTS[event.key];
      if (!command) return;
      event.preventDefault();
      run(command);
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, [ready]);
}

/** The sessions and issues for the sidebar and the overview, again whenever the engine's state
 * changes. */
function useBoardLoader() {
  // Issues change only when the counts do or one is sent to its agent; sessions when one starts,
  // works, comes to rest, is reviewed or renamed, or its review fails or works again.
  const counts = useSensor((store) => JSON.stringify(store.state?.counts ?? null));
  const sends = useSensor((store) => store.state?.sends ?? 0);
  const sessions = useSensor((store) =>
    JSON.stringify(
      store.state?.sessions.map((session) => [
        session.id,
        session.working,
        session.reviewing,
        session.rested,
        session.title,
        session.branch,
        session.error,
      ]),
    ),
  );
  useEffect(() => {
    void useBoard
      .getState()
      .loadFindings()
      .catch(() => undefined);
  }, [counts, sends]);
  useEffect(() => {
    void useBoard
      .getState()
      .loadSessions()
      .catch(() => undefined);
  }, [sessions]);
}

/** A split view, as macOS apps have one: the sidebar on the window's own material, and the content
 * beside it, opaque: the overview, a project's sessions with their issues, or one issue. */
function Main() {
  const page = useNav((state) => state.page);
  const sidebar = useLayout();
  // The engine stopped answering after the app had started: said, over what's now out of date.
  const error = useSensor((store) => store.error);
  // While there's a search, its results take the page's place.
  const searching = useFilters((state) => state.query.trim() !== "") && page !== "settings";
  useBoardLoader();
  useEffect(() => startGlass(() => window.dispatchEvent(new Event(SEARCH_SUBMIT))), []);
  useGlassLayout([page, sidebar.open, sidebar.width, searching, error].join(" "));
  // Esc leaves Settings.
  useEffect(() => {
    const back = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || document.querySelector("[role=dialog]")) return;
      if (event.target instanceof Element && event.target.closest("input, textarea, select")) return;
      if (useNav.getState().page === "settings") useNav.getState().back();
    };
    window.addEventListener("keydown", back);
    return () => window.removeEventListener("keydown", back);
  }, []);
  return (
    <div className="sensor-window">
      <SidebarToggle />
      {sidebar.open ? (
        <aside className="sensor-sidebar" aria-label="Sidebar" style={{ width: sidebar.width }}>
          <div data-tauri-drag-region className="sensor-titlebar-strip" />
          {page === "settings" ? <SettingsNav /> : <ProjectsNav />}
          <SidebarResizer />
        </aside>
      ) : null}
      <main className="sensor-content">
        <Toolbar search={page !== "settings"} />
        {error ? (
          <div className="sensor-notice high sensor-engine-error" role="alert">
            {error}
          </div>
        ) : null}
        <div className="sensor-content-body">
          {searching ? (
            <SearchResults />
          ) : page === "home" ? (
            <OverviewPage />
          ) : page === "project" ? (
            <ProjectPage />
          ) : page === "issue" ? (
            <IssuePage />
          ) : (
            <Settings />
          )}
        </div>
      </main>
    </div>
  );
}

function Shell() {
  // Only what decides which screen shows: the state itself changes with every poll.
  const loaded = useSensor((store) => store.state !== null);
  const onboarded = useSensor((store) => Boolean(store.state?.settings.onboarded));
  const error = useSensor((store) => store.error);
  const refresh = useSensor((store) => store.refresh);
  useMainMenu(onboarded);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void refresh();
    }, POLL_MS);
    // Relative times move on even while the engine has nothing new.
    const clock = window.setInterval(() => {
      if (document.visibilityState === "visible") useClock.setState({ now: Date.now() });
    }, CLOCK_MS);
    return () => {
      window.clearInterval(timer);
      window.clearInterval(clock);
    };
  }, [refresh]);

  // A click on a notification opens its finding.
  useEffect(() => {
    if (!isDesktop()) return;
    let stop: (() => void) | undefined;
    let cancelled = false;
    void import("@tauri-apps/api/event").then(({ listen }) =>
      listen<string>("notification-open", (event) => {
        const id = event.payload;
        if (!id) return useNav.getState().open("home");
        void api
          .finding(id)
          .then((finding) => useNav.getState().openIssue(finding.id, finding.session))
          .catch(() => useNav.getState().open("home"));
      }).then((unlisten) => (cancelled ? unlisten() : (stop = unlisten))),
    );
    return () => {
      cancelled = true;
      stop?.();
    };
  }, []);

  if (!loaded)
    return (
      <div className="sensor-onboarding flex items-center justify-center">
        <div data-tauri-drag-region className="sensor-titlebar absolute inset-x-0 top-0" />
        {error ? (
          <p role="alert" className="max-w-md text-center text-sm text-destructive">
            {error}
          </p>
        ) : (
          <p className="flex items-center gap-2 text-sm text-muted-foreground">
            <LoaderCircle className="size-4 animate-spin" /> Starting Sensor…
          </p>
        )}
      </div>
    );
  if (!onboarded) return <Onboarding />;
  return (
    <div className="sensor-shell">
      <Main />
    </div>
  );
}

export function App() {
  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem storageKey="sensor.theme">
      <Shell />
      <Toaster position="bottom-right" />
    </ThemeProvider>
  );
}
