import { parseDiff } from "./diff-parser";

/** A unified diff, one column, with line numbers where the hunk headers give them. */
export function DiffView({ diff }: { diff: string }) {
  const number = (line: number | null) => <span className="sensor-diff-number">{line ?? ""}</span>;
  return (
    <div className="sensor-diff" aria-label="Diff">
      {parseDiff(diff).map((line, i) => (
        <div key={i} className={`sensor-diff-row ${line.kind}`}>
          {number(line.before)}
          {number(line.after)}
          <span className="sensor-diff-sign">
            {line.kind === "add" ? "+" : line.kind === "delete" ? "−" : ""}
          </span>
          <code>{line.text || " "}</code>
        </div>
      ))}
    </div>
  );
}
