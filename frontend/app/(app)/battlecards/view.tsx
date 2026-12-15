"use client";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Download, LayoutGrid, Pencil, RefreshCw, Save, Trash2, X } from "lucide-react";
import { useApp } from "@/components/rw/app-context";
import { CitedText } from "@/components/rw/evidence";
import { BATTLECARDS_VISITED, RealEmpty, setFlag } from "@/components/rw/onboarding";
import { Badge, Button, ErrorState, LinkButton, LoadingBlock, PageHeader, Panel } from "@/components/rw/ui";
import { api, urls } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import type { BattleSection, Battlecard } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { cn } from "@/lib/utils";

const SECTIONS: [BattleSection, string][] = [["targets", "Who they target"], ["strengths", "Strengths"], ["weaknesses", "Weaknesses"], ["pricing", "Pricing"], ["recent_moves", "Recent moves"], ["how_to_win", "How to win"]];

function Card({ card, onSaved, onRebuild, building }: { card: Battlecard; onSaved: (c: Battlecard) => void; onRebuild: () => void; building: boolean }) {
  const { toast } = useApp();
  const [edit, setEdit] = useState(false);
  const [draft, setDraft] = useState(card.content.sections);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    const clean = Object.fromEntries(Object.entries(draft).map(([k, ls]) => [k, ls.filter((l) => l.text.trim().length >= 3)])) as typeof draft;
    setBusy(true);
    const r = await api.saveBattlecard(card.id, clean);
    setBusy(false);
    if (r.ok) { onSaved(r.data); setEdit(false); toast("Battlecard saved. Citations kept on every line."); } else toast(r.error, "error");
  };
  const ev = card.content.evidence;
  return (
    <div>
      {card.staleness?.stale ? (
        <div role="alert" className="mb-4 flex flex-wrap items-center gap-3 rounded-lg border border-evidence/60 bg-evidence/10 px-4 py-3 text-sm">
          <span className="min-w-0 flex-1"><strong>Outdated.</strong> Do not use this card as current. {card.staleness.refs.length ? `It cites evidence that is no longer current: ${card.staleness.refs.map((r) => `${r} (${card.staleness!.reasons[r]})`).join("; ")}. ` : ""}{card.staleness.newer_evidence?.length ? `${card.staleness.newer_evidence.length} page capture(s) were taken after it was built (${[...new Set(card.staleness.newer_evidence.map((e) => e.kind))].join(", ")}), so claims such as pricing may be wrong.` : ""} The PDF export carries this warning too.</span>
          <Button size="sm" variant="primary" busy={building} onClick={onRebuild}><RefreshCw /> Rebuild now</Button>
        </div>
      ) : null}
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <span className="label-code">{card.source}{card.model_id ? ` · ${card.model_id}` : ""} · built {fmtDate(card.created_at)}{card.edited && card.updated_at ? ` · edited ${fmtDate(card.updated_at)}` : ""}</span>
        {card.edited ? <Badge tone="evidence">edited by a human</Badge> : null}
        <span className="ml-auto flex gap-2">
          {edit ? (
            <><Button onClick={() => { setDraft(card.content.sections); setEdit(false); }}><X /> Cancel</Button><Button variant="primary" busy={busy} onClick={save}><Save /> Save</Button></>
          ) : (
            <><Button onClick={() => setEdit(true)}><Pencil /> Edit</Button><LinkButton href={urls.battlecardExport(card.id, "pdf")} download><Download /> PDF</LinkButton></>
          )}
        </span>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        {SECTIONS.map(([k, label]) => (
          <section key={k} className={cn("rounded-lg border bg-surface p-4", k === "how_to_win" ? "border-signal/50 md:col-span-2" : "border-line")}>
            <h3 className={cn("mb-3 text-base", k === "how_to_win" && "text-signal")}>{label}{k === "how_to_win" ? <span className="label-code ml-2 text-evidence">AI interpretation</span> : null}</h3>
            {edit ? (
              <ul className="space-y-2">
                {draft[k].map((l, i) => (
                  <li key={i} className="flex items-start gap-2">
                    <label className="sr-only" htmlFor={`${k}-${i}`}>{label} line {i + 1}</label>
                    <textarea id={`${k}-${i}`} value={l.text} rows={2} onChange={(e) => setDraft((d) => ({ ...d, [k]: d[k].map((x, j) => (j === i ? { ...x, text: e.target.value } : x)) }))}
                      className="min-h-16 flex-1 rounded-md border border-line-strong bg-ground p-2 text-sm focus-visible:border-signal focus-visible:outline-none" />
                    <span className="mt-2 font-mono text-2xs text-ink-faint">{l.citations.join(" ")}</span>
                    <button type="button" aria-label={`Remove line ${i + 1}`} onClick={() => setDraft((d) => ({ ...d, [k]: d[k].filter((_, j) => j !== i) }))} className="mt-2 text-ink-faint hover:text-removed"><Trash2 className="size-4" /></button>
                  </li>
                ))}
                {!draft[k].length ? <li className="text-sm text-ink-faint">No lines.</li> : null}
              </ul>
            ) : card.content.sections[k].length ? (
              <div className="space-y-3">{card.content.sections[k].map((l, i) => <CitedText key={i} line={l} evidence={ev} />)}</div>
            ) : <p className="text-sm text-ink-faint">No cited evidence for this section, so it is left empty.</p>}
          </section>
        ))}
      </div>
      {edit ? <p className="mt-3 text-xs text-ink-muted">Edit wording or remove lines. Each line keeps its citations, so nothing becomes uncited.</p> : null}
    </div>
  );
}

