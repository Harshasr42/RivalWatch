"use client";
import Link from "next/link";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { Camera, Check, Crosshair, ExternalLink, MessageSquareText, Play, RefreshCw, ScanSearch, ShieldAlert, Swords, X } from "lucide-react";
import { useApp } from "@/components/rw/app-context";
import { ChartFrame, DataTable, TrendArea } from "@/components/rw/charts";
import { useEvidence } from "@/components/rw/evidence";
import { MoveCard } from "@/components/rw/items";
import { Confidence, Coverage, EvidenceClipping, SignalStrength } from "@/components/rw/signals";
import { CompanySourceBadges, LaneBadge, ManualSnapshotDialog, needsSnapshot } from "@/components/rw/sources";
import { Badge, Button, Empty, ErrorState, Load, LoadingBlock, PageHeader, Panel, Stat, Tabs } from "@/components/rw/ui";
import { api, urls } from "@/lib/api";
import { fmtDate, fmtShort, host, money } from "@/lib/format";
import type { CompanyDetail, ExternalItem, FieldConfidence, Page, Snapshot } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { cn } from "@/lib/utils";
import { PagePicker, useRunNow } from "../view";

type TabKey = "profile" | "pages" | "moves" | "hiring" | "screens" | "c360";

/* ------------------------------------------------------------ profile */
type ProfileRow = { field: string; key: string; value: string; evidence: string; snap: Snapshot; conf: FieldConfidence | undefined; extra?: string };

function collect(snaps: Snapshot[]): ProfileRow[] {
  const rows: ProfileRow[] = [];
  const seen = new Set<string>();
  const conf = (s: Snapshot, field: string, key: string) => s.confidence?.find((c) => c.field === field && c.key === key);
  const push = (r: ProfileRow) => { const k = `${r.field}|${r.key.toLowerCase()}`; if (!seen.has(k)) { seen.add(k); rows.push(r); } };
  for (const s of snaps) {
    const p = s.profile!;
    if (p.value_proposition) push({ field: "value_proposition", key: "value_proposition", value: p.value_proposition.value, evidence: p.value_proposition.evidence, snap: s, conf: conf(s, "value_proposition", "value_proposition") });
    if (p.target_market) push({ field: "target_market", key: "target_market", value: p.target_market.value, evidence: p.target_market.evidence, snap: s, conf: conf(s, "target_market", "target_market") });
    p.pricing_tiers.forEach((t) => push({ field: "pricing_tiers", key: t.name, value: t.name, evidence: t.evidence, snap: s, conf: conf(s, "pricing_tiers", t.name),
      extra: `${money(t.price, t.currency)}${t.period ? ` / ${t.period}` : ""}${t.included.length ? ` · ${t.included.join(", ")}` : ""}` }));
    p.features.forEach((f) => push({ field: "features", key: f.value, value: f.value, evidence: f.evidence, snap: s, conf: conf(s, "features", f.value) }));
    p.open_roles.forEach((r) => push({ field: "open_roles", key: r.title, value: r.title, evidence: r.evidence, snap: s, conf: conf(s, "open_roles", r.title), extra: [r.department, r.location].filter(Boolean).join(" · ") }));
    if (p.trial) push({ field: "trial", key: "trial", value: p.trial.value, evidence: p.trial.evidence, snap: s, conf: conf(s, "trial", "trial") });
    for (const f of ["integrations", "customers", "compliance"] as const) (p[f] ?? []).forEach((x) => push({ field: f, key: x.value, value: x.value, evidence: x.evidence, snap: s, conf: conf(s, f, x.value) }));
    (p.watches ?? []).forEach((w) => push({ field: "watches", key: w.question, value: w.value, evidence: w.evidence, snap: s, conf: conf(s, "watches", w.question), extra: w.question }));
  }
  return rows;
}

