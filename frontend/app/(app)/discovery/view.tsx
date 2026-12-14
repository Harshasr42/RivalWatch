"use client";
import Link from "next/link";
import { useState } from "react";
import { Check, ExternalLink, Telescope, X } from "lucide-react";
import { useApp } from "@/components/rw/app-context";
import { Badge, Button, Empty, Load, PageHeader, Tabs } from "@/components/rw/ui";
import { api } from "@/lib/api";
import { host } from "@/lib/format";
import type { Suggestion } from "@/lib/types";
import { useResource } from "@/lib/use-resource";

type St = Suggestion["status"];

export default function DiscoveryView() {
  const { epoch, toast, baseline, reloadCompanies } = useApp();
  const [status, setStatus] = useState<St>("suggested");
  const r = useResource(() => api.suggestions(), [epoch]);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    const res = await api.discoverCompetitors();
    setBusy(false);
    if (res.ok) { r.reload(); toast("Suggestions updated. Each one is verified against its own homepage first."); } else toast(res.error, "error");
  };
  const [deciding, setDeciding] = useState<number[]>([]);
  const decide = async (s: Suggestion, action: "approve" | "dismiss") => {
    if (deciding.includes(s.id)) return; // a second click while the first is running would submit twice (409)
    setDeciding((d) => [...d, s.id]);
    const res = await api.decideSuggestion(s.id, action);
    setDeciding((d) => d.filter((x) => x !== s.id));
    if (!res.ok) { toast(res.error, "error"); if (r.state === "ok") r.reload(); return; }
    const status: St = action === "approve" ? "approved" : "dismissed";
    if (r.state === "ok") r.setData((xs) => xs.map((x) => (x.id === s.id ? { ...x, ...res.data, status } : x)));
    if (action === "approve") { reloadCompanies(); toast(`${s.name} added to Competitors. Its pages are discovered and monitored automatically.`); } else toast(`${s.name} dismissed`);
  };
  const count = (s: St) => (r.state === "ok" ? r.data.filter((x) => x.status === s).length : undefined);
  return (
    <div>
      <PageHeader code="Watch · discovery" title="Competitor discovery"
        lead={<>Suggested from {baseline ? <strong>{baseline.name}</strong> : "your company"}’s own site profile, by the LLM plus a profile-similarity check. Each comes with a reason. Nothing is monitored until you approve it.</>}
        actions={<Button variant="primary" busy={busy} onClick={run} disabled={!baseline} title={!baseline ? "Set a baseline company first" : undefined}><Telescope /> Find competitors</Button>} />
      {!baseline ? <Empty title="Set your company as the baseline first" action={<Link className="text-signal" href="/competitors">Competitors →</Link>}>Discovery reads your company’s profile to find direct competitors.</Empty> : (
        <>
          <Tabs label="Suggestion status" value={status} onChange={setStatus}
            tabs={[{ key: "suggested", label: "To review", count: count("suggested") }, { key: "approved", label: "Approved", count: count("approved") }, { key: "dismissed", label: "Dismissed", count: count("dismissed") }]} />
          <div className="mt-5">
            <Load r={r} rows={3} empty={(xs) => xs.some((x) => x.status === status) ? null : (
              <Empty title={status === "suggested" ? "No suggestions to review" : `Nothing ${status}`}>
                {status === "suggested" ? "Run “Find competitors”. In the demo workspace, only recorded responses are available offline." : null}
              </Empty>
            )}>
              {(xs) => (
                <ul className="grid gap-3 lg:grid-cols-2">
                  {xs.filter((x) => x.status === status).map((s) => (
                    <li key={s.id} className="rw-arrive rounded-lg border border-line bg-surface p-4">
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="font-display text-lg">{s.name}</p>
                        {s.similarity != null ? <Badge tone={s.similarity >= 0.5 ? "signal" : "neutral"}>similarity {s.similarity.toFixed(2)}</Badge> : null}
                        <a href={s.url} target="_blank" rel="noreferrer" className="ml-auto inline-flex items-center gap-1 font-mono text-xs text-ink-muted hover:text-ink">{host(s.url)} <ExternalLink className="size-3" /></a>
                      </div>
                      <p className="mt-2 text-sm text-ink-muted"><span className="label-code mr-2">Reason</span>{s.reason}</p>
                      {s.status === "suggested" ? (
                        <div className="mt-3 flex gap-2">
                          <Button size="sm" variant="primary" busy={deciding.includes(s.id)} onClick={() => decide(s, "approve")}><Check /> Approve & monitor</Button>
                          <Button size="sm" disabled={deciding.includes(s.id)} onClick={() => decide(s, "dismiss")}><X /> Dismiss</Button>
                        </div>
                      ) : s.company_id ? <Link href={`/competitors/${s.company_id}?tab=pages`} className="mt-3 inline-block text-sm text-signal hover:underline">Pick pages →</Link> : null}
                    </li>
                  ))}
                </ul>
              )}
            </Load>
          </div>
        </>
      )}
    </div>
  );
}
