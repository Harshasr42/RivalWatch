"use client";
import Link from "next/link";
import type { ReactNode } from "react";
import { ArrowRight, Bell, Newspaper } from "lucide-react";
import { useApp } from "@/components/rw/app-context";
import { AnalyticsSection } from "@/components/rw/analytics";
import { CitedText } from "@/components/rw/evidence";
import { MoveCard } from "@/components/rw/items";
import { GettingStarted, RealEmpty } from "@/components/rw/onboarding";
import { PriceTicker } from "@/components/rw/ticker";
import { ChangeTag } from "@/components/rw/signals";
import { Empty, ErrorState, Load, LoadingBlock, PageHeader, Panel, Stat } from "@/components/rw/ui";
import { api } from "@/lib/api";
import { ago, fieldLabel, fmtDate, fmtShort } from "@/lib/format";
import type { Move, Run } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { cn } from "@/lib/utils";

const RANK = { high: 0, medium: 1, low: 2 } as const;
const WEEK = 7 * 864e5;

function thisWeek(moves: Move[]) {
  const sorted = [...moves].sort((a, b) => RANK[a.significance] - RANK[b.significance] || b.occurred_at.localeCompare(a.occurred_at));
  const latest = moves.reduce((m, x) => (x.occurred_at > m ? x.occurred_at : m), "");
  const now = Date.now();
  const recent = sorted.filter((m) => now - new Date(m.occurred_at + "Z").getTime() <= WEEK);
  if (recent.length) return { list: recent, label: "Last 7 days" };
  if (!latest) return { list: [], label: "Last 7 days" };
  const anchor = new Date(latest + "Z").getTime(); // nothing this week: show the latest recorded week, labelled as such
  return { list: sorted.filter((m) => anchor - new Date(m.occurred_at + "Z").getTime() <= WEEK), label: `Latest recorded week (to ${fmtShort(latest)})` };
}

/** A KPI tile that links to the records it counts, with a visible caption saying what the number means. */
function Kpi({ href, caption, children }: { href: string; caption: string; children: ReactNode }) {
  return (
    <Link href={href} className="group block rounded-md p-3 transition-colors duration-[var(--duration-quick)] hover:bg-raised focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-signal/40">
      {children}
      <p className="mt-2 flex items-start gap-1 text-xs leading-4 text-ink-faint group-hover:text-ink-muted">
        <span>{caption}</span>
        <ArrowRight className="mt-px size-3 shrink-0 opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100" aria-hidden />
      </p>
    </Link>
  );
}

function Health({ runs }: { runs: Run[] }) {
  const { companies } = useApp();
  const latest = new Map<number, Run>();
  for (const r of runs) if (r.company_id != null && !latest.has(r.company_id)) latest.set(r.company_id, r);
  const rows = companies.map((c) => ({ c, r: latest.get(c.id) }));
  if (!rows.length) return <Empty title="No companies yet" action={<Link className="text-signal" href="/competitors">Add a competitor →</Link>}>Add your own company as the baseline, then the competitors you want to watch. Their run health shows up here.</Empty>;
  return (
    <ul className="divide-y divide-line">
      {rows.map(({ c, r }) => {
        const s = r?.stats && "attempted" in r.stats ? r.stats : null; // a run that failed early has {} stats
        const failed = s ? s.collection_failure + s.extraction_failure : 0;
        const tone = !r ? "faint" : r.status === "failed" || (s && failed === s.attempted && s.attempted > 0) ? "removed" : failed || s?.robots_blocked || s?.blocked_by_site ? "evidence" : "signal";
        return (
          <li key={c.id} className="flex items-center gap-3 py-2.5">
            <span aria-hidden className={cn("size-2 shrink-0 rounded-full", tone === "signal" && "bg-signal", tone === "evidence" && "bg-evidence", tone === "removed" && "bg-removed", tone === "faint" && "bg-line-strong")} />
            <Link href={`/competitors/${c.id}`} className="min-w-0 flex-1 truncate text-sm hover:text-signal">{c.name}{c.is_baseline ? <span className="ml-2 label-code">you</span> : null}</Link>
            {r && s ? (
              <span className="font-mono text-2xs text-ink-muted tnum">
                {s.ok + s.unchanged}/{s.attempted} ok{failed ? ` · ${failed} failed` : ""}{s.robots_blocked + (s.blocked_by_site ?? 0) ? ` · ${s.robots_blocked + (s.blocked_by_site ?? 0)} blocked` : ""}
              </span>
            ) : <span className="font-mono text-2xs text-ink-faint">never run</span>}
            <Link href={r ? `/runs/${r.id}` : `/competitors/${c.id}`} className="font-mono text-2xs text-ink-faint hover:text-ink">{r ? ago(r.started_at) : "set up"}</Link>
          </li>
        );
      })}
    </ul>
  );
}