function ProfileTab({ company }: { company: CompanyDetail }) {
  const show = useEvidence();
  const { epoch } = useApp();
  const latest = useResource(async () => {
    const res = await Promise.all(company.pages.filter((p) => p.tracked).map((p) => api.snapshots(p.id)));
    const bad = res.find((r) => !r.ok);
    if (bad && !bad.ok) return bad;
    const snaps = res.map((r) => (r.ok ? r.data.find((s) => s.profile) : undefined)).filter(Boolean) as Snapshot[];
    return { ok: true as const, data: snaps };
  }, [company.id, epoch]);

  const SECTIONS: [string, string][] = [["watches", "Custom watches"], ["value_proposition", "Value proposition"], ["target_market", "Target market"], ["pricing_tiers", "Pricing tiers"], ["trial", "Free trial"], ["features", "Product features"], ["integrations", "Integrations"], ["customers", "Customers"], ["compliance", "Compliance"], ["open_roles", "Open roles"]];
  return (
    <div className="space-y-6">
    <WatchEditor company={company} />
    <Load r={latest} rows={5} empty={(s) => s.length ? null : (
      <Empty title="No extracted profile yet">Run the pipeline on this company’s tracked pages. Absent fields stay empty and are never inferred.</Empty>
    )}>
      {(snaps) => {
        const rows = collect(snaps);
        const low = rows.filter((r) => r.conf?.low).length;
        return (
          <div className="space-y-6">
            <p className="text-sm text-ink-muted">
              Built from the latest extraction of {snaps.length} page(s). Every item shows its verbatim evidence and a 0–1 confidence
              (evidence present, exact excerpt match, validator retries, model self-rating).{low ? <span className="text-removed"> {low} item(s) are flagged low-confidence.</span> : null}
            </p>
            {SECTIONS.map(([field, label]) => {
              const items = rows.filter((r) => r.field === field);
              return (
                <section key={field}>
                  <h3 className="mb-2 flex items-baseline gap-2 text-lg">{label}<span className="font-mono text-xs text-ink-faint tnum">{items.length}</span></h3>
                  {items.length ? (
                    <ul className="grid gap-3 lg:grid-cols-2">
                      {items.map((r) => (
                        <li key={r.key} className={cn("rounded-lg border bg-surface p-3", r.conf?.low ? "border-removed/50" : "border-line")}>
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <p className="min-w-0 font-medium">{r.value}</p>
                            {r.conf ? <Confidence value={r.conf.score} /> : null}
                          </div>
                          {r.extra ? <p className="mt-0.5 font-mono text-xs text-ink-muted">{r.extra}</p> : null}
                          <EvidenceClipping className="mt-2.5" excerpt={r.evidence} url={host(r.snap.url)} fetchedAt={fmtDate(r.snap.fetched_at, true)} />
                          <button type="button" onClick={() => show({ snapshotId: r.snap.id, excerpt: r.evidence, title: `${label}: ${r.value}` })} className="mt-1.5 inline-flex items-center gap-1 text-xs text-signal hover:underline"><ScanSearch className="size-3.5" /> Show in the page text</button>
                        </li>
                      ))}
                    </ul>
                  ) : <p className="rounded-md border border-dashed border-line px-3 py-2 text-sm text-ink-faint">{field === "watches" ? "No custom watches yet. Add a plain question below and its cited answer will appear here after the next run." : "Not stated on the tracked pages. Left empty, never inferred."}</p>}
                </section>
              );
            })}
          </div>
        );
      }}
    </Load>
    </div>
  );
}

