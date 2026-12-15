// RivalWatch signature primitives: signal strength, change tags, confidence, price delta, evidence clipping, radar.
import { cn } from "@/lib/utils";
import { host } from "@/lib/format";

export type Significance = "low" | "medium" | "high";
const LEVEL: Record<Significance, number> = { low: 1, medium: 2, high: 3 };

/** Significance as signal strength: 4 bars, 1–3 lit (the 4th lights only when `ping`, i.e. new and unreviewed). */
export function SignalStrength({ level, ping = false, className }: { level: Significance; ping?: boolean; className?: string }) {
  const n = LEVEL[level] + (ping ? 1 : 0);
  return (
    <span className={cn("inline-flex items-end gap-[2px] h-3.5", className)} role="img" aria-label={`Significance ${level}${ping ? ", new" : ""}`}>
      {[0, 1, 2, 3].map((i) => (
        <span
          key={i}
          className={cn("w-[3px] rounded-[1px]", i < n ? (level === "high" ? "bg-evidence" : "bg-signal") : "bg-line-strong")}
          style={{ height: `${(i + 1) * 25}%` }}
        />
      ))}
    </span>
  );
}

export type ChangeType = "added" | "removed" | "modified" | "reworded" | "no_meaningful_change";
const CHANGE: Record<ChangeType, { label: string; glyph: string; cls: string }> = {
  added: { label: "Added", glyph: "+", cls: "text-added border-added/40" },
  removed: { label: "Removed", glyph: "−", cls: "text-removed border-removed/40" },
  modified: { label: "Modified", glyph: "Δ", cls: "text-modified border-modified/40" },
  reworded: { label: "Reworded", glyph: "≈", cls: "text-reworded border-reworded/40" },
  no_meaningful_change: { label: "No meaningful change", glyph: "=", cls: "text-ink-faint border-line-strong" },
};

const API_TYPE: Record<string, ChangeType> = {
  Added: "added", Removed: "removed", Modified: "modified", Reworded: "reworded", "No meaningful change": "no_meaningful_change",
};

export function ChangeTag({ type, className }: { type: ChangeType | string; className?: string }) {
  const c = CHANGE[(API_TYPE[type] ?? type) as ChangeType] ?? CHANGE.modified;
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-sm border px-1.5 py-px font-mono text-2xs uppercase tracking-[0.06em]", c.cls, className)}>
      <span aria-hidden className="font-semibold">{c.glyph}</span>
      {c.label}
    </span>
  );
}

/** Confidence 0–1 as a thin gauge; below threshold → flagged. */
export function Confidence({ value, threshold = 0.6, className }: { value: number; threshold?: number; className?: string }) {
  const low = value < threshold;
  return (
    <span className={cn("inline-flex items-center gap-2", className)} title={low ? "Low confidence: check the evidence" : undefined}>
      <span className="relative h-1 w-14 overflow-hidden rounded-full bg-line" aria-hidden>
        <span className={cn("absolute inset-y-0 left-0 rounded-full", low ? "bg-removed" : "bg-signal")} style={{ width: `${Math.round(value * 100)}%` }} />
      </span>
      <span className={cn("font-mono text-xs tnum", low ? "text-removed" : "text-ink-muted")}>
        {value.toFixed(2)}
        <span className="sr-only"> confidence{low ? ", low" : ""}</span>
      </span>
    </span>
  );
}

export function PriceDelta({ from, to, currency = "$", period }: { from: number; to: number; currency?: string; period?: string }) {
  const pct = from === 0 ? null : ((to - from) / from) * 100;
  const up = to > from;
  return (
    <span className="inline-flex items-baseline gap-1.5 font-mono text-sm tnum">
      <s className="text-ink-faint decoration-1">{currency}{from}</s>
      <span aria-hidden className="text-ink-faint">→</span>
      <span className="text-ink">{currency}{to}{period ? <span className="text-ink-muted">/{period}</span> : null}</span>
      {pct !== null && (
        <span className={cn("text-xs", up ? "text-removed" : "text-added")}>
          {up ? "▲" : "▼"} {Math.abs(pct).toFixed(1)}%
        </span>
      )}
    </span>
  );
}

