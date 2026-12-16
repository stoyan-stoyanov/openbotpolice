import { ChevronRight, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import type { Finding, Session } from "@/lib/types";
import { sentState, useSession } from "./board";
import { CATEGORIES } from "./categories";
import { IssueIcon } from "./finding";
import { issueState, placeInRepository, sessionLabel, timeAgo } from "./format";
import { useNav } from "./nav";
import { useNow } from "./store";

/** A line of a rounded list: a symbol, a title over a detail, anything else it shows, and a
 * chevron; it opens what it's for. A `nested` line sits under the one above, as in a tree. */
export function ListRow({
  icon,
  title,
  detail,
  end,
  settled = false,
  nested = false,
  onOpen,
}: {
  icon: ReactNode;
  title: ReactNode;
  detail: ReactNode;
  end?: ReactNode;
  settled?: boolean;
  nested?: boolean;
  onOpen: () => void;
}) {
  return (
    <div role="listitem" className={nested ? "sensor-tree-child" : undefined}>
      <button type="button" className={`sensor-row${settled ? " settled" : ""}`} onClick={onOpen}>
        {icon}
        <span className="min-w-0 flex-1">
          <span className="sensor-row-title">{title}</span>
          <span className="sensor-row-detail">{detail}</span>
        </span>
        {end}
        <ChevronRight className="sensor-chevron" aria-hidden="true" />
      </button>
    </div>
  );
}

/** An issue's line: its kind, its title, and where it stands; it opens the issue. */
export function IssueRow({
  finding,
  nested = false,
  onOpen,
}: {
  finding: Finding;
  nested?: boolean;
  onOpen: () => void;
}) {
  const now = useNow();
  const session = useSession(finding.session);
  return (
    <ListRow
      icon={<IssueIcon finding={finding} />}
      title={finding.title}
      detail={`${CATEGORIES[finding.category].label} · ${issueState(finding, now, sentState(finding, session))}`}
      settled={finding.status !== "open"}
      nested={nested}
      onOpen={onOpen}
    />
  );
}

/** A session as a card: its name and where it worked at the head, then its issues, each a line
 * that opens the issue. The head opens nothing, and has no symbol: its issues' say how bad. `end`
 * goes at the head's right, and `empty` says what a session with none of `issues` has instead. */
export function SessionIssues({
  session,
  issues,
  end,
  empty,
}: {
  session: Session;
  issues: Finding[];
  end?: ReactNode;
  empty?: string;
}) {
  const openIssue = useNav((state) => state.openIssue);
  const now = useNow();
  const busy = session.reviewing ? "Reviewing" : session.working ? "Working" : "";
  const detail = [
    placeInRepository(session),
    session.title ? session.branch : "",
    busy || `active ${timeAgo(session.last_activity, now)}`,
  ];
  const { name } = sessionLabel(session.title, session.project, session.branch);
  return (
    <div className="sensor-list sensor-session" role="list" aria-label={name}>
      <div role="listitem" className="sensor-row head">
        <span className="min-w-0 flex-1">
          <span className="sensor-row-title">{name}</span>
          <span className="sensor-row-detail">{detail.filter(Boolean).join(" · ")}</span>
        </span>
        {session.error ? <TriangleAlert className="sensor-row-alert" aria-label={session.error} /> : null}
        {end}
      </div>
      {issues.map((finding) => (
        <IssueRow
          key={finding.id}
          finding={finding}
          nested
          onOpen={() => openIssue(finding.id, finding.session)}
        />
      ))}
      {!issues.length && empty ? (
        <div role="listitem" className="sensor-tree-child">
          <p className="sensor-row-note">{empty}</p>
        </div>
      ) : null}
    </div>
  );
}
