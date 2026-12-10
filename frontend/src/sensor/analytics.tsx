import { BarChart3, LoaderCircle } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { SettingsSection, SettingsView, SettingsHeading } from "@/components/settings-layout";
import { api } from "@/lib/api";
import { modelLabel } from "@/lib/models";
import type { Schemas } from "@/lib/types";
import { errorMessage } from "@/lib/utils";
import { agentName } from "./agents";
import { CATEGORIES } from "./categories";
import { cost } from "./format";
import "./analytics.css";

type Data = Schemas["Analytics"];
type Totals = Schemas["Totals"];
type Metric = Schemas["Metric"];

const PERIODS = [7, 30, 90] as const;
const count = (value: number) => value.toLocaleString();
const compactCount = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
const dayFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });
const fullDayFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });
const localDay = (date: string) => new Date(`${date}T00:00:00`);

function tokens(metric: Metric, reviews: number): ReactNode {
  if (metric.value === null) return <span title="Not reported by the provider">–</span>;
  return (
    <>
      {count(metric.value)}
      {metric.known < reviews ? <small>{`${count(metric.known)} of ${count(reviews)} reviews`}</small> : null}
    </>
  );
}

export function Figure({ title, value, detail }: { title: string; value: ReactNode; detail?: ReactNode }) {
  return (
    <div className="sensor-figure">
      <dt>{title}</dt>
      <dd>
        {value}
        {detail ? <p>{detail}</p> : null}
      </dd>
    </div>
  );
}

function Summary({ totals }: { totals: Totals }) {
  const price = cost(totals.cost, totals.reviews);
  const tokenDetail = (metric: Metric, label: string) =>
    metric.value === null ? `${label}: not reported` : `${compactCount.format(metric.value)} ${label}`;
  return (
    <dl className="sensor-figures mb-8" aria-label="Usage summary">
      <Figure
        title="Reviews"
        value={count(totals.reviews)}
        detail={`${count(totals.failed)} failed · ${count(totals.sessions)} sessions`}
      />
      <Figure
        title="Input tokens"
        value={totals.input_tokens.value === null ? "–" : compactCount.format(totals.input_tokens.value)}
        detail={tokenDetail(totals.cached_tokens, "cached")}
      />
      <Figure
        title="Output tokens"
        value={totals.output_tokens.value === null ? "–" : compactCount.format(totals.output_tokens.value)}
        detail={tokenDetail(totals.reasoning_tokens, "reasoning")}
      />
      <Figure title="Cost" value={price.value} detail={price.detail} />
    </dl>
  );
}

function Daily({ daily }: { daily: Data["daily"] }) {
  const peak = Math.max(1, ...daily.map((day) => day.reviews));
  // Dates under every bar for a week; fewer as the period grows.
  const every = daily.length <= 14 ? 1 : daily.length <= 31 ? 5 : 15;
  return (
    <SettingsSection title="Reviews by day" description="Hover a day for its failed reviews and cost.">
      <div className="sensor-chart-card">
        <ol className="sensor-chart" aria-label="Reviews per day">
          {daily.map((day, index) => {
            const price = cost(day.cost, day.reviews);
            const label = `${fullDayFormat.format(localDay(day.date))}: ${count(day.reviews)} reviews, ${count(day.failed)} failed, ${price.value}${price.detail ? ` (${price.detail})` : ""}`;
            return (
              <li key={day.date}>
                <span className="sensor-chart-bar" role="img" aria-label={label} title={label}>
                  <span className="sensor-chart-count" aria-hidden="true">
                    {daily.length <= 31 && day.reviews ? compactCount.format(day.reviews) : ""}
                  </span>
                  <span className="sensor-chart-track" aria-hidden="true">
                    <span style={{ height: `${(day.reviews / peak) * 100}%` }} />
                  </span>
                  <span className="sensor-chart-date" aria-hidden="true">
                    {index % every === 0 || index === daily.length - 1
                      ? dayFormat.format(localDay(day.date))
                      : ""}
                  </span>
                </span>
              </li>
            );
          })}
        </ol>
        <details className="sensor-chart-details">
          <summary>By day</summary>
          <UsageTable rows={[...daily].reverse()} name={(day) => fullDayFormat.format(localDay(day.date))} />
        </details>
      </div>
    </SettingsSection>
  );
}

