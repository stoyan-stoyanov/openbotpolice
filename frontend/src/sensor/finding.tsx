import { Check, CircleAlert, ClipboardCopy, Ellipsis, Info, Send, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { Finding } from "@/lib/types";
import { CATEGORIES, CATEGORY_ICONS } from "./categories";
import { DiffView } from "./diff";
import { findingWhere } from "./prompts";

const SEVERITY_ICONS = { high: TriangleAlert, medium: CircleAlert, low: Info } as const;

/** The severity's symbol in its colour; a green check when nothing's open. */
export function SeverityIcon({ severity }: { severity: Finding["severity"] | null }) {
  const Icon = severity ? SEVERITY_ICONS[severity] : Check;
  return (
    <span
      className={`sensor-severity ${severity ?? "clear"}`}
      title={severity ? `${severity} severity` : "No open issues"}
    >
      <Icon aria-hidden="true" />
    </span>
  );
}

/** An issue's kind as a symbol, in its severity's colour while open; grey once ignored, a green
 * check once fixed. */
export function IssueIcon({ finding }: { finding: Finding }) {
  const Icon = finding.status === "resolved" ? Check : CATEGORY_ICONS[finding.category];
  const tone =
    finding.status === "open" ? finding.severity : finding.status === "resolved" ? "clear" : "ignored";
  return (
    <span
      className={`sensor-severity ${tone}`}
      title={`${CATEGORIES[finding.category].label}, ${finding.severity}`}
    >
      <Icon aria-hidden="true" />
    </span>
  );
}

/** Copy as Markdown and the fix prompt, out of the way of the one thing to do. */
export function More({ onPrompt, onMarkdown }: { onPrompt: () => void; onMarkdown: () => void }) {
  const [open, setOpen] = useState(false);
  const item = (label: string, run: () => void) => (
    <button
      type="button"
      className="sensor-menu-item"
      onClick={() => {
        run();
        setOpen(false);
      }}
    >
      {label}
    </button>
  );
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button size="icon" variant="ghost" aria-label="More" className="sensor-fill-button">
          <Ellipsis />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" side="top" className="w-52 p-1">
        {item("Copy fix prompt", onPrompt)}
        {item("Copy as Markdown", onMarkdown)}
      </PopoverContent>
    </Popover>
  );
}

/** What went wrong and the evidence. */
export function Details({ finding }: { finding: Finding }) {
  const { evidence } = finding;
  return (
    <article className="sensor-finding-details" aria-label={finding.title}>
      <p className="sensor-finding-summary">{finding.summary}</p>
      {finding.request ? (
        <p className="sensor-request" title={finding.request}>
          <span>Asked</span> {finding.request}
        </p>
      ) : null}
      <div className="sensor-evidence">
        <p className="sensor-evidence-where">{findingWhere(finding)}</p>
        {evidence.source === "diff" && evidence.diff ? (
          <DiffView
            // The file is named above the diff: its --- and +++ lines would only repeat it.
            diff={evidence.diff
              .split("\n")
              .filter((line) => !line.startsWith("--- ") && !line.startsWith("+++ "))
              .join("\n")}
          />
        ) : (
          <pre>{evidence.excerpt ?? evidence.quote.join("\n")}</pre>
        )}
      </div>
    </article>
  );
}

/** A prompt as it will be sent, before it is. */
export function SendPreview({ title, prompt }: { title: string; prompt: string }) {
  return (
    <section className="sensor-send" aria-label={title}>
      <h3>{title}</h3>
      <p>This goes to the session it came from, as a new message, with that session's own permissions.</p>
      <pre className="sensor-prompt">{prompt}</pre>
    </section>
  );
}

/** The buttons under a prompt shown before it goes: back out, copy it instead, or send it. */
export function SendButtons({
  busy,
  onCancel,
  onCopy,
  onSend,
}: {
  busy: boolean;
  onCancel: () => void;
  onCopy: () => void;
  onSend: () => void;
}) {
  return (
    <>
      <Button variant="ghost" className="sensor-fill-button px-4" onClick={onCancel}>
        Cancel
      </Button>
      <Button variant="ghost" className="sensor-fill-button px-4" onClick={onCopy}>
        <ClipboardCopy /> Copy instead
      </Button>
      <Button className="sensor-primary px-5" disabled={busy} onClick={onSend} autoFocus>
        <Send /> Send
      </Button>
    </>
  );
}
