"use client";
import { useEffect, useRef, useState } from "react";
import { ArrowUp, ShieldQuestion } from "lucide-react";
import { useApp } from "@/components/rw/app-context";
import { useEvidence } from "@/components/rw/evidence";
import { EvidenceClipping } from "@/components/rw/signals";
import { Badge, Button, PageHeader, inputCls } from "@/components/rw/ui";
import { api } from "@/lib/api";
import { fmtDate, host } from "@/lib/format";
import type { AskAnswer } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { cn } from "@/lib/utils";

type Turn = { q: string; a?: AskAnswer; error?: string };

function Answer({ a }: { a: AskAnswer }) {
  const show = useEvidence();
  const none = !a.grounded || a.insufficient_evidence || !a.citations.length;
  return (
    <div className="rw-arrive space-y-3">
      <div className={cn("rounded-lg border p-4", none ? "border-line-strong bg-surface" : "border-signal/40 bg-surface")}>
        {none ? <p className="flex items-center gap-2 text-sm"><ShieldQuestion className="size-4 text-evidence" aria-hidden /> {a.answer || "I don’t have evidence for that."}</p> : <p className="leading-7">{a.answer}</p>}
        <p className="mt-2 font-mono text-2xs text-ink-faint">{a.retrieval} retrieval{a.retrieval_note ? ` (${a.retrieval_note})` : ""}{a.model_id ? ` · ${a.model_id}` : ""} · {a.citations.length} citation(s)</p>
      </div>
      {a.citations.length ? (
        <ol className="grid gap-2 md:grid-cols-2">
          {a.citations.map((c) => (
            <li key={c.id}>
              <EvidenceClipping excerpt={c.text} url={`${c.id} · ${c.url ? host(c.url) : c.source_type}`} fetchedAt={`${fmtDate(c.date)} · ${c.source_type}`} />
              {c.source_type === "snapshot" ? <button type="button" onClick={() => show({ snapshotId: c.source_id, title: `${c.id} in the page` })} className="mt-1 text-xs text-signal hover:underline">Open the snapshot →</button> : null}
            </li>
          ))}
        </ol>
      ) : null}
    </div>
  );
}

export default function AskView() {
  const { companies, epoch } = useApp();
  const ex = useResource(() => api.askExamples(), [epoch]);
  const [q, setQ] = useState("");
  const [company, setCompany] = useState<number | "">("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [turns]);

  const ask = async (question: string) => {
    const text = question.trim();
    if (text.length < 3 || busy) return;
    setTurns((t) => [...t, { q: text }]);
    setQ("");
    setBusy(true);
    const r = await api.ask(text, company === "" ? undefined : company);
    setBusy(false);
    setTurns((t) => t.map((x, i) => (i === t.length - 1 ? (r.ok ? { ...x, a: r.data } : { ...x, error: r.error }) : x)));
  };

  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader code="Understand · ask" title="Ask RivalWatch" lead="Answers come only from stored evidence: snapshots, changes, moves and external items, each cited with source, excerpt and date. If nothing supports an answer, it says so." />
      {!turns.length ? (
        <div className="mb-6">
          <p className="label-code mb-2">Try</p>
          <div className="flex flex-wrap gap-2">
            {(ex.state === "ok" ? ex.data.map((e) => e.question) : ["How much does our closest competitor charge now?", "Who is hiring engineers?", "What changed on pricing pages this month?"]).map((x) => (
              <button key={x} type="button" onClick={() => ask(x)} className="rw-press rounded-full border border-line-strong px-3 py-1.5 text-left text-sm text-ink-muted transition-colors hover:border-signal hover:text-ink">{x}</button>
            ))}
          </div>
        </div>
      ) : null}
      <div className="space-y-6" aria-live="polite">
        {turns.map((t, i) => (
          <div key={i} className="space-y-3">
            <p className="ml-auto w-fit max-w-[80%] rounded-lg bg-raised px-4 py-2.5 text-sm">{t.q}</p>
            {t.a ? <Answer a={t.a} /> : t.error ? <p role="alert" className="text-sm text-removed">{t.error}</p> : (
              <p className="rw-thinking font-mono text-xs text-ink-muted">Retrieving evidence<span aria-hidden>…</span></p>
            )}
          </div>
        ))}
        <div ref={end} />
      </div>
      <form onSubmit={(e) => { e.preventDefault(); ask(q); }} className="sticky bottom-4 mt-6 flex gap-2 rounded-xl border border-line-strong bg-surface p-2 shadow-[var(--rw-shadow)]">
        <label className="sr-only" htmlFor="ask-company">Scope</label>
        <select id="ask-company" value={company} onChange={(e) => setCompany(e.target.value ? Number(e.target.value) : "")} className={cn(inputCls, "w-36 shrink-0 border-0 bg-raised")}>
          <option value="">All companies</option>
          {companies.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
        <label className="sr-only" htmlFor="ask-q">Question</label>
        <input id="ask-q" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask about competitors…" maxLength={500} className="min-w-0 flex-1 bg-transparent px-2 text-sm outline-none placeholder:text-ink-faint" />
        <Button type="submit" variant="primary" busy={busy} disabled={q.trim().length < 3} aria-label="Ask"><ArrowUp /></Button>
      </form>
      <p className="mt-2 text-center text-2xs text-ink-faint"><Badge>evidence-only</Badge> RivalWatch never answers from the model’s general knowledge.</p>
    </div>
  );
}
