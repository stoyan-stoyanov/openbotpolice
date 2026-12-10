import { ChevronLeft } from "lucide-react";
import type { ReactNode } from "react";
import { shortcut } from "@/lib/platform";
import type { Source } from "@/lib/types";
import { agentTag } from "./agents";
import { useNav } from "./nav";

/** Back's tooltip, with its shortcut. */
export const BACK_TITLE = `Back (${shortcut("⌘[", "Ctrl+[")})`;

/** Back, as macOS draws it: the chevron in a round button, and where it goes. */
export function BackBar({ to }: { to: string }) {
  const back = useNav((state) => state.back);
  return (
    <button type="button" className="sensor-back-bar" title={BACK_TITLE} onClick={back}>
      <span className="sensor-back" aria-hidden="true">
        <ChevronLeft />
      </span>
      <span className="truncate">{to}</span>
    </button>
  );
}

/** A pop-up button, as macOS draws one. */
export function PopUp<T extends string | number>({
  label,
  value,
  options,
  onChange,
  tinted = true,
}: {
  label: string;
  value: T;
  options: [T, string][];
  onChange: (value: T) => void;
  tinted?: boolean;
}) {
  return (
    <select
      aria-label={label}
      className={`sensor-popup${tinted && value !== options[0][0] ? " set" : ""}`}
      value={String(value)}
      onChange={(event) => {
        const chosen = options.find(([key]) => String(key) === event.target.value);
        if (chosen) onChange(chosen[0]);
      }}
    >
      {options.map(([key, text]) => (
        <option key={String(key)} value={String(key)}>
          {text}
        </option>
      ))}
    </select>
  );
}

/** One of the figures, as the Health app shows one: what, in its colour, and the number. */
export function Tile({
  icon,
  label,
  value,
  tone,
}: {
  icon: ReactNode;
  label: string;
  value: string;
  tone: "red" | "green" | "blue" | "purple" | "gray";
}) {
  return (
    <div className={`sensor-tile ${tone}`}>
      <p className="sensor-tile-label">
        {icon}
        {label}
      </p>
      <p className="sensor-tile-value">{value}</p>
    </div>
  );
}

/** Which coding agent: a small tag. */
export function AgentTag({ source }: { source: Source }) {
  return <span className={`sensor-tag ${source}`}>{agentTag(source)}</span>;
}

/** A count of open issues, as Mail counts unread mail. */
export function Count({ value }: { value: number }) {
  return value ? (
    <span className="sensor-count-badge" aria-label={`${value} open`}>
      {value}
    </span>
  ) : null;
}
