"use client";
// Evidence viewer (feature 8): the exact excerpt highlighted inside the cleaned page text, with URL + timestamp.
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { ExternalLink, FileJson } from "lucide-react";
import { api, urls } from "@/lib/api";
import { fmtDate, host } from "@/lib/format";
import type { CitedLine, EvidenceDoc, EvidenceRef } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { cn } from "@/lib/utils";
import { EvidenceClipping } from "./signals";
import { VerificationBadge } from "./sources";
import { Dialog, Load, LinkButton } from "./ui";

type Target = { snapshotId: number; excerpt?: string | null; title?: string };
const EvCtx = createContext<(t: Target) => void>(() => {});
export const useEvidence = () => useContext(EvCtx);

export function EvidenceProvider({ children }: { children: ReactNode }) {
  const [target, setTarget] = useState<Target | null>(null);
  const [open, setOpen] = useState(false);
  const show = useCallback((t: Target) => { setTarget(t); setOpen(true); }, []);
  return (
    <EvCtx.Provider value={show}>
      {children}
      <Dialog open={open} onClose={() => setOpen(false)} title={target?.title ?? "Evidence in the page"} variant="drawer">
        {target ? <EvidenceBody target={target} /> : null}
      </Dialog>
    </EvCtx.Provider>
  );
}

function EvidenceBody({ target }: { target: Target }) {
  const r = useResource(() => api.evidence(target.snapshotId, target.excerpt ?? undefined), [target.snapshotId, target.excerpt]);
  return <Load r={r} rows={6}>{(doc) => <Highlighted doc={doc} excerpt={target.excerpt ?? null} />}</Load>;
}

function Highlighted({ doc, excerpt }: { doc: EvidenceDoc; excerpt: string | null }) {
  const first = useRef<HTMLElement>(null);
  const spans = (excerpt ? doc.items.find((i) => i.excerpt === excerpt) ?? doc.items[0] : null)?.spans
    ?? doc.items.flatMap((i) => i.spans);
  const sorted = [...(spans ?? [])].sort((a, b) => a[0] - b[0]);
  useEffect(() => { first.current?.scrollIntoView({ block: "center" }); }, [doc]);
  const parts: ReactNode[] = [];
  let at = 0;
  sorted.forEach(([s, e], i) => {
    if (s < at) return;
    parts.push(doc.text.slice(at, s));
    parts.push(<mark key={i} ref={i === 0 ? first : undefined}>{doc.text.slice(s, e)}</mark>);
    at = e;
  });
  parts.push(doc.text.slice(at));
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-muted">
        <a href={doc.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono hover:text-ink">{host(doc.url)} <ExternalLink className="size-3" /></a>
        <time className="font-mono">{fmtDate(doc.fetched_at, true)}</time>
      </div>
      {excerpt ? (
        <p className={cn("rounded-md border px-3 py-2 text-sm", sorted.length ? "border-signal/40 text-ink" : "border-removed/40 text-removed")}>
          {sorted.length ? `Found ${sorted.length}× verbatim in the cleaned page text (snapshot #${doc.snapshot_id}).` : "This excerpt was not found verbatim in the stored page text, so treat the claim as unverified."}
        </p>
      ) : null}
      <pre className="whitespace-pre-wrap break-words rounded-md border border-line bg-ground p-4 font-mono text-[0.8125rem] leading-6 text-ink-muted">{parts}</pre>
      <LinkButton href={urls.exportSnapshot(doc.snapshot_id)} variant="ghost" download><FileJson /> Export snapshot JSON</LinkButton>
    </div>
  );
}

/** A line of cited text: each citation is a chip; click → the clipping, with "show in page" for snapshot evidence. */
export function CitedText({ line, evidence, className }: { line: CitedLine; evidence: Record<string, EvidenceRef>; className?: string }) {
  const [openRef, setOpenRef] = useState<string | null>(null);
  const ev = openRef ? evidence[openRef] : null;
  const show = useEvidence();
  return (
    <div className={className}>
      <p className="text-sm leading-6">
        {line.text}{" "}
        {line.verification ? <span className="mx-0.5 align-[1px]"><VerificationBadge status={line.verification} compact /></span> : null}
        {line.citations.map((c) => (
          <button key={c} type="button" onClick={() => setOpenRef(openRef === c ? null : c)} aria-expanded={openRef === c}
            aria-label={`Citation ${c}${evidence[c] ? `: ${evidence[c].text}` : " (missing)"}`}
            className={cn("rw-press mx-0.5 inline-flex h-5 items-center rounded-sm border px-1 align-[1px] font-mono text-2xs transition-colors",
              !evidence[c] ? "border-removed/50 text-removed" : openRef === c ? "border-evidence bg-evidence/15 text-evidence" : "border-line-strong text-ink-muted hover:border-evidence hover:text-evidence")}>
            {c}{evidence[c]?.kind === "external" ? <span className="ml-0.5 opacity-70">·3p</span> : null}
          </button>
        ))}
      </p>
      {ev ? (
        <div className="rw-arrive mt-2">
          <EvidenceClipping excerpt={ev.excerpt || ev.text} url={ev.url ? host(ev.url) : ev.source} fetchedAt={`${fmtDate(ev.ts)} · ${ev.source} · reliability ${ev.reliability.toFixed(2)}`} />
          {ev.kind === "profile" ? (
            <button type="button" onClick={() => show({ snapshotId: ev.ref_id, excerpt: ev.excerpt, title: ev.text })} className="mt-1.5 text-xs text-signal hover:underline">Show in the page text →</button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
