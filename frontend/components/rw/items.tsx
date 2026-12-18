"use client";
// Domain items: strategic moves and website changes, each with evidence and confirm/reject.
import Link from "next/link";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Check, FileText, ScanSearch, X } from "lucide-react";
import { fieldLabel, fmtDate, host, moveLabel } from "@/lib/format";
import type { Change, Move, MoveEvidence } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useApp } from "./app-context";
import { useEvidence } from "./evidence";
import { MoveBriefPanel } from "./move-brief";
import { ChangeTag, Confidence, EvidenceClipping, Linkified, PriceDelta, SignalStrength } from "./signals";
import { LaneBadge, SeverityBadge, VerificationBadge } from "./sources";
import { Badge, Button, InfoTip } from "./ui";

const STATUS_TONE = { confirmed: "signal", rejected: "removed", pending: "evidence", auto: "neutral" } as const;

/** transitions-dev success check: plays once when a review lands (path length ≈12.75 → dasharray 14). */
function SuccessCheck({ tone }: { tone: "signal" | "removed" }) {
  return (
    <span className="t-success-check" data-state="in" aria-hidden>
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
        {tone === "signal"
          ? <path d="M4 8.5 L7 11.5 L12.5 5" stroke="var(--rw-signal)" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" style={{ strokeDasharray: 14, strokeDashoffset: 14 }} />
          : <path d="M5 5 L11 11 M11 5 L5 11" stroke="var(--rw-removed)" strokeWidth="1.8" strokeLinecap="round" style={{ strokeDasharray: 18, strokeDashoffset: 18 }} />}
      </svg>
    </span>
  );
}

export function StatusBadge({ status, fresh }: { status: string; fresh?: boolean }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      {fresh && (status === "confirmed" || status === "rejected") ? <SuccessCheck key={status} tone={status === "confirmed" ? "signal" : "removed"} /> : null}
      <Badge tone={STATUS_TONE[status as keyof typeof STATUS_TONE] ?? "neutral"}>{status}</Badge>
    </span>
  );
}

type ReviewProps = { onReview?: (action: "confirm" | "reject") => void; busy?: boolean; focused?: boolean; fresh?: boolean };

// move.source comes from moves.py: "llm+gate" = model-written summary, "rules" = template summary.
const INTERPRETATION: Record<string, string> = { "llm+gate": "AI interpretation", rules: "Rule-based summary" };
const REVIEW_NOTE: Record<Move["review_status"], string> = { pending: "not reviewed by you yet", confirmed: "confirmed by you", rejected: "rejected by you" };

/** One change as two labelled sides: the page text before the change and the text after it. A missing side says why. */
function ChangeSides({ ev }: { ev: MoveEvidence }) {
  const before = ev.before?.trim() || null;
  const after = ev.after?.trim() || null;
  const added = ev.change_type === "Added";
  const removed = ev.change_type === "Removed";
  const side = "min-w-0 px-4 pb-3 font-mono text-[0.8125rem] leading-6";
  return (
    <figure className="rw-clipping min-w-0 rounded-sm border border-line bg-surface pt-3 shadow-[var(--rw-shadow)]">
      <figcaption className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 pb-2 label-code normal-case tracking-normal">
        <span className="font-medium text-ink">Change C{ev.ref_id}</span>
        <span>{ev.change_type}</span>
        <span>{fieldLabel(ev.field ?? "")}</span>
      </figcaption>
      <div className="grid gap-px bg-line sm:grid-cols-2">
        <div className="bg-surface">
          <p className="px-4 pb-1 label-code">Before</p>
          <blockquote className={cn(side, "text-ink-muted")}>
            {before != null ? <Linkified text={before} /> : added ? "Not on the page before this change." : "No text recorded before this change."}
          </blockquote>
        </div>
        <div className="bg-surface">
          <p className="px-4 pb-1 label-code">After</p>
          <blockquote className={cn(side, after ? "text-ink" : "text-ink-muted")}>
            {after != null ? <Linkified text={after} /> : removed ? "Removed: no text on the page after this change." : "No text recorded after this change."}
          </blockquote>
        </div>
      </div>
      <figcaption className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t border-dashed border-line px-4 py-2 label-code normal-case tracking-normal">
        {ev.url ? <a href={ev.url} target="_blank" rel="noreferrer" title={ev.url} className="truncate hover:text-ink hover:underline">{host(ev.url)}</a> : <span>{ev.kind}</span>}
        <span>{fmtDate(ev.ts)} · rel {ev.reliability.toFixed(2)}</span>
      </figcaption>
    </figure>
  );
}

