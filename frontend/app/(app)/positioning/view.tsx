"use client";
import Link from "next/link";
import { useMemo, useState } from "react";
import { Check, Minus } from "lucide-react";
import { useApp } from "@/components/rw/app-context";
import { ChartFrame, DataTable, Legend, VIZ } from "@/components/rw/charts";
import { EvidenceClipping } from "@/components/rw/signals";
import { VerificationBadge } from "@/components/rw/sources";
import { Badge, Empty, Load, PageHeader, Panel } from "@/components/rw/ui";
import { api } from "@/lib/api";
import { host, money } from "@/lib/format";
import type { Positioning } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { cn } from "@/lib/utils";

/** "baseline" first: integer-like object keys otherwise sort before it. */
const columns = (p: Positioning) => ["baseline", ...Object.keys(p.companies).filter((k) => k !== "baseline")].filter((k) => k in p.companies);

/** One row per feature name (case/spacing-insensitive, cells merged); rows that are mostly non-Latin text are dropped. */
function cleanRows(rows: Positioning["feature_matrix"]) {
  const seen = new Map<string, Positioning["feature_matrix"][number]>();
  for (const r of rows) {
    const letters = r.feature.match(/\p{L}/gu) ?? [];
    if (letters.length && letters.filter((ch) => /\p{Script=Latin}/u.test(ch)).length / letters.length < 0.5) continue;
    const key = r.feature.toLowerCase().replace(/\s+/g, " ").trim();
    const prev = seen.get(key);
    if (!prev) { seen.set(key, r); continue; }
    for (const [c, cellv] of Object.entries(r.cells)) if (cellv?.has && !prev.cells[c]?.has) prev.cells[c] = cellv;
  }
  return [...seen.values()];
}