export default function CommandView() {
  const { epoch, unread, unreadCount, companies, workspace } = useApp();
  const moves = useResource(() => api.moves(), [epoch]);
  const pending = useResource(() => api.changes({ status: "pending", meaningful: true }), [epoch]);
  const all = useResource(() => api.changes({ meaningful: true }), [epoch]);
  const runs = useResource(() => api.runs(200), [epoch]);
  const brief = useResource(() => api.latestBriefing(), [epoch]);

  const week = moves.state === "ok" ? thisWeek(moves.data) : null;
  const saved = runs.state === "ok" ? runs.data.reduce((a, r) => a + (r.stats?.model_calls_saved ?? 0), 0) : null;
  const calls = runs.state === "ok" ? runs.data.reduce((a, r) => a + (r.stats?.model_calls ?? 0), 0) : null;
  const pendingMoves = moves.state === "ok" ? moves.data.filter((m) => m.review_status === "pending").length : null;
  const rivalCount = companies.filter((c) => !c.is_baseline).length;
  const doneRuns = runs.state === "ok" ? runs.data.filter((r) => r.status === "done").length : null;
  const failedRuns = runs.state === "ok" ? runs.data.filter((r) => r.status === "failed").length : 0;

  return (
    <div>
      <PageHeader code={`Command centre · ${workspace ? (workspace.active === "demo" ? "Sandbox" : "Live") : "…"}`} title="What changed, why it matters, what to do"
        lead="Competitor moves ranked by significance, alerts waiting for you, changes to review, and the health of every watched company." />

      <GettingStarted moves={moves} changes={all} />

      {all.state === "ok" ? <div className="mb-6"><PriceTicker changes={all.data} /></div> : null}

      <div className="mb-6 grid grid-cols-2 gap-2 rounded-lg border border-line bg-surface p-3 sm:grid-cols-3">
        <Kpi href="/competitors" caption="Competitors you track. Your own baseline is counted separately.">
          <Stat label="Companies watched" value={rivalCount} count={rivalCount} note={companies.some((c) => c.is_baseline) ? "+ your baseline" : "no baseline set"} />
        </Kpi>
        <Kpi href="/moves" caption="Proposed strategic moves waiting for you to confirm or reject.">
          <Stat label="Moves to review" value={pendingMoves ?? "—"} count={pendingMoves ?? undefined} tone="evidence" />
        </Kpi>
        <Kpi href="/moves?tab=changes" caption="Meaningful page changes waiting for review.">
          <Stat label="Changes to review" value={pending.state === "ok" ? pending.data.length : "—"} count={pending.state === "ok" ? pending.data.length : undefined} />
        </Kpi>
        <Kpi href="/alerts" caption="Alerts raised by your rules that you have not opened yet.">
          <Stat label="Unread alerts" value={unreadCount} count={unreadCount} tone={unreadCount ? "evidence" : undefined} />
        </Kpi>
        <Kpi href="/runs" caption="Finished runs. A finished run can still contain failed pages; see Competitor health.">
          <Stat label="Runs completed" value={doneRuns ?? "—"} count={doneRuns ?? undefined} tone="signal"
            note={runs.state === "ok" ? `${failedRuns} failed · ${runs.data.length} recorded` : undefined} />
        </Kpi>
        <Kpi href="/runs" caption="Pages whose content hash is unchanged are not sent to the AI again.">
          <Stat label="Model calls saved" value={saved ?? "—"} count={saved ?? undefined} tone="signal" note={calls != null ? `by hashing · ${calls} made` : undefined} />
        </Kpi>
      </div>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_380px]">
        <Panel code="01" title="This week’s moves" actions={<Link href="/moves" className="inline-flex items-center gap-1 text-sm text-ink-muted hover:text-ink">All moves <ArrowRight className="size-3.5" /></Link>}>
          <Load r={moves} rows={4}>
            {() => week && week.list.length ? (
              <div className="space-y-3">
                <p className="label-code">{week.label} · sorted by significance</p>
                {week.list.slice(0, 6).map((m) => <MoveCard key={m.id} move={m} compact={week.list.length > 3} />)}
              </div>
            ) : (
              <RealEmpty title="No strategic moves yet" action={<Link className="text-signal" href="/competitors">Run a competitor →</Link>}>
                Run #1 stores a baseline snapshot. Moves appear when Run #2 (or a Manual Snapshot) finds a meaningful diff against it, and only if the evidence gate passes.
              </RealEmpty>
            )}
          </Load>
        </Panel>

        <div className="space-y-6">
          <Panel code="02" title="Alerts" actions={<Link href="/alerts" className="text-sm text-ink-muted hover:text-ink">Inbox →</Link>}>
            {unread.length ? (
              <ul className="space-y-2.5">
                {unread.slice(0, 5).map((a) => (
                  <li key={a.id} className="rw-arrive flex gap-3">
                    <Bell className="mt-0.5 size-4 shrink-0 text-evidence" aria-hidden />
                    <div className="min-w-0">
                      <p className="truncate text-sm">{a.title}</p>
                      <p className="line-clamp-2 text-xs text-ink-muted">{a.body}</p>
                    </div>
                    <time className="ml-auto shrink-0 font-mono text-2xs text-ink-faint">{fmtShort(a.created_at)}</time>
                  </li>
                ))}
              </ul>
            ) : <p className="text-sm text-ink-muted">No unread alerts. In-app alerts always work. Telegram and email are optional (see Alerts).</p>}
          </Panel>

          <Panel code="03" title="Pending reviews" actions={<Link href="/moves?tab=changes" className="text-sm text-ink-muted hover:text-ink">Review queue →</Link>}>
            <Load r={pending} rows={3}>
              {(list) => list.length ? (
                <ul className="divide-y divide-line">
                  {list.slice(0, 5).map((c) => (
                    <li key={c.id} className="flex items-center gap-2 py-2">
                      <ChangeTag type={c.change_type} />
                      <span className="min-w-0 flex-1 truncate text-sm">{c.item_key}</span>
                      <span className="label-code shrink-0">{fieldLabel(c.field)}</span>
                    </li>
                  ))}
                  {list.length > 5 ? <li className="pt-2 text-xs text-ink-muted">+ {list.length - 5} more</li> : null}
                </ul>
              ) : <p className="text-sm text-ink-muted">Review queue is clear.</p>}
            </Load>
          </Panel>

          <Panel code="04" title="Competitor health">
            {runs.state === "error" ? <ErrorState error={runs.error} onRetry={runs.reload} /> : runs.state === "loading" ? <LoadingBlock rows={3} /> : <Health runs={runs.data} />}
          </Panel>
        </div>
      </div>

      <AnalyticsSection />

      <Panel className="mt-6" code="05" title="Briefing preview" actions={<Link href="/briefings" className="inline-flex items-center gap-1 text-sm text-ink-muted hover:text-ink"><Newspaper className="size-3.5" /> Archive</Link>}>
        {brief.state === "error" && brief.status === 404 ? (
          <Empty title="No briefing yet">Generate one from Briefings. Every sentence cites stored evidence.</Empty>
        ) : (
          <Load r={brief} rows={3}>
            {(b) => (
              <div>
                <p className="label-code mb-3">{fmtDate(b.period_start)} → {fmtDate(b.period_end)} · {b.source}{b.model_id ? ` · ${b.model_id}` : ""}</p>
                <div className="grid gap-4 md:grid-cols-2">
                  <div>
                    <p className="mb-2 text-sm font-medium">Summary</p>
                    <div className="space-y-2">{(b.content?.sections.summary ?? []).map((l, i) => <CitedText key={i} line={l} evidence={b.content!.evidence} />)}</div>
                  </div>
                  <div>
                    <p className="mb-2 text-sm font-medium text-signal">What to do</p>
                    <div className="space-y-2">{(b.content?.sections.actions ?? []).map((l, i) => <CitedText key={i} line={l} evidence={b.content!.evidence} />)}</div>
                  </div>
                </div>
              </div>
            )}
          </Load>
        )}
      </Panel>
    </div>
  );
}