function CardFor({ cid }: { cid: number }) {
  const { toast, epoch } = useApp();
  const r = useResource(() => api.battlecard(cid), [cid, epoch]);
  const [building, setBuilding] = useState(false);
  const build = async () => {
    setBuilding(true);
    const b = await api.buildBattlecard(cid);
    setBuilding(false);
    if (b.ok) { r.reload(); toast("Battlecard built from current evidence"); } else toast(b.error, "error");
  };
  if (r.state === "loading") return <LoadingBlock rows={4} />;
  if (r.state === "error") {
    if (r.status === 404) return <RealEmpty title="No battlecard yet" action={<Button variant="primary" busy={building} onClick={build}><RefreshCw /> Build battlecard</Button>}>Built from profile items, moves and external evidence. Every line must cite one, or it is dropped. Richer cards follow Run #2 or a Manual Snapshot, once moves exist.</RealEmpty>;
    return <ErrorState error={r.error} onRetry={r.reload} />;
  }
  return (
    <div>
      <Card key={r.data.id + (r.data.updated_at ?? "")} card={r.data} onSaved={() => r.reload()} onRebuild={build} building={building} />
      {r.data.staleness?.stale ? null : <div className="mt-4"><Button size="sm" variant="ghost" busy={building} onClick={build}><RefreshCw /> Rebuild from latest evidence</Button></div>}
    </div>
  );
}

export default function BattlecardsView() {
  const { companies, companiesLoaded } = useApp();
  const params = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const rivals = companies.filter((c) => !c.is_baseline);
  const cid = Number(params.get("company")) || rivals[0]?.id;
  useEffect(() => setFlag(BATTLECARDS_VISITED), []);
  return (
    <div>
      <PageHeader code="Understand · battlecards" title="Battlecards" lead="One page per competitor for sales: who they target, strengths, weaknesses, pricing, recent moves and how to win. Every line is cited, editable, and exports to PDF. Positioning compares them on features and price."
        actions={<LinkButton href="/positioning"><LayoutGrid /> Compare positioning</LinkButton>} />
      {!companiesLoaded ? <LoadingBlock rows={4} /> : !rivals.length ? <RealEmpty title="No competitors yet" action={<LinkButton href="/competitors" variant="primary">Add a competitor</LinkButton>}>Add competitors first, then build a battlecard for each. Its claims come from moves, which appear after Run #2 or a Manual Snapshot.</RealEmpty> : (
        <div className="grid gap-6 lg:grid-cols-[220px_minmax(0,1fr)]">
          <select aria-label="Competitor" value={cid} onChange={(e) => router.replace(`${path}?company=${e.target.value}`, { scroll: false })}
            className="h-10 w-full rounded-md border border-line-strong bg-surface px-3 text-sm lg:hidden">
            {rivals.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
          <Panel title="Competitors" bodyClass="p-1.5" className="hidden lg:block">
            <ul role="listbox" aria-label="Competitor">
              {rivals.map((c) => (
                <li key={c.id}>
                  <button type="button" role="option" aria-selected={c.id === cid} onClick={() => router.replace(`${path}?company=${c.id}`, { scroll: false })}
                    className={cn("w-full rounded-md px-3 py-2 text-left text-sm transition-colors", c.id === cid ? "bg-raised text-ink" : "text-ink-muted hover:bg-raised/60 hover:text-ink")}>{c.name}</button>
                </li>
              ))}
            </ul>
          </Panel>
          <div className="min-w-0">{cid ? <CardFor key={cid} cid={cid} /> : null}</div>
        </div>
      )}
    </div>
  );
}
