"use client";
// Command centre trends: five charts over stored data (GET /analytics). Every panel says which question it answers and how the
// number is computed. Nothing is estimated: an empty panel means there is no data yet.
import Link from "next/link";
import type { ReactNode } from "react";
import { api } from "@/lib/api";
import { fieldLabel, fmtShort, host } from "@/lib/format";
import type { AgeSummary, Analytics, PricePlan } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { cn } from "@/lib/utils";
import { useApp } from "./app-context";
import { ChartFrame, DataTable, MetricBars, TrendArea, VIZ } from "./charts";
import { Empty, Load, Panel, Stat } from "./ui";

const day = (d: string) => `${d}T00:00:00`; // format.ts reads naive timestamps as UTC
const count = (v: number) => String(v);

function Ask({ q, how }: { q: string; how: string }) {
  return <p className="mb-4 max-w-[70ch] text-xs text-ink-muted"><span className="text-ink">{q}</span> {how}</p>;
}

const noChanges: ReactNode = (
  <Empty title="No meaningful changes yet">A change is recorded when a page’s new snapshot differs from its previous one. Run a competitor again or take a Manual Snapshot.</Empty>
);

function Activity({ a }: { a: Analytics["changes_over_time"] }) {
  if (!a.weeks.length) return noChanges;
  if (a.weeks.length < 2) return <p className="text-sm">{a.weeks[0].total} meaningful change(s) in the week of {fmtShort(day(a.weeks[0].week))}. A trend needs at least two weeks of history.</p>;
  const table = (
    <DataTable head={["Week of", "All", ...a.companies.map((c) => c.name + (c.is_baseline ? " (you)" : ""))]}
      rows={a.weeks.map((w) => [fmtShort(day(w.week)), w.total, ...a.companies.map((c) => w.by_company[String(c.id)] ?? 0)])} />
  );
  return (
    <ChartFrame title="Meaningful changes per week" table={table}>
      <TrendArea data={a.weeks.map((w) => ({ week: fmtShort(day(w.week)), changes: w.total }))} x="week" y="changes" label="Changes" />
    </ChartFrame>
  );
}

function Mix({ m }: { m: Analytics["change_mix"] }) {
  if (!m.total) return noChanges;
  const max = Math.max(...m.by_field.map((x) => x.count));
  return (
    <>
      <ChartFrame title="Meaningful changes by field" table={<DataTable head={["Field", "Changes"]} rows={m.by_field.map((x) => [fieldLabel(x.field), x.count])} />}>
        <MetricBars max={max} format={count} items={m.by_field.map((x) => ({ label: fieldLabel(x.field), value: x.count }))} />
      </ChartFrame>
      <p className="mt-3 label-code">{m.total} total · {Object.entries(m.by_type).map(([t, n]) => `${t} ${n}`).join(" · ")}</p>
    </>
  );
}

const money = (v: number, cur: string | null) => {
  if (!cur) return String(v);
  try { return new Intl.NumberFormat("en-GB", { style: "currency", currency: cur }).format(v); } catch { return `${v} ${cur}`; } // unknown code: show the stored value
};
const signed = (n: number) => `${n > 0 ? "+" : ""}${n}`;

/** Price over time on a real time axis; flat when the price never moved. */
function Spark({ points, label }: { points: PricePlan["points"]; label: string }) {
  const t = points.map((p) => Date.parse(day(p.date)));
  const v = points.map((p) => p.price);
  const [t0, t1, lo, hi] = [Math.min(...t), Math.max(...t), Math.min(...v), Math.max(...v)];
  const x = (d: number) => (t1 === t0 ? 48 : 3 + ((d - t0) / (t1 - t0)) * 90);
  const y = (p: number) => (hi === lo ? 12 : 21 - ((p - lo) / (hi - lo)) * 18);
  const last = points[points.length - 1];
  return (
    <svg viewBox="0 0 96 24" className="h-6 w-24 shrink-0" role="img" aria-label={label}>
      <polyline fill="none" stroke={VIZ[0]} strokeWidth="1.5" strokeLinejoin="round" points={points.map((p, i) => `${x(t[i])},${y(p.price)}`).join(" ")} />
      <circle cx={x(Date.parse(day(last.date)))} cy={y(last.price)} r="2.5" fill={VIZ[0]} />
    </svg>
  );
}

function Pricing({ plans }: { plans: PricePlan[] }) {
  const { companyName } = useApp();
  if (!plans.length) return <Empty title="No prices extracted yet">Prices appear when a tracked page states a plan price. “Contact sales” plans have no price, so they are left out.</Empty>;
  const shown = plans.slice(0, 8);
  const unit = (p: PricePlan) => [p.currency, p.period].filter(Boolean).join(" / ");
  const change = (p: PricePlan) => (!p.moved ? "no change" : p.pct != null ? `${signed(p.pct)}%` : signed(p.delta));
  const table = (
    <DataTable head={["Company", "Plan", "Currency / period", "First", "Latest", "Change", "Observations"]}
      rows={plans.map((p) => [companyName(p.company_id), p.plan || "Unnamed plan", unit(p) || "—", money(p.first, p.currency), money(p.latest, p.currency), change(p), p.points.length])} />
  );
  return (
    <ChartFrame title="Plan prices over time" table={table}>
      <ul className="divide-y divide-line">
        {shown.map((p) => (
          <li key={`${p.page_id}|${p.plan}|${p.currency}|${p.period}`} className="flex items-center gap-3 py-2">
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm">{companyName(p.company_id)} · {p.plan || "Unnamed plan"}</p>
              <p className="label-code truncate normal-case tracking-normal">
                <a href={p.url} target="_blank" rel="noreferrer" className="hover:text-ink hover:underline">{host(p.url)}</a>{unit(p) ? ` · ${unit(p)}` : ""}
              </p>
            </div>
            <Spark points={p.points} label={`${p.plan} price, ${p.points.length} observation(s): ${money(p.first, p.currency)} to ${money(p.latest, p.currency)}`} />
            <div className="w-24 shrink-0 text-right">
              <p className="font-mono text-sm tnum">{money(p.latest, p.currency)}</p>
              <p className={cn("font-mono text-2xs", p.moved ? "text-evidence" : "text-ink-faint")}>{change(p)}</p>
            </div>
          </li>
        ))}
      </ul>
      {plans.length > shown.length ? <p className="mt-2 text-xs text-ink-muted">+ {plans.length - shown.length} more plans in the table view.</p> : null}
    </ChartFrame>
  );
}