export function MoveCard({ move, onReview, busy, focused, compact, fresh }: { move: Move; compact?: boolean } & ReviewProps) {
  const { companyName } = useApp();
  const pending = move.review_status === "pending";
  const [brief, setBrief] = useState(false);
  return (
    <article data-focused={focused || undefined}
      className={cn("rw-item rounded-lg border bg-surface p-4 transition-[border-color,box-shadow] duration-[var(--duration-quick)]",
        focused ? "border-signal shadow-[0_0_0_1px_var(--rw-signal)]" : "border-line")}>
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <SignalStrength level={move.significance} ping={pending && move.significance === "high"} />
        <span className="label-code">{moveLabel(move.type)} · {move.significance}</span>
        <Link href={`/competitors/${move.company_id}`} className="text-sm font-medium hover:text-signal">{companyName(move.company_id)}</Link>
        <span className="ml-auto flex items-center gap-2">
          <StatusBadge status={move.review_status} fresh={fresh} />
          <time className="label-code">{fmtDate(move.occurred_at)}</time>
        </span>
      </header>
      <p className="mt-2.5 label-code">
        <span className={move.source === "rules" ? "text-ink-muted" : "text-evidence"}>{INTERPRETATION[move.source] ?? "Interpretation"}</span> · {REVIEW_NOTE[move.review_status]}
      </p>
      <p className={cn("mt-1 font-display", compact ? "text-base" : "text-lg leading-snug")}>{move.so_what}</p>
      <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-ink-muted">
        <Confidence value={move.confidence} />
        {!compact ? <InfoTip label="confidence">A heuristic score, not a calibrated probability. Low scores (red) deserve a closer look at the evidence before you confirm.</InfoTip> : null}
        <span className="font-mono">gate {move.gate_passed ? "passed" : "held"} · {move.gate.supporting.join(", ") || "—"}</span>
        <VerificationBadge status={move.gate.evidence_gate} />
        {pending ? <span className="text-evidence">awaiting human review</span> : null}
      </div>
      {move.gate.evidence_gate === "downgraded" && !compact ? (
        <p className="mt-1.5 text-xs text-evidence">Downgraded: {move.gate.evidence_gate_reasons?.join("; ") || "no official-site change cited"}. Treat as a third-party signal until confirmed.</p>
      ) : null}
      {!compact && move.evidence.length ? (() => {
        const seen = new Set<string>();
        const distinct = move.evidence.filter((e) => {
          const k = `${e.kind}|${e.ref_id}`;
          if (seen.has(k)) return false;
          seen.add(k);
          return true;
        });
        const merged = move.evidence.length - distinct.length;
        return (
        <>
          <p className="mt-3 label-code">Observed evidence · showing {Math.min(2, distinct.length)} of {distinct.length} distinct excerpt{distinct.length === 1 ? "" : "s"}{merged > 0 ? ` · ${merged} identical record${merged === 1 ? "" : "s"} merged` : ""}</p>
          <div className="mt-2 grid gap-2 md:grid-cols-2">
            {distinct.slice(0, 2).map((e) => e.kind === "change" && e.change_type ? (
              <ChangeSides key={e.id} ev={e} />
            ) : (
              <EvidenceClipping key={e.id} excerpt={e.excerpt} url={e.url ? host(e.url) : e.kind} href={e.url ?? undefined} fetchedAt={`${fmtDate(e.ts)} · rel ${e.reliability.toFixed(2)}`} />
            ))}
          </div>
        </>
        );
      })() : !compact ? <p className="mt-3 text-xs text-ink-muted">No stored evidence is attached to this move, so nothing observed supports it yet.</p> : null}
      {!compact && brief && move.gate_passed ? <MoveBriefPanel moveId={move.id} /> : null}
      {(onReview && pending) || (!compact && move.gate_passed) ? (
        <div className="mt-3 flex gap-2">
          {onReview && pending ? (
            <>
              <Button size="sm" variant="primary" busy={busy} onClick={() => onReview("confirm")} kbd="C"><Check /> Confirm</Button>
              <Button size="sm" onClick={() => onReview("reject")} disabled={busy} kbd="R"><X /> Reject</Button>
            </>
          ) : null}
          {!compact && move.gate_passed ? (
            <Button size="sm" variant="ghost" aria-expanded={brief} onClick={(e) => { e.stopPropagation(); setBrief((b) => !b); }}>
              <FileText /> {brief ? "Hide brief" : "Decision brief"}
            </Button>
          ) : null}
        </div>
      ) : null}
    </article>
  );
}

