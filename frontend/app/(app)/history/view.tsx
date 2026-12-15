"use client";
import Link from "next/link";
import { useApp } from "@/components/rw/app-context";
import { RealEmpty } from "@/components/rw/onboarding";
import { Badge, Load, PageHeader, Panel } from "@/components/rw/ui";
import { api } from "@/lib/api";
import { fmtShort, host } from "@/lib/format";
import type { CompanyDetail } from "@/lib/types";
import { useResource } from "@/lib/use-resource";

export default function HistoryIndex() {
  const { epoch } = useApp();
  const all = useResource(async () => {
    const cs = await api.companies();
    if (!cs.ok) return cs;
    const details = await Promise.all(cs.data.map((c) => api.company(c.id)));
    const bad = details.find((d) => !d.ok);
    if (bad && !bad.ok) return bad;
    return { ok: true as const, data: details.map((d) => (d as { ok: true; data: CompanyDetail }).data) };
  }, [epoch]);
  return (
    <div>
      <PageHeader code="Watch · history" title="History & diff" lead="Pick a tracked page to scrub its snapshot timeline and compare any two versions: changes with evidence from both sides, the text diff, and a visual before/after." />
      <Load r={all} rows={4} empty={(xs) => xs.some((c) => c.pages.length) ? null : <RealEmpty title="No pages tracked yet" action={<Link href="/competitors" className="text-signal">Add pages →</Link>}>Run #1 stores a baseline snapshot of each tracked page. Run #2 or a Manual Snapshot produces the first diff you can scrub here.</RealEmpty>}>
        {(xs) => (
          <div className="grid gap-4 md:grid-cols-2">
            {xs.filter((c) => c.pages.length).map((c) => (
              <Panel key={c.id} title={c.name} code={c.is_baseline ? "you" : "rival"}>
                <ul className="divide-y divide-line">
                  {c.pages.map((p) => (
                    <li key={p.id}>
                      <Link href={`/history/${p.id}`} className="flex items-center gap-3 py-2 hover:text-signal">
                        <Badge>{p.kind}</Badge>
                        <span className="min-w-0 flex-1 truncate font-mono text-xs" title={p.url}>{host(p.url)}</span>
                        {p.latest ? <span className="shrink-0 font-mono text-2xs text-ink-faint">last captured {fmtShort(p.latest.fetched_at)}</span> : <span className="label-code">never captured</span>}
                        {!p.tracked ? <span className="label-code">untracked</span> : null}
                      </Link>
                    </li>
                  ))}
                </ul>
              </Panel>
            ))}
          </div>
        )}
      </Load>
    </div>
  );
}
