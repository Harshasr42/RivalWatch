"use client";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { Download, FilePlus2 } from "lucide-react";
import { useApp } from "@/components/rw/app-context";
import { CitedText } from "@/components/rw/evidence";
import { Badge, Button, Empty, Load, LinkButton, PageHeader, Panel } from "@/components/rw/ui";
import { api, urls } from "@/lib/api";
import { fmtDate, fmtShort } from "@/lib/format";
import type { BriefingSection } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { cn } from "@/lib/utils";

const SECTIONS: [BriefingSection, string][] = [["summary", "Summary"], ["moves", "Strategic moves"], ["website_changes", "Website changes"], ["news", "News & external"], ["hiring", "Hiring"], ["actions", "What to do"]];

function Detail({ id }: { id: number }) {
  const r = useResource(() => api.briefing(id), [id]);
  return (
    <Load r={r} rows={6}>
      {(b) => (
        <article>
          <header className="mb-5 flex flex-wrap items-center gap-3">
            <div>
              <p className="label-code">Week of {fmtDate(b.period_start)} → {fmtDate(b.period_end)}</p>
              <p className="mt-1 text-xs text-ink-muted">{b.source}{b.model_id ? ` · ${b.model_id}` : ""} · {Object.keys(b.content?.evidence ?? {}).length} evidence item(s){b.content?.baseline ? ` · for ${b.content.baseline}` : ""}</p>
            </div>
            <span className="ml-auto flex flex-wrap gap-2">
              <LinkButton href={urls.briefingExport(b.id, "md")} download><Download /> Markdown</LinkButton>
              <LinkButton href={urls.briefingExport(b.id, "html")} download>HTML</LinkButton>
              <LinkButton href={urls.briefingExport(b.id, "pdf")} download>PDF</LinkButton>
            </span>
          </header>
          <div className="space-y-5">
            {SECTIONS.map(([k, label]) => {
              const lines = b.content?.sections[k] ?? [];
              return (
                <section key={k} className={cn("border-t border-line pt-4", k === "actions" && "rounded-lg border border-signal/40 bg-signal-wash p-4")}>
                  <h3 className={cn("mb-2 text-base", k === "actions" && "text-signal")}>{label}</h3>
                  {lines.length ? <div className="space-y-2.5">{lines.map((l, i) => <CitedText key={i} line={l} evidence={b.content!.evidence} />)}</div>
                    : <p className="text-sm text-ink-faint">Nothing with evidence this week.</p>}
                </section>
              );
            })}
          </div>
        </article>
      )}
    </Load>
  );
}

export default function BriefingsView() {
  const { epoch, toast } = useApp();
  const params = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const list = useResource(() => api.briefings(), [epoch]);
  const [busy, setBusy] = useState(false);
  const sel = Number(params.get("id")) || (list.state === "ok" ? list.data[0]?.id : undefined);
  const generate = async () => {
    setBusy(true);
    const r = await api.createBriefing(7);
    setBusy(false);
    if (r.ok) { list.reload(); router.replace(`${path}?id=${r.data.id}`); toast("Briefing generated from the last 7 days of evidence"); } else toast(r.error, "error");
  };
  return (
    <div>
      <PageHeader code="Understand · briefings" title="Weekly briefings"
        lead="A weekly summary of moves, changes, news and hiring, plus what to do about it. Every sentence cites stored evidence; uncited sentences are dropped."
        actions={<Button variant="primary" busy={busy} onClick={generate}><FilePlus2 /> Generate this week</Button>} />
      <Load r={list} rows={4} empty={(xs) => xs.length ? null : <Empty title="No briefings yet" action={<Button variant="primary" busy={busy} onClick={generate}><FilePlus2 /> Generate the first one</Button>}>A briefing summarises the week’s moves, website changes, news and hiring. Every sentence cites stored evidence.</Empty>}>
        {(xs) => (
          <div className="grid gap-6 lg:grid-cols-[240px_minmax(0,1fr)]">
            <Panel title="Archive" bodyClass="p-1.5">
              <ul>
                {xs.map((b) => (
                  <li key={b.id}>
                    <button type="button" onClick={() => router.replace(`${path}?id=${b.id}`, { scroll: false })} aria-current={b.id === sel || undefined}
                      className={cn("flex w-full items-center justify-between gap-2 rounded-md px-3 py-2 text-left text-sm", b.id === sel ? "bg-raised" : "text-ink-muted hover:bg-raised/60 hover:text-ink")}>
                      <span>{fmtShort(b.period_start)} – {fmtShort(b.period_end)}<span className="block font-mono text-2xs text-ink-faint">#{b.id} · generated {fmtDate(b.created_at, true)}</span></span><Badge>{b.source}</Badge>
                    </button>
                  </li>
                ))}
              </ul>
            </Panel>
            <Panel>{sel ? <Detail key={sel} id={sel} /> : null}</Panel>
          </div>
        )}
      </Load>
    </div>
  );
}