/** Evidence as a dossier clipping: torn top edge, source code line, highlighted excerpt in mono. */
/** Text with raw URLs (e.g. 400-character Google News links) shown as short "domain ↗" links instead of an unbroken wall. */
export function Linkified({ text }: { text: string }) {
  return <>{text.split(/(https?:\/\/\S+)/g).map((part, i) => /^https?:\/\//.test(part)
    ? <a key={i} href={part} target="_blank" rel="noreferrer" title={part} className="underline decoration-dotted hover:text-ink">{host(part)} ↗</a>
    : part)}</>;
}

export function EvidenceClipping({
  before, excerpt, after, url, href, fetchedAt, className,
}: { before?: string; excerpt: string; after?: string; url: string; href?: string; fetchedAt: string; className?: string }) {
  return (
    <figure className={cn("rw-clipping relative min-w-0 rounded-sm border border-line bg-surface pt-3 shadow-[var(--rw-shadow)]", className)}>
      <blockquote className="px-4 pb-3 font-mono text-[0.8125rem] leading-6 text-ink-muted">
        {before ? <span>…{before} </span> : null}
        <mark><Linkified text={excerpt} /></mark>
        {after ? <span> {after}…</span> : null}
      </blockquote>
      <figcaption className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t border-dashed border-line px-4 py-2">
        <span className="label-code truncate normal-case tracking-normal">
          {href ? <a href={href} target="_blank" rel="noreferrer" title={href} className="hover:text-ink hover:underline">{url}</a> : url}
        </span>
        <time className="label-code">{fetchedAt}</time>
      </figcaption>
    </figure>
  );
}

/** Radar sweep with optional pings (positions in polar: angle deg, radius 0–1). Decorative; motion off under reduced-motion. */
export function Radar({ pings = [], size = 160, className }: { pings?: { a: number; r: number; hot?: boolean }[]; size?: number; className?: string }) {
  return (
    <div className={cn("relative", className)} style={{ width: size, height: size }} aria-hidden>
      <svg viewBox="0 0 100 100" className="absolute inset-0 size-full">
        {[48, 34, 20].map((r) => (
          <circle key={r} cx="50" cy="50" r={r} fill="none" stroke="var(--rw-line-strong)" strokeWidth=".5" />
        ))}
        <path d="M50 2 V98 M2 50 H98" stroke="var(--rw-line)" strokeWidth=".5" />
      </svg>
      <div className="absolute inset-0 animate-sweep rounded-full"
        style={{ background: "conic-gradient(from 0deg, transparent 0deg, transparent 300deg, var(--rw-signal-wash) 330deg, rgb(159 199 184 / 0.35) 360deg)" }} />
      {pings.map((p, i) => {
        const x = 50 + Math.sin((p.a * Math.PI) / 180) * p.r * 46;
        const y = 50 - Math.cos((p.a * Math.PI) / 180) * p.r * 46;
        return (
          <span key={i} className="absolute" style={{ left: `${x}%`, top: `${y}%` }}>
            <span className={cn("absolute -left-1 -top-1 size-2 rounded-full", p.hot ? "bg-evidence" : "bg-signal")} />
            {p.hot && <span className="absolute -left-1 -top-1 size-2 rounded-full bg-evidence animate-[rw-ping_1.6s_var(--ease-smooth-out)_infinite]" />}
          </span>
        );
      })}
    </div>
  );
}

/** Coverage meter: which external sources answered (Company 360). */
export function Coverage({ sources }: { sources: { name: string; state: "ok" | "empty" | "unavailable" }[] }) {
  const ok = sources.filter((s) => s.state !== "unavailable").length; // same rule as the per-source "ok" status; "empty" = checked, nothing found
  return (
    <div className="flex items-center gap-3">
      <div className="flex gap-[3px]" role="img" aria-label={`${ok} of ${sources.length} sources checked`}>
        {sources.map((s) => (
          <span key={s.name} title={`${s.name}: ${s.state}`}
            className={cn("h-4 w-1.5 rounded-[1px]", s.state === "ok" ? "bg-signal" : s.state === "empty" ? "bg-line-strong" : "bg-removed/60")} />
        ))}
      </div>
      <span className="font-mono text-xs tnum text-ink-muted">{ok}/{sources.length} sources checked</span>
    </div>
  );
}
