"use client";
import Link from "next/link";
import { useApp } from "@/components/rw/app-context";
import { Badge, Empty, Load, PageHeader } from "@/components/rw/ui";
import { api } from "@/lib/api";
import { ago, fmtDate } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

export default function RunsView() {
  const { epoch, companyName } = useApp();
  const runs = useResource(() => api.runs(200), [epoch]);
  return (
    <div>
      <PageHeader code="Watch · run log" title="Runs" lead="Every manual, scheduled and retry run, with per-page outcomes. Open one to watch it live or replay it step by step." />
      <Load r={runs} rows={6} empty={(xs) => xs.length ? null : <Empty title="No runs yet">Start one from Competitors with “Run now”. Scheduled runs appear here too.</Empty>}>
        {(xs) => (
          <div className="overflow-x-auto rounded-lg border border-line">
            <table className="w-full min-w-[720px] text-sm">
              <caption className="sr-only">Runs, newest first</caption>
              <thead className="bg-surface text-left">
                <tr className="border-b border-line">
                  {["Run", "Company", "Trigger", "Status", "Pages", "Model calls", "Changes", "Started"].map((h) => <th key={h} scope="col" className="px-3 py-2.5 label-code font-normal">{h}</th>)}
                </tr>
              </thead>
              <tbody>
                {xs.map((r) => {
                  const s = r.stats && "attempted" in r.stats ? r.stats : null; // a run that failed early has {} stats
                  const partial = r.status === "done" && !!s && s.collection_failure + s.extraction_failure + s.robots_blocked + (s.blocked_by_site ?? 0) > 0;
                  return (
                    <tr key={r.id} className="border-b border-line last:border-0 hover:bg-surface">
                      <td className="px-3 py-2.5"><Link href={`/runs/${r.id}`} className="font-mono text-signal hover:underline">#{r.id}</Link></td>
                      <td className="px-3 py-2.5">{companyName(r.company_id)}</td>
                      <td className="px-3 py-2.5 font-mono text-xs text-ink-muted">{r.trigger}{r.attempt ? ` ·${r.attempt}` : ""}</td>
                      <td className="px-3 py-2.5"><Badge tone={partial ? "evidence" : r.status === "done" ? "signal" : r.status === "failed" ? "removed" : "evidence"}>{partial ? "partial" : r.status}</Badge></td>
                      <td className="px-3 py-2.5 font-mono text-xs tnum">{s ? `${s.ok + s.unchanged}/${s.attempted}${s.collection_failure + s.extraction_failure ? ` · ${s.collection_failure + s.extraction_failure} failed` : ""}${s.robots_blocked + (s.blocked_by_site ?? 0) ? ` · ${s.robots_blocked + (s.blocked_by_site ?? 0)} blocked` : ""}` : "—"}</td>
                      <td className="px-3 py-2.5 font-mono text-xs tnum">{s ? `${s.model_calls} (${s.model_calls_saved} saved)` : "—"}</td>
                      <td className="px-3 py-2.5 font-mono text-xs tnum">{s?.meaningful_changes ?? "—"}</td>
                      <td className="px-3 py-2.5 text-xs text-ink-muted" title={fmtDate(r.started_at, true)}>{ago(r.started_at)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Load>
    </div>
  );
}
