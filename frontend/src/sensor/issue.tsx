import { ChevronLeft, ChevronRight, ClipboardCopy, Send } from "lucide-react";
import { useEffect, useRef } from "react";
import { Button } from "@/components/ui/button";
import { has } from "@/lib/platform";
import type { Finding, Session } from "@/lib/types";
import { useIssueActions } from "./actions";
import { inUse, useBoard, useSession, useSessionIssues } from "./board";
import { CATEGORIES } from "./categories";
import { kept, useFilters } from "./filters";
import { Details, IssueIcon, More, SendButtons, SendPreview } from "./finding";
import { issueState, sessionLabel } from "./format";
import { nextWaiting, ordered } from "./grouping";
import { useMenu, type Command } from "./menu";
import { useNav } from "./nav";
import { notify } from "./notify";
import { BackBar } from "./parts";
import { useNow } from "./store";

/** Without a menu bar, what Ctrl and these keys do. */
const CTRL_KEYS: Partial<Record<string, Command>> = {
  Enter: "send",
  Backspace: "ignore",
  ArrowUp: "previous",
  ArrowDown: "next",
};

type Props = {
  finding: Finding;
  at: number;
  count: number;
  sent: boolean;
  session: Session | undefined;
  sessionName: string;
  onStep: (by: number) => void;
  onChange: (finding: Finding) => void;
  onSent: (id: string) => void;
};

function Issue({ finding, at, count, sent, session, sessionName, onStep, onChange, onSent }: Props) {
  const back = useNav((state) => state.back);
  const now = useNow();
  const actions = useIssueActions(finding, inUse(session, now), onChange, onSent);
  const open = finding.status === "open";

  const commands: Partial<Record<Command, () => void>> = {
    "copy-prompt": actions.copyPrompt,
    "copy-markdown": actions.copyMarkdown,
    ...(open && !actions.busy ? { send: actions.primary, ignore: actions.ignore } : {}),
    ...(finding.status === "ignored" && !actions.busy ? { reopen: actions.reopen } : {}),
    ...(at > 0 ? { previous: () => onStep(-1) } : {}),
    ...(at < count - 1 ? { next: () => onStep(1) } : {}),
  };
  useMenu(Object.fromEntries(Object.keys(commands).map((command) => [command, true])), (command) =>
    commands[command]?.(),
  );

  // ← and → or j and k go between the issues; Esc backs out of sending, then goes back. Without a
  // menu bar (Linux, a browser) Ctrl does what the menu's ⌘ shortcuts do on macOS.
  const keys = useRef<(event: KeyboardEvent) => void>(() => undefined);
  useEffect(() => {
    keys.current = (event: KeyboardEvent) => {
      const { target } = event;
      if (event.defaultPrevented || event.altKey || event.metaKey) return;
      if (
        target instanceof Element &&
        target.closest(
          "input, textarea, select, [role=dialog], [role=separator], [data-slot=popover-content]",
        )
      )
        return;
      if (event.ctrlKey) {
        const command = has.menuBar() ? undefined : CTRL_KEYS[event.key];
        if (!command || !commands[command]) return;
        commands[command]?.();
      } else if (event.key === "Escape") (actions.confirming ? () => actions.setConfirming(false) : back)();
      else if (["j", "ArrowRight"].includes(event.key)) onStep(1);
      else if (["k", "ArrowLeft"].includes(event.key)) onStep(-1);
      else return;
      event.preventDefault();
    };
  });
  useEffect(() => {
    const listener = (event: KeyboardEvent) => keys.current(event);
    window.addEventListener("keydown", listener);
    return () => window.removeEventListener("keydown", listener);
  }, []);

  return (
    <div className="sensor-issue-page">
      <div className="sensor-scroll">
        <div className="sensor-page">
          <BackBar to={sessionName} />
          <header className="sensor-issue-head">
            <IssueIcon finding={finding} />
            <div className="min-w-0 flex-1">
              <p className="sensor-issue-kicker">
                {[
                  CATEGORIES[finding.category].label,
                  `${finding.severity[0].toUpperCase()}${finding.severity.slice(1)}`,
                  issueState(finding, now, sent),
                ].join(" · ")}
              </p>
              <h1 className="sensor-issue-title">{finding.title}</h1>
            </div>
          </header>
          {actions.confirming ? (
            <SendPreview title={`Send to ${actions.agent}`} prompt={actions.prompt} />
          ) : (
            <Details finding={finding} />
          )}
        </div>
      </div>
      <footer className="sensor-issue-bar">
        <div className="sensor-issue-bar-inner">
          <div className="sensor-stepper">
            <button type="button" aria-label="Previous issue" disabled={at === 0} onClick={() => onStep(-1)}>
              <ChevronLeft />
            </button>
            <span>
              {at + 1} of {count}
            </span>
            <button
              type="button"
              aria-label="Next issue"
              disabled={at === count - 1}
              onClick={() => onStep(1)}
            >
              <ChevronRight />
            </button>
          </div>
          <div className="flex-1" />
          {actions.confirming ? (
            <SendButtons
              busy={actions.busy}
              onCancel={() => actions.setConfirming(false)}
              onCopy={actions.copyInstead}
              onSend={actions.send}
            />
          ) : (
            <>
              <More onPrompt={actions.copyPrompt} onMarkdown={actions.copyMarkdown} />
              {open ? (
                <>
                  <Button
                    variant="ghost"
                    className="sensor-fill-button px-4"
                    disabled={actions.busy}
                    onClick={actions.ignore}
                  >
                    Ignore
                  </Button>
                  <Button className="sensor-primary px-5" onClick={actions.primary}>
                    {actions.copies ? (
                      <>
                        <ClipboardCopy /> Copy fix prompt
                      </>
                    ) : (
                      <>
                        <Send /> Send to {actions.agent}
                      </>
                    )}
                  </Button>
                </>
              ) : finding.status === "ignored" ? (
                <Button
                  variant="ghost"
                  className="sensor-fill-button px-4"
                  disabled={actions.busy}
                  onClick={actions.reopen}
                >
                  Reopen
                </Button>
              ) : null}
            </>
          )}
        </div>
      </footer>
    </div>
  );
}