function Matrix({ p }: { p: Positioning }) {
  const cols = columns(p);
  const rows = useMemo(() => cleanRows(p.feature_matrix), [p.feature_matrix]);
  const [sel, setSel] = useState<{ f: string; c: string } | null>(null);
  const cell = sel ? rows.find((r) => r.feature === sel.f)?.cells[sel.c] : null;
  return (
    <div>
      <div className="max-h-[60vh] overflow-auto rounded-md border border-line">
        <table className="w-full min-w-[640px] text-sm">
          <caption className="sr-only">Feature matrix: rows are features, columns are companies, ✓ means stated on their site</caption>
          <thead className="sticky top-0 bg-surface">
            <tr className="border-b border-line">
              <th scope="col" className="px-3 py-2.5 text-left label-code font-normal">Feature</th>
              {cols.map((c) => <th key={c} scope="col" className={cn("px-2 py-2.5 text-center text-xs font-medium", c === "baseline" && "text-signal")}>{p.companies[c]}{c === "baseline" ? " (you)" : ""}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const onlyYou = r.cells.baseline?.has && cols.every((c) => c === "baseline" || !r.cells[c]?.has);
              const gap = !r.cells.baseline?.has;
              return (
                <tr key={r.feature} className="border-b border-line last:border-0 hover:bg-raised/40">
                  <th scope="row" className="px-3 py-2 text-left font-normal">
                    {r.feature}
                    {onlyYou ? <Badge tone="signal" className="ml-2">only you</Badge> : gap ? <Badge tone="evidence" className="ml-2">gap</Badge> : null}
                  </th>
                  {cols.map((c) => {
                    const has = r.cells[c]?.has;
                    const active = sel?.f === r.feature && sel.c === c;
                    return (
                      <td key={c} className="px-2 py-1.5 text-center">
                        <button type="button" disabled={!has} onClick={() => setSel(active ? null : { f: r.feature, c })}
                          aria-label={`${p.companies[c]}: ${has ? "has" : "does not state"} ${r.feature}${has ? ", show evidence" : ""}`} aria-pressed={active}
                          className={cn("inline-flex size-7 items-center justify-center rounded-sm transition-colors", has ? (active ? "bg-evidence/25 text-evidence" : "text-signal hover:bg-raised") : "text-ink-faint")}>
                          {has ? <Check className="size-4" /> : <Minus className="size-3" />}
                        </button>
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {sel && cell?.evidence ? (
        <div className="rw-arrive sticky bottom-3 z-20 mt-3 rounded-md bg-ground/95 shadow-[var(--rw-shadow)]">
          <EvidenceClipping excerpt={cell.evidence} url={host(cell.url)} fetchedAt={`${p.companies[sel.c]} · ${sel.f}`} />
          <p className="mt-1.5"><VerificationBadge status={cell.verification} /></p>
        </div>
      ) : <p className="mt-2 text-xs text-ink-muted">Click a ✓ to see the excerpt it rests on.</p>}
    </div>
  );
}

/** Pricing ladder: one row per company on a shared monthly-price axis; dots direct-labelled with tier names. */
function Ladder({ p }: { p: Positioning }) {
  const keyOf = (c: number | "baseline") => (c === "baseline" || String(c) === String(p.baseline_id) ? "baseline" : String(c));
  const cos = columns(p);
  const priced = p.pricing_ladder.filter((t) => t.monthly_price != null);
  const custom = p.pricing_ladder.filter((t) => t.monthly_price == null);
  const currencies = Array.from(new Set(priced.map((t) => t.currency ?? "USD")));
  const mixed = currencies.length > 1; // prices are shown as stated, never converted between currencies
  const max = Math.max(10, ...priced.map((t) => t.monthly_price!));
  const step = max > 200 ? 50 : max > 60 ? 20 : max > 25 ? 10 : 5;
  const ticks = Array.from({ length: Math.floor(max / step) + 1 }, (_, i) => i * step);
  const top = ticks[ticks.length - 1] < max ? ticks[ticks.length - 1] + step : ticks[ticks.length - 1];
  if (!ticks.includes(top)) ticks.push(top);
  const color = (k: string) => VIZ[cos.indexOf(k) % VIZ.length];
  return (
    <ChartFrame title={mixed ? "Monthly price per plan, square-root scale (each in its stated currency, not converted)" : `Monthly price per plan, square-root scale${currencies[0] && currencies[0] !== "USD" ? ` (${currencies[0]})` : ""}`}
      legend={<Legend items={cos.map((k) => ({ label: p.companies[k], color: color(k) }))} />}
      table={<DataTable head={["Company", "Plan", "Price", "Monthly", "Terms", "Evidence"]} rows={p.pricing_ladder.map((t) => [t.company_name, t.tier, t.custom ? "custom" : `${money(t.price, t.currency)}${t.period ? "/" + t.period : ""}`, t.monthly_price == null ? "—" : t.monthly_price, t.terms ?? "—", t.evidence])} />}>
      <div className="overflow-x-auto"><div className="min-w-[36rem] space-y-1 pl-1 pr-6 pt-2">{/* narrow screens scroll the ladder, not the page */}
        {cos.map((k) => {
          const tiers = priced.filter((t) => keyOf(t.company) === k).sort((a, b) => a.monthly_price! - b.monthly_price!);
          return (
            <div key={k} className="grid grid-cols-[7rem_1fr] items-center gap-3">
              <span className={cn("truncate text-xs", k === "baseline" ? "font-medium text-signal" : "text-ink-muted")}>{p.companies[k]}</span>
              <div className="relative h-10 border-b border-dashed border-line">
                {tiers.map((t, i) => {
                  const pct = Math.sqrt(t.monthly_price! / top) * 100; // square-root axis: an Enterprise tier no longer crushes the cheap plans together
                  const anchor = pct > 80 ? "right-0" : pct < 20 ? "left-0" : "left-1/2 -translate-x-1/2"; // edge labels stay inside the track
                  return (
                  <span key={t.tier} className="group absolute top-1/2 -translate-x-1/2 -translate-y-1/2" style={{ left: `${pct}%` }}>
                    <span className="block size-2.5 rounded-full ring-2 ring-surface" style={{ background: color(k) }} />
                    <span className={cn("absolute whitespace-nowrap font-mono text-2xs text-ink-muted", anchor, i % 2 ? "top-3" : "bottom-3", tiers.length > 4 && "hidden group-hover:block")}>{t.tier} {money(t.monthly_price, t.currency)}</span>
                    <span role="tooltip" className={cn("pointer-events-none absolute bottom-full z-10 mb-6 hidden w-56 rounded-md border border-line-strong bg-raised p-2 text-xs shadow-[var(--rw-shadow)] group-hover:block", anchor)}>
                      <span className="font-medium">{t.company_name} · {t.tier}</span><br />{money(t.price, t.currency)}{t.period ? ` / ${t.period}` : ""}<br /><span className="font-mono text-2xs text-ink-muted">“{t.evidence}”</span>
                    </span>
                  </span>
                  );
                })}
              </div>
            </div>
          );
        })}
        <div className="grid grid-cols-[7rem_1fr] gap-3">
          <span />
          <div className="relative h-5">{ticks.map((t) => <span key={t} className="absolute -translate-x-1/2 font-mono text-2xs text-ink-faint" style={{ left: `${Math.sqrt(t / top) * 100}%` }}>{mixed ? t : money(t, currencies[0])}</span>)}</div>
        </div>
        </div>
        {custom.length ? <p className="pt-2 text-xs text-ink-muted">Custom / unpriced: {custom.map((t) => `${t.company_name} ${t.tier}`).join(" · ")}</p> : null}
      </div>
    </ChartFrame>
  );
}

export default function PositioningView() {
  const { epoch } = useApp();
  const r = useResource(() => api.positioning(), [epoch]);
  return (
    <div>
      <PageHeader code="Understand · positioning" title="Positioning vs your company"
        lead="Where you stand. The feature matrix, the pricing ladder, what they have that you don’t, what only you have, and how much your target markets overlap. Every cell is backed by a site excerpt." />
      <Load r={r} rows={6} empty={(p) => p.available ? null : (
        <Empty title="Set your company as the baseline first" action={<Link href="/competitors" className="text-signal">Competitors →</Link>}>{p.hint ?? "Positioning compares each competitor with one baseline profile: yours."}</Empty>
      )}>
        {(p) => (
          <div className="space-y-6">
            <Panel code="01" title="Feature matrix"><Matrix p={p} /></Panel>
            <Panel code="02" title="Pricing ladder"><Ladder p={p} /></Panel>
            <div className="grid gap-6 lg:grid-cols-2">
              <Panel code="03" title="They have, you don’t">
                <div className="space-y-4">
                  {Object.entries(p.they_have_you_dont).map(([cid, items]) => items.length ? (
                    <div key={cid}>
                      <Link href={`/competitors/${cid}`} className="text-sm font-medium hover:text-signal">{p.companies[cid]}</Link>
                      <ul className="mt-1.5 space-y-1">{items.map((i) => <li key={i.feature} className="flex items-baseline gap-2 text-sm"><span aria-hidden className="text-evidence">+</span>{i.feature}<span className="ml-auto truncate font-mono text-2xs text-ink-faint">{host(i.url)}</span></li>)}</ul>
                    </div>
                  ) : null)}
                </div>
              </Panel>
              <Panel code="04" title="Only you">
                {p.only_you.length ? <ul className="space-y-1">{p.only_you.map((i) => <li key={i.feature} className="flex items-baseline gap-2 text-sm"><span aria-hidden className="text-signal">★</span>{i.feature}</li>)}</ul>
                  : <p className="text-sm text-ink-muted">No feature is unique to you on the tracked pages.</p>}
              </Panel>
            </div>
            <Panel code="05" title="Target-market overlap">
              <ul className="space-y-4">
                {Object.entries(p.target_market_overlap).map(([cid, o]) => (
                  <li key={cid} className="grid gap-3 md:grid-cols-[10rem_minmax(0,1fr)]">
                    <div>
                      <p className="text-sm font-medium">{p.companies[cid]}</p>
                      <div className="mt-1.5 h-2 rounded-r-[4px] bg-line/60"><div className="h-full rounded-r-[4px] bg-[var(--rw-viz-1)]" style={{ width: `${(o.score ?? 0) * 100}%` }} /></div>
                      <p className="mt-1 font-mono text-2xs text-ink-muted">{o.level} · {o.score == null ? "—" : o.score.toFixed(2)} {o.method ?? ""}</p>
                    </div>
                    <div className="grid gap-2 sm:grid-cols-2">
                      {o.yours ? <EvidenceClipping excerpt={o.yours.evidence} url={`you · ${host(o.yours.url)}`} fetchedAt="target market" /> : <p className="text-xs text-ink-faint">Your target market is not stated.</p>}
                      {o.theirs ? <EvidenceClipping excerpt={o.theirs.evidence} url={`${p.companies[cid]} · ${host(o.theirs.url)}`} fetchedAt="target market" /> : <p className="text-xs text-ink-faint">Their target market is not stated.</p>}
                    </div>
                  </li>
                ))}
              </ul>
            </Panel>
          </div>
        )}
      </Load>
    </div>
  );
}