/* ------------------------------------------------------------ custom watches */
function WatchEditor({ company }: { company: CompanyDetail }) {
  const { toast } = useApp();
  const [watches, setWatches] = useState<string[]>(company.watches ?? []);
  const [draft, setDraft] = useState("");
  const save = async (next: string[]) => {
    const r = await api.updateCompany(company.id, { watches: next });
    if (r.ok) { setWatches(r.data.watches ?? []); toast(next.length > watches.length ? "Watch added. It is answered on the next run." : "Watch removed"); }
    else toast(r.error, "error");
  };
  return (
    <Panel title="Custom watches">
      <p className="text-sm text-ink-muted">Plain questions you want answered from this competitor’s pages, such as “Is SSO included in the cheapest plan?”. Each answer is cited and tracked like any other field. Up to 10.</p>
      {watches.length ? (
        <ul className="mt-3 space-y-1.5">
          {watches.map((w) => (
            <li key={w} className="flex items-center gap-2 rounded-md border border-line px-3 py-1.5 text-sm">
              <span className="min-w-0 flex-1">{w}</span>
              <button type="button" aria-label={`Remove watch: ${w}`} onClick={() => save(watches.filter((x) => x !== w))} className="text-ink-faint hover:text-removed"><X className="size-4" /></button>
            </li>
          ))}
        </ul>
      ) : null}
      <form className="mt-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); const q = draft.trim(); if (q.length >= 3 && !watches.includes(q)) { save([...watches, q]); setDraft(""); } }}>
        <label htmlFor="watch-q" className="sr-only">New watch question</label>
        <input id="watch-q" value={draft} onChange={(e) => setDraft(e.target.value)} maxLength={200} disabled={watches.length >= 10}
          placeholder={watches.length >= 10 ? "10 watches is the limit" : "Ask something to keep watching…"}
          className="h-9 min-w-0 flex-1 rounded-md border border-line-strong bg-ground px-3 text-sm text-ink placeholder:text-ink-faint" />
        <Button type="submit" disabled={draft.trim().length < 3 || watches.length >= 10}>Add watch</Button>
      </form>
    </Panel>
  );
}

