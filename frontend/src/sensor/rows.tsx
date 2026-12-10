import { ChevronRight, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import type { Finding } from "@/lib/types";
import { CATEGORIES } from "./categories";
import { IssueIcon, SeverityIcon } from "./finding";
import { issueState, placeInRepository, sessionLabel, timeAgo } from "./format";
import type { Row } from "./grouping";
import { useNav } from "./nav";
import { Count } from "./parts";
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

/** A session's line: its worst issue, its name, where it worked, and its open count. It opens the
 * session's issues. */
export function SessionRow({ row }: { row: Row }) {
  const openSession = useNav((state) => state.openSession);
  const now = useNow();
  const { session, open, worst } = row;
  const busy = session.reviewing ? "Reviewing" : session.working ? "Working" : "";
  const detail = [
    placeInRepository(session),
    session.title ? session.branch : "",
    worst ? CATEGORIES[worst.category].label : "",
    busy || `active ${timeAgo(session.last_activity, now)}`,
  ];
  return (
    <ListRow
      icon={<SeverityIcon severity={worst?.severity ?? null} />}
      title={sessionLabel(session.title, session.project, session.branch).name}
      detail={detail.filter(Boolean).join(" · ")}
      end={
        <>
          {session.error ? <TriangleAlert className="sensor-row-alert" aria-label={session.error} /> : null}
          <Count value={open.length} />
        </>
      }
      onOpen={() => openSession(session.id)}
    />
  );
}

/** An issue's line: its kind, its title, and where it stands; it opens the issue. */
export function IssueRow({ finding, sent, onOpen }: { finding: Finding; sent: boolean; onOpen: () => void }) {
  const now = useNow();
  return (
    <ListRow
      icon={<IssueIcon finding={finding} />}
      title={finding.title}
      detail={`${CATEGORIES[finding.category].label} · ${issueState(finding, now, sent)}`}
      settled={finding.status !== "open"}
      onOpen={onOpen}
    />
  );
}