function UsageTable<Row extends Totals>({ rows, name }: { rows: Row[]; name: (row: Row) => string }) {
  return (
    <div className="sensor-table" tabIndex={0} role="region" aria-label="Usage">
      <table>
        <thead>
          <tr>
            <th scope="col" />
            <th scope="col">Reviews</th>
            <th scope="col">Failed</th>
            <th scope="col">Input</th>
            <th scope="col">Cached</th>
            <th scope="col">Output</th>
            <th scope="col">Reasoning</th>
            <th scope="col">Cost (USD)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const price = cost(row.cost, row.reviews);
            return (
              <tr key={name(row)}>
                <th scope="row">{name(row)}</th>
                <td>{count(row.reviews)}</td>
                <td>{count(row.failed)}</td>
                <td>{tokens(row.input_tokens, row.reviews)}</td>
                <td>{tokens(row.cached_tokens, row.reviews)}</td>
                <td>{tokens(row.output_tokens, row.reviews)}</td>
                <td>{tokens(row.reasoning_tokens, row.reviews)}</td>
                <td>
                  {price.value}
                  {price.detail && row.cost.value !== null ? <small>{price.detail}</small> : null}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Findings({ findings }: { findings: Data["findings"] }) {
  if (!findings.length) return null;
  return (
    <SettingsSection title="Issues found">
      <div className="sensor-table sensor-table-card" tabIndex={0} role="region" aria-label="Issues found">
        <table>
          <thead>
            <tr>
              <th scope="col">Category</th>
              <th scope="col">Open</th>
              <th scope="col">Fixed</th>
              <th scope="col">Ignored</th>
            </tr>
          </thead>
          <tbody>
            {findings.map((row) => (
              <tr key={row.category}>
                <th scope="row">{CATEGORIES[row.category].label}</th>
                <td>{count(row.open)}</td>
                <td>{count(row.resolved)}</td>
                <td>{count(row.ignored)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </SettingsSection>
  );
}

/** Settings › Analytics: what Sensor's reviews cost, by day, model and tool, and what they found. */
export function Analytics() {
  const [days, setDays] = useState<number>(7);
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let cancelled = false;
    void api
      .analytics(days)
      .then((result) => {
        if (cancelled) return;
        setData(result);
        setError("");
      })
      .catch((failure: unknown) => !cancelled && setError(errorMessage(failure)));
    return () => {
      cancelled = true;
    };
  }, [days]);
  return (
    <SettingsView>
      <SettingsHeading
        title="Analytics"
        actions={
          <div className="sensor-segments" role="tablist" aria-label="Period">
            {PERIODS.map((period) => (
              <button
                key={period}
                type="button"
                role="tab"
                aria-selected={days === period}
                onClick={() => setDays(period)}
              >
                {period} days
              </button>
            ))}
          </div>
        }
      />
      {error ? (
        <p role="alert" className="mb-4 text-sm text-destructive">
          {error}
        </p>
      ) : null}
      {!data ? (
        <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
          <LoaderCircle className="size-4 animate-spin" /> Loading…
        </p>
      ) : !data.totals.reviews ? (
        <div className="sensor-group px-6 py-12 text-center">
          <BarChart3 className="mx-auto mb-3 size-6 text-muted-foreground" aria-hidden="true" />
          <p className="text-sm font-medium">No reviews in the last {data.days} days</p>
          <p className="mt-1 text-xs text-muted-foreground">
            What each review costs shows here once Sensor reviews a session.
          </p>
        </div>
      ) : (
        <>
          <Summary totals={data.totals} />
          <Daily daily={data.daily} />
          <SettingsSection title="By model">
            <div className="sensor-table-card">
              <UsageTable rows={data.models} name={(row) => modelLabel(row.name) || "Unknown"} />
            </div>
          </SettingsSection>
          <SettingsSection title="By tool">
            <div className="sensor-table-card">
              <UsageTable rows={data.sources} name={(row) => agentName(row.name)} />
            </div>
          </SettingsSection>
          <Findings findings={data.findings} />
        </>
      )}
    </SettingsView>
  );
}