/* ------------------------------------------------------------ moves timeline */
function MovesTab({ cid }: { cid: number }) {
  const { epoch } = useApp();
  const moves = useResource(() => api.moves({ company_id: cid }), [cid, epoch]);
  const tl = useResource(() => api.timeline(cid), [cid, epoch]);
  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_380px]">
      <div>
        <h3 className="mb-3 text-lg">Strategic moves</h3>
        <Load r={moves} rows={3} empty={(m) => m.length ? null : <Empty title="No moves detected for this company yet">Run #1 stores a baseline. Moves appear when a later run or Manual Snapshot finds a meaningful change against it.</Empty>}>
          {(m) => <ul className="space-y-3">{m.map((x) => <li key={x.id}><MoveCard move={x} /></li>)}</ul>}
        </Load>
      </div>
      <div>
        <h3 className="mb-3 text-lg">Timeline</h3>
        <Load r={tl} rows={5} empty={(t) => t.length ? null : <p className="text-sm text-ink-muted">No events yet.</p>}>
          {(t) => (
            <ol className="relative space-y-4 border-l border-line pl-5">
              {t.slice(0, 40).map((e) => (
                <li key={`${e.type}-${e.id}`} className="relative">
                  <span aria-hidden className={cn("absolute -left-[25px] top-1.5 size-2 rounded-full ring-4 ring-ground", e.type === "move" ? "bg-evidence" : e.type === "external" ? "bg-reworded" : "bg-signal")} />
                  <p className="label-code">{fmtShort(e.ts)} · {e.type} · {e.source}</p>
                  <p className="mt-0.5 text-sm">{e.title}</p>
                  {e.evidence ? <p className="mt-0.5 line-clamp-2 font-mono text-2xs text-ink-muted">“{e.evidence}”</p> : null}
                </li>
              ))}
            </ol>
          )}
        </Load>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------ hiring */
const SENIORITY = ["exec", "director", "principal", "staff", "lead", "senior", "mid", "junior", "intern"];
function HiringTab({ cid }: { cid: number }) {
  const { epoch } = useApp();
  const h = useResource(() => api.companyHiring(cid), [cid, epoch]);
  return (
    <Load r={h} rows={4} empty={(d) => !d.careers_pages.length ? <Empty title="No careers page tracked">Track this company’s careers page to see roles, departments and counts over time.</Empty>
      : !d.series.length && !(d.current_roles ?? []).length ? <Empty title="No hiring data yet">Careers pages are tracked, but no roles have been captured. Run a collection to see roles over time.</Empty> : null}>
      {(d) => {
        const depts = Object.entries(d.series[d.series.length - 1]?.by_department ?? {}).sort((a, b) => b[1] - a[1]);
        const levels = Object.entries(d.series[d.series.length - 1]?.by_seniority ?? {}).sort((a, b) => SENIORITY.indexOf(a[0]) - SENIORITY.indexOf(b[0]));
        const groups = Object.entries((d.current_roles ?? []).reduce<Record<string, typeof d.current_roles>>((m, r) => {
          const k = r.department_resolved ?? "Other"; (m[k] ??= []).push(r); return m;
        }, {})).sort((a, b) => b[1].length - a[1].length);
        const lanes = new Set((d.current_roles ?? []).map((r) => r.source_type).filter(Boolean));
        return (
          <div className="space-y-6">
            <div className="grid grid-cols-2 gap-4 rounded-lg border border-line bg-surface p-4 sm:grid-cols-4">
              <Stat label="Open roles now" value={(d.current_roles ?? []).length} />
              <Stat label="Trend" value={d.trend?.label} tone={d.trend?.label === "growing" ? "signal" : d.trend?.label === "shrinking" ? "removed" : undefined} note={d.trend && d.trend.delta != null ? `${d.trend.delta >= 0 ? "+" : ""}${d.trend.delta}${d.trend.delta_pct != null ? ` (${d.trend.delta_pct}%)` : ""}` : "—"} />
              <Stat label="New departments" value={d.trend?.new_departments?.length ?? 0} note={d.trend?.new_departments?.join(", ") || "none"} />
              <Stat label="New locations" value={d.trend?.new_locations?.length ?? 0} note={d.trend?.new_locations?.join(", ") || "none"} />
            </div>
            <Panel title="Open roles over time">
              <ChartFrame title="Total open roles per snapshot" table={<DataTable head={["Date", "Open roles", "Departments"]} rows={d.series.map((s) => [s.date, s.total, Object.entries(s.by_department).map(([k, v]) => `${k} ${v}`).join(", ")])} />}>
                <TrendArea data={d.series.map((s) => ({ date: fmtShort(s.date), total: s.total }))} x="date" y="total" label="Open roles" />
              </ChartFrame>
            </Panel>
            <div className="grid gap-6 lg:grid-cols-[280px_minmax(0,1fr)]">
              <div className="space-y-6">
                <Panel title="By department (now)">
                  <ul className="space-y-2">{depts.map(([k, v]) => (
                    <li key={k} className="grid grid-cols-[1fr_auto] items-center gap-3 text-sm">
                      <span className="truncate">{k}{d.trend?.department_deltas[k] ? <span className="ml-2 font-mono text-2xs text-signal">{d.trend?.department_deltas[k] > 0 ? "+" : ""}{d.trend?.department_deltas[k]}</span> : null}</span>
                      <span className="font-mono tnum">{v}</span>
                    </li>
                  ))}</ul>
                </Panel>
                {levels.length ? (
                  <Panel title="By seniority (now)">
                    <ul className="space-y-2">{levels.map(([k, v]) => (
                      <li key={k} className="grid grid-cols-[1fr_auto] items-center gap-3 text-sm"><span className="capitalize">{k}</span><span className="font-mono tnum">{v}</span></li>
                    ))}</ul>
                    <p className="mt-3 font-mono text-2xs text-ink-faint">from job titles (same rules for job boards and careers pages)</p>
                  </Panel>
                ) : null}
              </div>
              <Panel title="Current roles · by department, with evidence" actions={<span className="flex gap-1.5">{[...lanes].map((l) => <LaneBadge key={l} type={l} />)}</span>}>
                <div className="space-y-5">{groups.map(([dept, roles]) => (
                  <section key={dept}>
                    <h4 className="label-code mb-1">{dept} · {roles.length}</h4>
                    <ul className="divide-y divide-line">{roles.map((r, i) => (
                      <li key={i} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
                        <span className="font-medium">{r.title}</span>
                        {r.seniority ? <Badge>{r.seniority}</Badge> : null}
                        <span className="text-xs text-ink-muted">{r.location}{r.department_inferred ? " (dept inferred)" : ""}</span>
                        <mark className="ml-auto font-mono text-2xs">{r.evidence}</mark>
                      </li>
                    ))}</ul>
                  </section>
                ))}</div>
              </Panel>
            </div>
          </div>
        );
      }}
    </Load>
  );
}

/* ------------------------------------------------------------ screenshots */
function ScreensTab({ company }: { company: CompanyDetail }) {
  const { epoch } = useApp();
  const vc = useResource(() => api.visualChanges({ company_id: company.id, significant: true }), [company.id, epoch]);
  const latest = useResource(async () => {
    const res = await Promise.all(company.pages.filter((p) => p.tracked).map(async (p) => { const r = await api.snapshots(p.id); return r.ok ? r.data.find((s) => s.screenshot_path) : undefined; }));
    return { ok: true as const, data: res.filter(Boolean) as Snapshot[] };
  }, [company.id, epoch]);
  return (
    <div className="space-y-8">
      <section>
        <h3 className="mb-3 text-lg">Visual changes (pixel diff, regions highlighted)</h3>
        <Load r={vc} rows={2} empty={(v) => v.length ? null : <p className="text-sm text-ink-muted">No significant visual changes. A page counts when ≥0.5% of its pixels change.</p>}>
          {(v) => (
            <ul className="grid gap-4 md:grid-cols-2">
              {v.slice(0, 6).map((x) => (
                <li key={x.id} className="overflow-hidden rounded-lg border border-line bg-surface">
                  {/* eslint-disable-next-line @next/next/no-img-element -- API-served diff image */}
                  <img src={urls.visualDiffImage(x.id)} alt={`Pixel diff for ${host(x.url)}`} loading="lazy" className="aspect-[16/10] w-full object-cover object-top" />
                  <div className="flex items-center justify-between gap-2 p-3 text-xs">
                    <span className="truncate font-mono">{host(x.url)}</span>
                    <Badge tone="evidence">{x.changed_pct.toFixed(1)}% · {x.regions.length} region(s)</Badge>
                    <Link href={`/history/${x.page_id}?old=${x.old_snapshot_id}&new=${x.new_snapshot_id}`} className="shrink-0 text-signal hover:underline">Slider →</Link>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Load>
      </section>
      <section>
        <h3 className="mb-3 text-lg">Latest full-page screenshots</h3>
        <Load r={latest} rows={2} empty={(s) => s.length ? null : <p className="text-sm text-ink-muted">No screenshots yet.</p>}>
          {(s) => (
            <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              {s.map((x) => (
                <li key={x.id} className="overflow-hidden rounded-lg border border-line bg-surface">
                  <a href={urls.screenshot(x.id)} target="_blank" rel="noreferrer" className="block">
                    {/* eslint-disable-next-line @next/next/no-img-element -- API-served screenshot */}
                    <img src={urls.screenshot(x.id)} alt={`Screenshot of ${host(x.url)}, ${fmtDate(x.fetched_at)}`} loading="lazy" className="aspect-[4/5] w-full object-cover object-top transition-transform duration-[var(--duration-fast)] hover:scale-[1.02]" />
                  </a>
                  <p className="truncate p-2 font-mono text-2xs text-ink-muted">{host(x.url)} · {fmtShort(x.fetched_at)}</p>
                </li>
              ))}
            </ul>
          )}
        </Load>
      </section>
    </div>
  );
}

/* ------------------------------------------------------------ Company 360 */
const SRC_LABEL: Record<string, string> = { gdelt: "GDELT", gnews: "Google News RSS", wikidata: "Wikidata", github: "GitHub", hn: "Hacker News", reddit: "Reddit", grounding: "Gemini grounding" };

function NewsItem({ x, onReview }: { x: ExternalItem; onReview?: (a: "confirm" | "reject") => void }) {
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="label-code">{fmtShort(x.published_at)} · {x.publisher ?? x.source}</span>
        <Badge tone={x.reliability >= 0.9 ? "signal" : x.reliability >= 0.6 ? "neutral" : "evidence"}>{x.reliability_tier} {x.reliability.toFixed(2)}</Badge>
        {x.event_type ? <Badge tone="evidence">{x.event_type}</Badge> : null}
        {x.also_reported_by.length ? <span className="text-2xs text-ink-muted">+{x.also_reported_by.length} source(s), deduplicated</span> : null}
      </div>
      <a href={x.url} target="_blank" rel="noreferrer" className="mt-1 inline-flex items-start gap-1 text-sm hover:text-signal">{x.title}<ExternalLink className="mt-1 size-3 shrink-0" /></a>
      {x.summary ? <p className="mt-0.5 line-clamp-2 text-xs text-ink-muted">{x.summary}</p> : null}
      {onReview ? (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span className="text-xs text-evidence">Possible match ({x.resolution_score.toFixed(2)}): {x.resolution_reasons?.join("; ")}. Is this the same company?</span>
          <Button size="sm" variant="primary" onClick={() => onReview("confirm")}><Check /> Same company</Button>
          <Button size="sm" onClick={() => onReview("reject")}><X /> Not them</Button>
        </div>
      ) : null}
    </li>
  );
}

function C360Tab({ cid }: { cid: number }) {
  const { epoch, toast, workspace } = useApp();
  const r = useResource(() => api.company360(cid), [cid, epoch]);
  const [busy, setBusy] = useState(false);
  const refresh = async () => {
    setBusy(true);
    const res = await api.refreshExternal(cid);
    setBusy(false);
    if (res.ok) { toast("External sources refreshed"); r.reload(); } else toast(res.error, "error");
  };
  const review = async (id: number, a: "confirm" | "reject") => {
    const res = await api.reviewExternal(id, a);
    if (res.ok) { toast(a === "confirm" ? "Linked to this company" : "Discarded"); r.reload(); } else toast(res.error, "error");
  };
  return (
    <Load r={r} rows={5}>
      {(d) => {
        const sources = d.coverage.sources.map((s) => ({ name: SRC_LABEL[s.source] ?? s.source, state: (s.status === "ok" ? (s.items ? "ok" : "empty") : "unavailable") as "ok" | "empty" | "unavailable" }));
        const funding = d.events.filter((e) => /fund|acqui|leader|invest|ceo|appoint/i.test(`${e.event_type} ${e.title}`));
        return (
          <div className="space-y-6">
            <Panel code="Coverage" title="Sources checked" actions={<Button size="sm" onClick={refresh} busy={busy}><RefreshCw /> Refresh</Button>}>
              <Coverage sources={sources} />
              <ul className="mt-4 grid gap-x-6 gap-y-1.5 text-xs sm:grid-cols-2 lg:grid-cols-3">
                {d.coverage.sources.map((s) => (
                  <li key={s.id} className="flex gap-2">
                    <span className={cn("mt-1 size-1.5 shrink-0 rounded-full", s.status === "ok" ? "bg-signal" : s.status === "needs_key" ? "bg-evidence" : "bg-removed")} aria-hidden />
                    <span><span className="font-medium">{SRC_LABEL[s.source] ?? s.source}</span> · {s.status.replace("_", " ")}{s.items ? ` · ${s.items} item(s)` : ""}{s.detail ? <span className="block text-ink-muted">{s.detail}</span> : null}</span>
                  </li>
                ))}
              </ul>
              <p className="mt-3 font-mono text-2xs text-ink-faint">checked {fmtDate(d.coverage.last_checked, true)}{workspace?.active === "demo" ? " · recorded responses (demo, offline)" : ""}</p>
            </Panel>
            <div className="grid gap-6 lg:grid-cols-3">
              <Panel code="Facts" title="Company facts">
                {Object.keys(d.facts).length ? (
                  <dl className="space-y-2 text-sm">
                    {Object.entries(d.facts).map(([k, vs]) => (
                      <div key={k} className="grid grid-cols-[96px_1fr] gap-2">
                        <dt className="label-code pt-0.5">{k.replace(/_/g, " ")}</dt>
                        <dd>{vs.map((v, i) => <span key={i} className="block">{v.value} {v.url ? <a href={v.url} target="_blank" rel="noreferrer" className="font-mono text-2xs text-ink-faint hover:text-ink">[{v.source}]</a> : <span className="font-mono text-2xs text-ink-faint">[{v.source}]</span>}</span>)}</dd>
                      </div>
                    ))}
                  </dl>
                ) : <p className="text-sm text-ink-muted">No facts found. Wikidata had no confident match for this company.</p>}
              </Panel>
              <Panel code="Sentiment" title="Mentions sentiment">
                <p className="font-display text-3xl tnum">{d.sentiment.mean == null ? "—" : d.sentiment.mean.toFixed(2)}</p>
                <p className="mt-1 text-xs text-ink-muted">{d.sentiment.items} item(s) · {d.sentiment.positive} positive · {d.sentiment.negative} negative</p>
                <p className="mt-2 font-mono text-2xs text-ink-faint">{d.sentiment.method}</p>
              </Panel>
              <Panel code="Tech" title="Tech activity">
                {d.tech_activity.length ? <ul className="space-y-2 text-sm">{d.tech_activity.map((t) => <li key={t.id}><a href={t.url} target="_blank" rel="noreferrer" className="hover:text-signal">{t.title}</a><p className="text-xs text-ink-muted">{t.summary}</p></li>)}</ul>
                  : <p className="text-sm text-ink-muted">No GitHub organisation matched.</p>}
              </Panel>
            </div>
            <div className="grid gap-6 lg:grid-cols-2">
              <Panel code="News" title="News timeline">
                {d.news_timeline.length ? <ul className="divide-y divide-line">{d.news_timeline.map((x) => <NewsItem key={x.id} x={x} />)}</ul> : <p className="text-sm text-ink-muted">No matched news.</p>}
              </Panel>
              <div className="space-y-6">
                <Panel code="Events" title="Funding & leadership">
                  {funding.length ? <ul className="divide-y divide-line">{funding.map((x) => <NewsItem key={x.id} x={x} />)}</ul> : <p className="text-sm text-ink-muted">No funding, acquisition or leadership events found.</p>}
                </Panel>
                {d.possible_matches.length ? (
                  <Panel code="Confirm" title="Possible matches">
                    <ul className="divide-y divide-line">{d.possible_matches.map((x) => <NewsItem key={x.id} x={x} onReview={(a) => review(x.id, a)} />)}</ul>
                  </Panel>
                ) : null}
              </div>
            </div>
          </div>
        );
      }}
    </Load>
  );
}

/* ------------------------------------------------------------ page */
export default function CompetitorView() {
  const { id } = useParams<{ id: string }>();
  const cid = Number(id);
  const params = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const { epoch, workspace, toast } = useApp();
  const runNow = useRunNow();
  const c = useResource(() => api.company(cid), [cid, epoch]);
  const moves = useResource(() => api.moves({ company_id: cid }), [cid, epoch]);
  const tab = (params.get("tab") as TabKey) ?? "profile";
  const setTab = (k: TabKey) => router.replace(`${path}${k === "profile" ? "" : `?tab=${k}`}`, { scroll: false });
  const [busy, setBusy] = useState(false);
  const [snapFor, setSnapFor] = useState<Page | null | undefined>(undefined); // undefined = closed, null = no page

  if (c.state === "loading") return <LoadingBlock rows={6} />;
  if (c.state === "error") return <ErrorState error={c.error} onRetry={c.reload} title={c.status === 404 ? "Company not found in this workspace" : undefined} />;
  const co = c.data;
  const top = moves.state === "ok" ? moves.data.find((m) => m.significance === "high" && m.review_status !== "rejected") : undefined;
  const blocked = co.pages.filter((p) => p.tracked && needsSnapshot(p));

  return (
    <div>
      <PageHeader code={co.is_baseline ? "Your company · baseline" : "Competitor"} title={co.name}
        lead={<a href={co.base_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono text-sm hover:text-ink">{host(co.base_url)} <ExternalLink className="size-3" /></a>}
        actions={<>
          {!co.is_baseline ? <Link href={`/battlecards?company=${co.id}`} className="inline-flex h-9 items-center gap-2 rounded-md border border-line-strong px-3.5 text-sm hover:bg-raised"><Swords className="size-4" /> Battlecard</Link> : null}
          <Link href={`/positioning`} className="inline-flex h-9 items-center gap-2 rounded-md border border-line-strong px-3.5 text-sm hover:bg-raised"><Crosshair className="size-4" /> Positioning</Link>
          <Link href={`/ask?company=${co.id}`} className="inline-flex h-9 items-center gap-2 rounded-md border border-line-strong px-3.5 text-sm hover:bg-raised"><MessageSquareText className="size-4" /> Ask about {co.name}</Link>
          <Button onClick={() => setSnapFor(blocked[0] ?? null)} disabled={workspace?.active === "demo"} title={workspace?.active === "demo" ? "Manual snapshots run the real pipeline, so they are off in the demo workspace" : "Paste page copy or upload a saved .html page"}><Camera /> Manual snapshot</Button>
          <Button variant="primary" busy={busy} disabled={!co.pages.some((p) => p.tracked)} title={co.pages.some((p) => p.tracked) ? undefined : "Track at least one page first"} onClick={async () => { setBusy(true); await runNow(co.id); setBusy(false); }}><Play /> {workspace?.active === "demo" ? "Replay run" : "Run now"}</Button>
        </>} />
      <div className="-mt-3 mb-5"><CompanySourceBadges pages={co.pages} /></div>
      {blocked.length && workspace?.active !== "demo" ? (
        <div role="status" className="mb-5 rounded-lg border border-removed/40 bg-removed/5 px-4 py-3 text-sm">
          <p className="flex items-center gap-2 font-medium"><ShieldAlert className="size-4 text-removed" aria-hidden /> {blocked.length} tracked page(s) need a manual snapshot</p>
          <p className="mt-1 text-ink-muted">robots.txt disallows RivalWatch or the site blocked the request. RivalWatch does not work around blocks; capture the page from your own browser instead.</p>
          <ul className="mt-2 space-y-1">
            {blocked.map((p) => (
              <li key={p.id} className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs">{host(p.url)}</span>
                <span className="font-mono text-2xs text-ink-faint">{p.latest?.collection_status?.replace("_", " ")}{p.latest?.reason ? ` · ${p.latest.reason}` : ""}</span>
                <Button size="sm" onClick={() => setSnapFor(p)}><Camera /> Snapshot / bookmarklet</Button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <ManualSnapshotDialog open={snapFor !== undefined} onClose={() => setSnapFor(undefined)} company={co} page={snapFor} onDone={() => c.reload()} />
      {top ? (
        <div className="mb-5 flex items-center gap-3 rounded-lg border border-evidence/40 bg-evidence/5 px-4 py-3 text-sm">
          <SignalStrength level="high" ping={top.review_status === "pending"} />
          <span className="min-w-0 flex-1">{top.so_what}</span>
          <Link href={`/moves?company=${co.id}`} className="shrink-0 text-signal hover:underline">Moves →</Link>
        </div>
      ) : null}
      <Tabs label="Company sections" value={tab} onChange={setTab}
        tabs={[{ key: "profile", label: "Profile" }, { key: "pages", label: "Tracked pages", count: co.pages.filter((p) => p.tracked).length }, { key: "moves", label: "Moves & timeline", count: moves.state === "ok" ? moves.data.length : undefined }, { key: "hiring", label: "Hiring" }, { key: "screens", label: "Screenshots" }, { key: "c360", label: "Company 360" }]} />
      <div className="mt-6" role="tabpanel">
        {tab === "profile" ? <ProfileTab company={co} />
          : tab === "pages" ? (
            <Panel title="Tracked pages & schedule" actions={
              <label className="flex items-center gap-2 text-xs text-ink-muted"><span aria-hidden>Schedule</span>
                <select aria-label={`Schedule for ${co.name}`} value={co.schedule} onChange={async (e) => { const r = await api.updateCompany(co.id, { schedule: e.target.value as typeof co.schedule }); if (r.ok) { c.setData((x) => ({ ...x, ...r.data })); toast(`Schedule: ${r.data.schedule}`); } else toast(r.error, "error"); }}
                  className="h-8 rounded-md border border-line-strong bg-ground px-2 text-xs text-ink"><option>manual</option><option>daily</option><option>weekly</option></select>
              </label>}>
              <PagePicker company={co} onChange={(pages) => c.setData((x) => ({ ...x, pages }))} />
            </Panel>
          )
          : tab === "moves" ? <MovesTab cid={cid} />
          : tab === "hiring" ? <HiringTab cid={cid} />
          : tab === "screens" ? <ScreensTab company={co} />
          : <C360Tab cid={cid} />}
      </div>
    </div>
  );
}
