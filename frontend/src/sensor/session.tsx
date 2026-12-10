import { Ban, CircleCheck, ClipboardCopy, Search, Send, TriangleAlert, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { Category } from "@/lib/types";
import { useFixAll } from "./actions";
import { agentName, copiesInUse } from "./agents";
import { inUse, useBoard, useLoadOlder, useSession, useSessionIssues } from "./board";
import { CATEGORIES, CATEGORY_IDS } from "./categories";
import { filtered, kept, useFilters } from "./filters";
import { SendButtons, SendPreview } from "./finding";
import { placeName, sessionLabel, timeAgo } from "./format";
import { ordered, projectOf } from "./grouping";
import { useNav } from "./nav";
import { BackBar, PopUp, Tile } from "./parts";
import { IssueRow } from "./rows";
import { useNow } from "./store";

/** A category and how recent: the issues a session page shows, kept between launches. */
function Controls() {
  const filters = useFilters();
  return (
    <div className="sensor-controls">
      <PopUp<Category | "all">
        label="Category"
        value={filters.category}
        options={[
          ["all", "All categories"],
          ...CATEGORY_IDS.map((key): [Category, string] => [key, CATEGORIES[key].label]),
        ]}
        onChange={(category) => filters.set({ category })}
      />
      <PopUp<0 | 1 | 7>
        label="Time"
        value={filters.days}
        options={[
          [0, "Any time"],
          [1, "Today"],
          [7, "Last 7 days"],
        ]}
        onChange={(days) => filters.set({ days })}
      />
      {filtered(filters) ? (
        <button type="button" className="sensor-clear-filters" onClick={filters.clear}>
          <X aria-hidden="true" /> Clear
        </button>
      ) : null}
    </div>
  );
}

/** A session: its issues, open ones first, each opening its own page, narrowed by the filters; and
 * Fix all, which sends the fix for every open issue shown in one prompt. */
export function SessionPage() {
  const session = useNav((state) => state.session);
  const openIssue = useNav((state) => state.openIssue);
  const now = useNow();
  const older = useBoard((state) => state.older);
  const handled = useBoard((state) => state.handled);
  const handle = useBoard((state) => state.handle);
  const { findings, failed, retry } = useSessionIssues(session);
  const category = useFilters((state) => state.category);
  const days = useFilters((state) => state.days);
  const all = ordered(findings ?? []);
  const list = all.filter((item) => kept(item, { category, days }));
  const open = list.filter((item) => item.status === "open");
  // One from before the week, opened from search, is among the months the board loads for it.
  const known = useSession(session);
  useLoadOlder(Boolean(session) && !known && older === null);
  const waiting = open.filter((item) => !handled.has(item.id));
  // Fix all asks for the ones not sent yet; when every one was, for all of them again.
  const toFix = waiting.length ? waiting : open;
  const fixAll = useFixAll(session ?? "", inUse(known, now), handle);

  if (!session) return null;
  const settled = list.filter((item) => item.status !== "open");
  const top = all[0];
  const { name, where } = sessionLabel(
    top?.session_title ?? known?.title,
    top?.project ?? known?.project ?? "",
    top?.session_branch ?? known?.branch,
  );
  const source = top?.source ?? known?.source;
  const project = projectOf(known) || top?.project || "";
  const allOpen = all.filter((item) => item.status === "open").length;
  const allIgnored = all.filter((item) => item.status === "ignored").length;

  return (
    <div className="sensor-scroll">
      <div className="sensor-page">
        <BackBar to={placeName(project) || "Overview"} />
        <div className="sensor-page-head">
          <h1 className="sensor-large-title sensor-wrap">{name}</h1>
          {open.length ? (
            <Button
              className="sensor-primary sensor-fix-all px-5"
              disabled={fixAll.busy || Boolean(fixAll.shown)}
              onClick={() => fixAll.start(toFix)}
            >
              {inUse(known, now) && source && copiesInUse(source) ? <ClipboardCopy /> : <Send />} Fix all
            </Button>
          ) : null}
        </div>
        <p className="sensor-subtitle">
          {[
            source ? agentName(source) : "",
            where,
            known ? `active ${timeAgo(known.last_activity, now)}` : "",
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
        {fixAll.shown ? (
          <div className="sensor-fix-all-card">
            <SendPreview
              title={`Send ${fixAll.shown.ids.length} ${fixAll.shown.ids.length === 1 ? "fix" : "fixes"} to ${fixAll.shown.agent}`}
              prompt={fixAll.shown.prompt}
            />
            <div className="sensor-issue-actions">
              <SendButtons
                busy={fixAll.busy}
                onCancel={fixAll.cancel}
                onCopy={fixAll.copyInstead}
                onSend={fixAll.send}
              />
            </div>
          </div>
        ) : null}
        <div className="sensor-tiles three" aria-label="Issues">
          <Tile
            icon={<TriangleAlert />}
            label="Open"
            value={String(allOpen)}
            tone={allOpen ? "red" : "green"}
          />
          <Tile
            icon={<CircleCheck />}
            label="Fixed"
            value={String(all.length - allOpen - allIgnored)}
            tone="green"
          />
          <Tile icon={<Ban />} label="Ignored" value={String(allIgnored)} tone="gray" />
        </div>
        {all.length ? <Controls /> : null}
        {failed ? (
          <div className="sensor-empty" role="alert">
            <TriangleAlert aria-hidden="true" />
            <p>Couldn't load this session's issues</p>
            <button type="button" className="sensor-link" onClick={retry}>
              Try again
            </button>
          </div>
        ) : findings && !all.length ? (
          <div className="sensor-empty">
            <CircleCheck className="text-success" aria-hidden="true" />
            <p>No issues</p>
          </div>
        ) : findings && !list.length ? (
          <div className="sensor-empty">
            <Search aria-hidden="true" />
            <p>No matches</p>
            <button type="button" className="sensor-link" onClick={useFilters.getState().clear}>
              Clear filters
            </button>
          </div>
        ) : null}
        {open.length ? (
          <section className="sensor-section">
            <h2 className="sensor-section-title">Open</h2>
            <div className="sensor-list" role="list">
              {open.map((finding) => (
                <IssueRow
                  key={finding.id}
                  finding={finding}
                  sent={handled.has(finding.id)}
                  onOpen={() => openIssue(finding.id)}
                />
              ))}
            </div>
          </section>
        ) : null}
        {settled.length ? (
          <section className="sensor-section">
            <h2 className="sensor-section-title">Fixed and ignored</h2>
            <div className="sensor-list" role="list">
              {settled.map((finding) => (
                <IssueRow
                  key={finding.id}
                  finding={finding}
                  sent={false}
                  onOpen={() => openIssue(finding.id)}
                />
              ))}
            </div>
          </section>
        ) : null}
      </div>
    </div>
  );
}
