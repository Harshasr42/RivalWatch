"use client";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { ArrowUp, ShieldQuestion } from "lucide-react";
import { useApp } from "@/components/rw/app-context";
import { useEvidence } from "@/components/rw/evidence";
import { EvidenceClipping } from "@/components/rw/signals";
import { ASKED, RealEmpty, setFlag } from "@/components/rw/onboarding";
import { VerificationBadge } from "@/components/rw/sources";
import { Badge, Button, LinkButton, PageHeader, inputCls } from "@/components/rw/ui";
import { api } from "@/lib/api";
import { fmtDate, host } from "@/lib/format";
import type { AskAnswer } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { cn } from "@/lib/utils";

type Turn = { q: string; a?: AskAnswer; error?: string };

const CHIPS = [
  (n: string) => `What changed on ${n}’s pricing recently?`,
  (n: string) => `Is ${n} hiring, and for which teams?`,
  (n: string) => `How does ${n} position itself against us?`,
];

/** Inline citation labels like [Acme Pricing, 2026-11-30] rendered as chips; official = verified, otherwise 3rd-party. */
function AnswerText({ a }: { a: AskAnswer }) {
  const byLabel = new Map(a.citations.filter((c) => c.label).map((c) => [c.label!, c]));
  if (!byLabel.size) return <p className="leading-7">{a.answer}</p>;
  const re = new RegExp(`(${[...byLabel.keys()].map((l) => l.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "g");
  return (
    <p className="leading-7">
      {(a.answer ?? "").split(re).map((part, i) => {
        const c = byLabel.get(part);
        if (!c) return <span key={i}>{part}</span>;
        return (
          <a key={i} href={`#cite-${c.id}`} title={c.verification === "verified" ? "Verified on the official site" : "Third-party signal (downgraded)"}
            className={cn("mx-0.5 whitespace-nowrap rounded-sm border px-1 font-mono text-2xs", c.verification === "verified" ? "border-signal/40 text-signal" : "border-evidence/40 text-evidence")}>
            {part}{c.third_party ? " · 3rd-party" : ""}
          </a>
        );
      })}
    </p>
  );
}

function Answer({ a }: { a: AskAnswer }) {
  const show = useEvidence();
  const none = !a.grounded || a.insufficient_evidence || !a.citations.length;
  const thirdParty = a.evidence_level === "third_party_only";
  const rateLimit = a.model_error?.match(/Gemini rate limit reached\.(.*)/i)?.[1].trim();
  return (
    <div className="rw-arrive space-y-3">
      <div className={cn("rounded-lg border p-4", none ? "border-line-strong bg-surface" : thirdParty ? "border-evidence/40 bg-surface" : "border-signal/40 bg-surface")}>
        {none ? (
          <div className="text-sm">
            <p className="flex items-center gap-2"><ShieldQuestion className="size-4 text-evidence" aria-hidden /> {a.answer || "I don’t have evidence for that."}</p>
            {a.model_error?.includes("rate limit") ? <p role="status" className="mt-2 text-ink-muted">Gemini is temporarily rate-limited.{rateLimit ? ` ${rateLimit}` : " Try again shortly."} The stored evidence below is still available.</p> : null}
            {a.answer === null && a.citations.length ? <p className="mt-1 text-ink-muted">No written answer. The closest stored evidence is below; nothing beyond it is claimed.</p>
              : a.retrieval === "none" ? null  // small talk: nothing was searched, so nothing is "insufficient"
              : <p className="mt-1 text-ink-muted">Insufficient evidence: no stored snapshot, change or matched external item supports an answer, so RivalWatch does not speculate.</p>}
          </div>
        ) : <AnswerText a={a} />}
        {a.caveat ? <p className="mt-2 flex items-center gap-1.5 text-xs text-evidence"><VerificationBadge status="downgraded" compact /> {a.caveat}</p> : null}
        <p className="mt-2 font-mono text-2xs text-ink-faint">{a.retrieval} retrieval{a.retrieval_note ? ` (${a.retrieval_note})` : ""}{a.model_id ? ` · ${a.model_id}` : ""} · {a.citations.length} citation(s)</p>
      </div>
      {a.citations.length ? (
        <ol className="grid gap-2 md:grid-cols-2">
          {a.citations.map((c) => (
            <li key={c.id} id={`cite-${c.id}`}>
              <div className="mb-1 flex flex-wrap items-center gap-2">
                <span className="font-mono text-2xs">{c.label ?? c.id}</span>
                <VerificationBadge status={c.verification} />
              </div>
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
  const { companies, epoch, workspace } = useApp();
  const rivals = companies.filter((c) => !c.is_baseline);
  const ex = useResource(() => api.askExamples(), [epoch]);
  const [q, setQ] = useState("");
  const params = useSearchParams(); // deep link from Ctrl+K, the top bar or a competitor: /ask?q=…&company=…
  const [company, setCompany] = useState<number | "">(() => Number(params.get("company")) || "");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [turns]);

  const ask = async (question: string, scope: number | "" = company) => {
    const text = question.trim();
    if (text.length < 3 || busy) return;
    setTurns((t) => [...t, { q: text }]);
    setQ("");
    setBusy(true);
    const r = await api.ask(text, scope === "" ? undefined : scope);
    setBusy(false);
    if (r.ok) setFlag(ASKED);
    setTurns((t) => t.map((x, i) => (i === t.length - 1 ? (r.ok ? { ...x, a: r.data } : { ...x, error: r.error }) : x)));
  };

  const asked = useRef<string | null>(null); // a deep-linked question is asked once on arrival
  useEffect(() => {
    const pq = params.get("q") ?? "";
    if (pq.trim().length < 3 || asked.current === pq) return;
    asked.current = pq;
    void ask(pq, Number(params.get("company")) || "");
  }, [params]); // eslint-disable-line react-hooks/exhaustive-deps -- ask is recreated each render; run per URL only

  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader code="Act · ask" title="Ask RivalWatch" lead="Answers come only from stored evidence: snapshots, detected changes and external items, cited inline like [Company Pricing, date]. Official-site evidence is marked verified; news and social signals are marked third-party. If nothing supports an answer, it says so." />
      {!turns.length && workspace?.active === "real" && !companies.length ? (
        <div className="mb-6">
          <RealEmpty title="Nothing to ask about yet" action={<LinkButton href="/competitors" variant="primary">Add a competitor</LinkButton>}>
            Ask answers only from stored evidence. Add a competitor and run it; Run #2 or a Manual Snapshot adds the changes and moves you can query.
          </RealEmpty>
        </div>
      ) : !turns.length ? (
        <div className="mb-6">
          <p className="label-code mb-2">Try</p>
          <div className="flex flex-wrap gap-2">
            {(rivals.length ? CHIPS.map((f, i) => f(rivals[i % rivals.length].name)) : ex.state === "ok" ? ex.data.map((e) => e.question) : ["How much does our closest competitor charge now?", "Who is hiring engineers?", "What changed on pricing pages this month?"]).map((x) => (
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