function Reliability({ r }: { r: Analytics["run_reliability"] }) {
  if (!r.runs.total) return <Empty title="No runs yet">Start one from Competitors with “Run now”.</Empty>;
  const p = r.pages;
  if (!p.attempted) return <p className="text-sm text-ink-muted">{r.runs.total} run(s) recorded, but none has finished collecting pages yet.</p>;
  const rows: [string, number, string][] = [
    ["Collected, new content", p.ok, VIZ[0]], ["Unchanged, skipped", p.unchanged, VIZ[0]],
    ["Collection failed", p.collection_failure, VIZ[3]], ["Blocked by robots.txt", p.robots_blocked, VIZ[1]], ["Blocked by the site", p.blocked_by_site ?? 0, VIZ[1]], ["Extraction failed", p.extraction_failure, VIZ[3]],
  ];
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-4">
        <Stat label="Pages collected OK" value={r.page_success_rate != null ? `${(r.page_success_rate * 100).toFixed(1)}%` : "—"} tone="signal" note={`${p.ok + p.unchanged} of ${p.attempted} page attempts`} />
        <Stat label="Runs finished" value={r.runs.done} note={`${r.runs.failed} failed${r.runs.running ? ` · ${r.runs.running} running` : ""} · ${r.runs.total} recorded`} />
      </div>
      <ChartFrame title="Page outcomes" table={<DataTable head={["Outcome", "Pages"]} rows={rows.map(([l, n]) => [l, n])} />}>
        <MetricBars max={p.attempted} format={count} items={rows.map(([label, value, color]) => ({ label, value, color }))} />
      </ChartFrame>
      <Link href="/runs" className="inline-block text-sm text-signal hover:underline">Open Runs →</Link>
    </div>
  );
}

function Queue({ title, s, href }: { title: string; s: AgeSummary; href: string }) {
  return (
    <div>
      <p className="mb-2 flex items-baseline justify-between gap-3 text-sm">
        <Link href={href} className="font-medium hover:text-signal">{title} · {s.total} pending</Link>
        <span className="label-code">{s.oldest_days != null ? `oldest ${s.oldest_days} days` : "none waiting"}</span>
      </p>
      <MetricBars max={Math.max(1, ...s.buckets.map((b) => b.count))} format={count} items={s.buckets.map((b) => ({ label: b.label, value: b.count }))} />
    </div>
  );
}

function Pending({ p }: { p: Analytics["pending_reviews"] }) {
  if (!p.moves.total && !p.changes.total) return <p className="text-sm text-ink-muted">Nothing is waiting for review.</p>;
  const table = <DataTable head={["Queue", "Waiting", "Items"]} rows={[["Moves", p.moves], ["Changes", p.changes]].flatMap(([q, s]) => (s as AgeSummary).buckets.map((b) => [q as string, b.label, b.count]))} />;
  return (
    <ChartFrame title="How long items have been waiting" table={table}>
      <div className="space-y-5"><Queue title="Moves" s={p.moves} href="/moves" /><Queue title="Changes" s={p.changes} href="/moves?tab=changes" /></div>
    </ChartFrame>
  );
}

export function AnalyticsSection() {
  const { epoch } = useApp();
  const r = useResource(() => api.analytics(), [epoch]);
  return (
    <section aria-labelledby="trends-h" className="mt-6">
      <h2 id="trends-h" className="text-lg">Trends</h2>
      <p className="mb-4 mt-1 text-sm text-ink-muted">Counted from the records stored in this workspace. Nothing is estimated; an empty chart means there is no data yet.</p>
      <Load r={r} rows={4}>
        {(a) => (
          <div className="grid gap-6 xl:grid-cols-2 [&>*]:min-w-0">
            <Panel code="A1" title="Activity over time" className="xl:col-span-2">
              <Ask q="Is competitor activity rising?" how="Meaningful changes (added, removed, modified) per week, by the date they were detected. Rewording is not counted." />
              <Activity a={a.changes_over_time} />
            </Panel>
            <Panel code="A2" title="What is changing">
              <Ask q="Which parts of the profile change most?" how="The same meaningful changes, grouped by profile field." />
              <Mix m={a.change_mix} />
            </Panel>
            <Panel code="A3" title="Pricing history">
              <Ask q="Did prices move?" how="Each plan’s stated price per snapshot day, copied from the stored profile. Currencies are never mixed." />
              <Pricing plans={a.pricing_history.plans} />
            </Panel>
            <Panel code="A4" title="Monitoring reliability">
              <Ask q="Is monitoring reliable?" how="Page outcomes summed over every stored run. Each page attempt ends in exactly one outcome." />
              <Reliability r={a.run_reliability} />
            </Panel>
            <Panel code="A5" title="Waiting for review">
              <Ask q="What needs my attention?" how="Moves and changes awaiting confirm or reject, grouped by time since they were created." />
              <Pending p={a.pending_reviews} />
            </Panel>
          </div>
        )}
      </Load>
    </section>
  );
}