/** One issue on its own page: what went wrong and the evidence, with its buttons always at the
 * bottom, Previous and Next among them. Doing it or ignoring it shows the next open issue; when none
 * are left, the session's list. */
export function IssuePage() {
  const session = useNav((state) => state.session);
  const issue = useNav((state) => state.issue);
  const openIssue = useNav((state) => state.openIssue);
  const known = useSession(session);
  const handled = useBoard((state) => state.handled);
  const handle = useBoard((state) => state.handle);
  const { findings, failed, retry, replace } = useSessionIssues(session);
  const category = useFilters((state) => state.category);
  const days = useFilters((state) => state.days);
  const all = ordered(findings ?? []);
  // The session page's issues, as filtered there; all of them for one the filters leave out.
  const shown = all.filter((item) => kept(item, { category, days }));
  const list = shown.some((item) => item.id === issue) ? shown : all;
  const at = list.findIndex((item) => item.id === issue);
  const finding = list[at];
  if (!finding) {
    // Still loading; or gone: reset, its project turned off, or a notification for one hidden now.
    if (!findings && !failed) return null;
    return (
      <div className="sensor-scroll">
        <div className="sensor-page">
          <BackBar to={known ? sessionLabel(known.title, known.project, known.branch).name : "Back"} />
          <div className="sensor-empty" role={failed ? "alert" : undefined}>
            <p>{failed ? "Couldn't load this issue" : "This issue isn't here any more"}</p>
            {failed ? (
              <button type="button" className="sensor-link" onClick={retry}>
                Try again
              </button>
            ) : null}
          </div>
        </div>
      </div>
    );
  }
  const { name } = sessionLabel(
    finding.session_title ?? known?.title,
    finding.project,
    finding.session_branch,
  );

  /** Past one issue: on to the next open one, or back to the session when none are left; unless
   * the user moved on while it was being done, as the answer can take a minute. */
  const advance = (done: string, handledNow: Set<string>) => {
    const nav = useNav.getState();
    if (nav.page !== "issue" || nav.issue !== done) return;
    const next = nextWaiting(list, handledNow, done);
    if (next) return openIssue(next.id);
    notify.success("Nothing left to look at in this session.");
    useNav.getState().back();
  };
  return (
    <Issue
      key={finding.id}
      finding={finding}
      at={at}
      count={list.length}
      sent={handled.has(finding.id)}
      session={known}
      sessionName={name}
      onStep={(by) => {
        const next = list[at + by];
        if (next) openIssue(next.id);
      }}
      onChange={(changed) => {
        replace(changed);
        if (changed.status !== "open") advance(changed.id, handled);
      }}
      onSent={(id) => {
        handle([id]);
        advance(id, new Set([...handled, id]));
      }}
    />
  );
}