export function ChangeRow({ change, onReview, busy, focused, fresh, showCompany = true }: { change: Change; showCompany?: boolean } & ReviewProps) {
  const { companyName } = useApp();
  const show = useEvidence();
  const pending = change.review_status === "pending";
  const price = change.price_old != null && change.price_new != null;
  return (
    <article data-focused={focused || undefined}
      className={cn("rw-item rounded-lg border bg-surface p-4 transition-[border-color,box-shadow] duration-[var(--duration-quick)]",
        focused ? "border-signal shadow-[0_0_0_1px_var(--rw-signal)]" : "border-line")}>
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <ChangeTag type={change.change_type} />
        <span className="label-code">{fieldLabel(change.field)}{change.page_kind ? ` · ${change.page_kind} page` : ""}</span>
        {showCompany && change.company_id ? <Link href={`/competitors/${change.company_id}`} className="text-sm font-medium hover:text-signal">{companyName(change.company_id)}</Link> : null}
        <span className="ml-auto flex items-center gap-2">
          <SeverityBadge level={change.impact_severity} />
          {change.source_type && change.source_type !== "web_page" ? <LaneBadge type={change.source_type} /> : null}
          {change.priority === "low" ? <Badge tone="reworded">low priority</Badge> : null}
          {change.low_confidence ? <Badge tone="removed">low confidence</Badge> : null}
          <StatusBadge status={change.review_status} fresh={fresh} />
        </span>
      </header>
      <p className="mt-2 font-display text-base">{change.item_key}</p>
      <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs text-ink-muted">
        {price ? <PriceDelta from={change.price_old!} to={change.price_new!} /> : null}
        {change.similarity != null ? <span className="font-mono">similarity {change.similarity.toFixed(3)}</span> : null}
        {change.confidence != null ? <Confidence value={change.confidence} /> : null}
        {change.detail ? <span>{change.detail}</span> : null}
        <span className="font-mono">{change.detection_mode}</span>
      </div>
      <div className="mt-3 grid gap-2 md:grid-cols-2">
        <div>
          <p className="label-code mb-1">Before · #{change.old_snapshot_id}</p>
          {(change.before_snippet ?? change.old_evidence) ? <EvidenceClipping excerpt={(change.before_snippet ?? change.old_evidence)!} url={host(change.url)} fetchedAt="previous snapshot" />
            : <p className="rounded-sm border border-dashed border-line px-3 py-2 text-xs text-ink-faint">Absent in the previous snapshot</p>}
        </div>
        <div>
          <p className="label-code mb-1">After · #{change.new_snapshot_id}</p>
          {(change.after_snippet ?? change.new_evidence) ? <EvidenceClipping excerpt={(change.after_snippet ?? change.new_evidence)!} url={host(change.url)} fetchedAt={fmtDate(change.created_at, true)} />
            : <p className="rounded-sm border border-dashed border-line px-3 py-2 text-xs text-ink-faint">Absent in the new snapshot</p>}
        </div>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        {onReview && pending ? (
          <>
            <Button size="sm" variant="primary" busy={busy} onClick={() => onReview("confirm")} kbd="C"><Check /> Confirm</Button>
            <Button size="sm" onClick={() => onReview("reject")} disabled={busy} kbd="R"><X /> Reject</Button>
          </>
        ) : null}
        <Button size="sm" variant="ghost" kbd="E"
          onClick={() => show({ snapshotId: change.new_evidence ? change.new_snapshot_id : change.old_snapshot_id, excerpt: change.new_evidence ?? change.old_evidence, title: `${fieldLabel(change.field)}: ${change.item_key}` })}>
          <ScanSearch /> Evidence in page
        </Button>
        <Link href={`/history/${change.page_id}?old=${change.old_snapshot_id}&new=${change.new_snapshot_id}`} className="inline-flex h-8 items-center px-2 text-sm text-ink-muted hover:text-ink">Open diff →</Link>
      </div>
    </article>
  );
}

/**
 * Review list keyboard: j/k move focus, c/r confirm/reject, u undo the last review, e opens evidence (via onEvidence).
 * `review` must return the updated item or an error string.
 */
export function useReviewList<T extends { id: number; review_status: string }>(opts: {
  items: T[]; review: (id: number, a: "confirm" | "reject") => Promise<string | null>; undo?: (id: number) => Promise<string | null>; onEvidence?: (item: T) => void;
}) {
  const { toast } = useApp();
  const [focus, setFocus] = useState(0);
  const [busy, setBusy] = useState<number | null>(null);
  const [fresh, setFresh] = useState<number | null>(null);
  const last = useRef<number | null>(null);
  const o = useRef(opts);
  useLayoutEffect(() => { o.current = opts; });

  const doUndo = useCallback(async (id: number) => {
    if (!o.current.undo) return;
    const err = await o.current.undo(id);
    toast(err ?? "Review undone", err ? "error" : "ok");
  }, [toast]);

  const act = useCallback(async (id: number, a: "confirm" | "reject") => {
    setBusy(id);
    const err = await o.current.review(id, a);
    setBusy(null);
    if (err) { toast(err, "error"); return; }
    last.current = id;
    setFresh(id);
    toast(a === "confirm" ? "Confirmed" : "Rejected", "ok", o.current.undo ? { label: "Undo", run: () => doUndo(id) } : undefined);
  }, [toast, doUndo]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName) || e.ctrlKey || e.metaKey || e.altKey || document.querySelector("dialog[open]")) return;
      const items = o.current.items;
      if (!items.length) return;
      const cur = items[Math.min(focus, items.length - 1)];
      if (e.key === "j") setFocus((f) => Math.min(f + 1, items.length - 1));
      else if (e.key === "k") setFocus((f) => Math.max(f - 1, 0));
      else if (e.key === "c" && cur.review_status === "pending") act(cur.id, "confirm");
      else if (e.key === "r" && cur.review_status === "pending") act(cur.id, "reject");
      else if (e.key === "u" && last.current != null) doUndo(last.current);
      else if (e.key === "e") o.current.onEvidence?.(cur);
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [focus, act, doUndo]);

  useEffect(() => {
    document.querySelector<HTMLElement>(".rw-item[data-focused]")?.scrollIntoView({ block: "nearest" });
  }, [focus]);

  return { focus: Math.min(focus, Math.max(0, opts.items.length - 1)), setFocus, busy, act, fresh };
}
