"use client";
// RivalWatch UI kit: buttons, panels, states, fields, tabs, dialog/drawer. Token-styled; motion follows DESIGN.md §6.
import Link from "next/link";
import { forwardRef, useEffect, useId, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { AlertTriangle, Info, Loader2, RotateCw, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { useSurface } from "@/components/motion/surface";
import CountUp from "@/components/react-bits/CountUp";
import type { Resource } from "@/lib/use-resource";

/* ---------------------------------------------------------------- buttons */
type BtnProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger"; size?: "sm" | "md"; busy?: boolean; kbd?: string;
};
export const Button = forwardRef<HTMLButtonElement, BtnProps>(function Button(
  { variant = "secondary", size = "md", busy, kbd, className, children, disabled, ...rest }, ref,
) {
  return (
    <button
      ref={ref}
      type={rest.type ?? "button"}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      className={cn(
        "rw-press inline-flex shrink-0 select-none items-center justify-center gap-2 whitespace-nowrap rounded-md font-medium",
        "transition-[background-color,border-color,color,transform] duration-[var(--duration-quick)] ease-[var(--ease-smooth-out)]",
        "disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0",
        size === "sm" ? "h-8 px-2.5 text-sm" : "h-9 px-3.5 text-sm",
        variant === "primary" && "bg-signal text-signal-ink hover:bg-[color-mix(in_oklab,var(--rw-signal),var(--rw-fg)_14%)]",
        variant === "secondary" && "border border-line-strong bg-surface text-ink hover:border-ink-faint hover:bg-raised",
        variant === "ghost" && "text-ink-muted hover:bg-raised hover:text-ink",
        variant === "danger" && "border border-removed/50 text-removed hover:bg-removed/10",
        className,
      )}
      {...rest}
    >
      {busy ? <Loader2 className="animate-spin" aria-hidden /> : null}
      {children}
      {kbd ? <kbd className="ml-0.5 font-mono text-2xs opacity-70">{kbd}</kbd> : null}
    </button>
  );
});

export function LinkButton({ href, children, variant = "secondary", className, download }: { href: string; children: ReactNode; variant?: "primary" | "secondary" | "ghost"; className?: string; download?: boolean }) {
  return (
    <a href={href} download={download || undefined}
      className={cn("rw-press inline-flex h-9 items-center gap-2 rounded-md px-3.5 text-sm font-medium transition-colors duration-[var(--duration-quick)] [&_svg]:size-4",
        variant === "primary" && "bg-signal text-signal-ink",
        variant === "secondary" && "border border-line-strong bg-surface hover:bg-raised",
        variant === "ghost" && "text-ink-muted hover:bg-raised hover:text-ink", className)}>
      {children}
    </a>
  );
}

export const Kbd = ({ children }: { children: ReactNode }) => (
  <kbd className="inline-flex h-5 min-w-5 shrink-0 items-center whitespace-nowrap justify-center rounded-sm border border-line-strong bg-surface px-1 font-mono text-2xs text-ink-muted">{children}</kbd>
);

/* ---------------------------------------------------------------- layout */
export function Crumb({ href, children }: { href: string; children: ReactNode }) {
  return <nav aria-label="Breadcrumb" className="mb-3 text-xs"><Link href={href} className="text-ink-muted hover:text-signal">← {children}</Link></nav>;
}

export function PageHeader({ code, title, lead, actions }: { code: string; title: ReactNode; lead?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="mb-6 flex flex-col gap-4 border-b border-line pb-5 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0">
        <p className="label-code">{code}</p>
        <h1 className="mt-1.5 break-normal text-2xl [overflow-wrap:normal] sm:text-3xl">{title}</h1>
        {lead ? <p className="mt-2 max-w-[68ch] text-sm text-ink-muted sm:text-base">{lead}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  );
}

export function Panel({ title, code, actions, children, className, bodyClass }: { title?: ReactNode; code?: string; actions?: ReactNode; children: ReactNode; className?: string; bodyClass?: string }) {
  return (
    <section className={cn("min-w-0 rounded-lg border border-line bg-surface", className)}>
      {title || actions ? (
        <header className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
          <div className="flex min-w-0 items-baseline gap-3">
            {code ? <span className="label-code text-signal">{code}</span> : null}
            {title ? <h2 className="truncate text-base">{title}</h2> : null}
          </div>
          {actions ? <div className="flex shrink-0 items-center gap-2">{actions}</div> : null}
        </header>
      ) : null}
      <div className={cn("p-4", bodyClass)}>{children}</div>
    </section>
  );
}

/** Small "i" button that explains a term. Opens on hover, focus or tap; Esc or blur closes it. Text is exposed via aria-describedby. */
export function InfoTip({ label, children }: { label: string; children: ReactNode }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  return (
    <span className="relative inline-flex align-middle" onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)}>
      <button type="button" aria-label={`What is ${label}?`} aria-expanded={open} aria-describedby={open ? id : undefined}
        onClick={() => setOpen((o) => !o)} onBlur={() => setOpen(false)} onKeyDown={(e) => { if (e.key === "Escape" && open) { e.stopPropagation(); setOpen(false); } }}
        className="rw-press inline-flex size-5 items-center justify-center rounded-full text-ink-faint hover:text-ink focus-visible:text-ink">
        <Info className="size-3.5" aria-hidden />
      </button>
      {open ? (
        <span id={id} role="tooltip" className="absolute left-1/2 top-full z-30 mt-1 w-64 -translate-x-1/2 rounded-md border border-line-strong bg-surface p-2.5 text-left font-sans text-xs font-normal normal-case leading-5 tracking-normal text-ink-muted shadow-[var(--rw-shadow)]">
          {children}
        </span>
      ) : null}
    </span>
  );
}

/** Stat tile. `count` animates a number up once (React Bits CountUp; static under reduced motion). `help` adds an InfoTip beside the label. */
export function Stat({ label, value, note, tone, count, decimals = 0, suffix, help }: { label: string; value: ReactNode; note?: ReactNode; tone?: "signal" | "evidence" | "removed"; count?: number; decimals?: number; suffix?: string; help?: ReactNode }) {
  return (
    <div className="min-w-0">
      <p className="label-code">{label}{help ? <> <InfoTip label={label}>{help}</InfoTip></> : null}</p>
      <p className={cn("mt-1 font-display text-2xl tnum", tone === "signal" && "text-signal", tone === "evidence" && "text-evidence", tone === "removed" && "text-removed")}>
        {count != null && Number.isFinite(count) ? <><CountUp to={count} from={count} decimals={decimals} duration={1.1} trigger="load" />{suffix}</> : value}
      </p>
      {note ? <p className="mt-0.5 text-xs text-ink-muted">{note}</p> : null}
    </div>
  );
}

export function Badge({ children, tone = "neutral", className }: { children: ReactNode; tone?: "neutral" | "signal" | "evidence" | "removed" | "reworded"; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-sm border px-1.5 py-px font-mono text-2xs uppercase tracking-[0.06em]",
      tone === "neutral" && "border-line-strong text-ink-muted",
      tone === "signal" && "border-signal/40 text-signal",
      tone === "evidence" && "border-evidence/40 text-evidence",
      tone === "removed" && "border-removed/40 text-removed",
      tone === "reworded" && "border-reworded/40 text-reworded", className)}>{children}</span>
  );
}

/* ---------------------------------------------------------------- states */
export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cn("rw-skeleton rounded-md bg-raised", className)} />;
}

export function LoadingBlock({ rows = 3, label = "Loading" }: { rows?: number; label?: string }) {
  return (
    <div role="status" aria-label={label} className="space-y-3">
      {Array.from({ length: rows }, (_, i) => <Skeleton key={i} className={cn("h-14", i % 2 && "h-10 w-4/5")} />)}
      <span className="sr-only">{label}…</span>
    </div>
  );
}

export function Empty({ title, children, action, icon }: { title: string; children?: ReactNode; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="ground-grid flex flex-col items-center justify-center rounded-lg border border-dashed border-line-strong px-6 py-12 text-center">
      {icon ?? <EmptyGlyph />}
      <p className="mt-4 font-display text-lg">{title}</p>
      {children ? <div className="mt-1.5 max-w-[52ch] text-sm text-ink-muted">{children}</div> : null}
      {action ? <div className="mt-5 flex flex-wrap justify-center gap-2">{action}</div> : null}
    </div>
  );
}

function EmptyGlyph() {
  return (
    <svg viewBox="0 0 48 48" className="size-12" aria-hidden>
      <circle cx="24" cy="24" r="21" fill="none" stroke="var(--rw-line-strong)" />
      <circle cx="24" cy="24" r="13" fill="none" stroke="var(--rw-line-strong)" />
      <circle cx="24" cy="24" r="5" fill="none" stroke="var(--rw-line-strong)" />
      <path d="M24 24 L39 9" stroke="var(--rw-signal)" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}

/** What to do next, inferred from the raw message. Returns null when nothing useful can be said (the raw message still shows). */
export function errorHint(error: string): string | null {
  if (/unreachable|failed to fetch/i.test(error)) return "The backend isn’t answering. Start it (start.cmd), then retry.";
  if (/GEMINI_API_KEY|api key/i.test(error)) return "Add GEMINI_API_KEY to the repo’s .env file and restart the backend.";
  if (/robots/i.test(error)) return "The site’s robots.txt disallows this page. RivalWatch reports it and never works around it.";
  if (/^404\b/.test(error)) return "That record no longer exists; it may have been deleted. Go back and pick another.";
  if (/^5\d\d\b/.test(error)) return "The backend reported an error. Its console has the details; retry once to rule out a hiccup.";
  return null;
}

export function ErrorState({ error, onRetry, title = "Couldn’t load this" }: { error: string; onRetry?: () => void; title?: string }) {
  const hint = errorHint(error);
  return (
    <div role="alert" className="flex flex-col items-start gap-3 rounded-lg border border-removed/40 bg-removed/5 p-4 sm:flex-row sm:items-center">
      <AlertTriangle className="size-5 shrink-0 text-removed" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="font-medium">{title}</p>
        <p className="mt-0.5 break-words text-sm text-ink-muted">{error}</p>
        {hint ? <p className="mt-1 text-sm text-ink">{hint}</p> : null}
      </div>
      {onRetry ? <Button size="sm" onClick={onRetry}><RotateCw /> Retry</Button> : null}
    </div>
  );
}

/** Render a Resource: loading → skeleton, error → ErrorState with retry, ok → children(data). */
export function Load<V>({ r, children, rows, empty }: { r: Resource<V>; children: (data: V) => ReactNode; rows?: number; empty?: (data: V) => ReactNode | null }) {
  if (r.state === "loading") return <LoadingBlock rows={rows} />;
  if (r.state === "error") return <ErrorState error={r.error} onRetry={r.reload} />;
  const e = empty?.(r.data);
  return <>{e ?? children(r.data)}</>;
}

/* ---------------------------------------------------------------- fields */
export function Field({ label, hint, children, id }: { label: string; hint?: ReactNode; children: (id: string) => ReactNode; id?: string }) {
  const auto = useId();
  const fid = id ?? auto;
  return (
    <div className="min-w-0">
      <label htmlFor={fid} className="mb-1.5 block text-sm font-medium">{label}</label>
      {children(fid)}
      {hint ? <p className="mt-1 text-xs text-ink-muted">{hint}</p> : null}
    </div>
  );
}

export const inputCls = "h-9 w-full rounded-md border border-line-strong bg-ground px-3 text-sm text-ink placeholder:text-ink-faint transition-colors focus-visible:border-signal focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-signal/30 aria-invalid:border-removed";

export function Toggle({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} disabled={disabled} onClick={() => onChange(!checked)}
      className={cn("relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition-colors duration-[var(--duration-fast)] disabled:opacity-50",
        checked ? "border-signal bg-signal" : "border-line-strong bg-raised")}>
      <span className={cn("absolute left-0.5 size-3.5 rounded-full transition-transform duration-[var(--duration-fast)] ease-[var(--ease-smooth-out)]",
        checked ? "translate-x-4 bg-signal-ink" : "bg-ink-faint")} />
    </button>
  );
}

/* ---------------------------------------------------------------- tabs (sliding indicator) */
export function Tabs<K extends string>({ tabs, value, onChange, label }: { tabs: { key: K; label: ReactNode; count?: number }[]; value: K; onChange: (k: K) => void; label: string }) {
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const [ind, setInd] = useState<{ x: number; w: number } | null>(null);
  useEffect(() => {
    const el = refs.current[value];
    if (!el) return;
    const measure = () => setInd({ x: el.offsetLeft, w: el.offsetWidth });
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [value]);
  const onKey = (e: React.KeyboardEvent) => {
    const i = tabs.findIndex((t) => t.key === value);
    const n = e.key === "ArrowRight" ? i + 1 : e.key === "ArrowLeft" ? i - 1 : null;
    if (n === null) return;
    e.preventDefault();
    const next = tabs[(n + tabs.length) % tabs.length].key;
    onChange(next);
    refs.current[next]?.focus();
  };
  return (
    <div role="tablist" aria-label={label} onKeyDown={onKey} className="relative -mb-px flex gap-1 overflow-x-auto border-b border-line [scrollbar-width:none]">
      {tabs.map((t) => (
        <button key={t.key} ref={(el) => { refs.current[t.key] = el; }} role="tab" type="button" aria-selected={t.key === value}
          tabIndex={t.key === value ? 0 : -1} onClick={() => onChange(t.key)}
          className={cn("flex h-10 shrink-0 items-center gap-2 px-3 text-sm transition-colors duration-[var(--duration-quick)]",
            t.key === value ? "text-ink" : "text-ink-muted hover:text-ink")}>
          {t.label}
          {t.count != null ? <span className="font-mono text-2xs text-ink-faint tnum">{t.count}</span> : null}
        </button>
      ))}
      {ind ? <span aria-hidden className="rw-tab-ind absolute bottom-0 left-0 h-0.5 bg-signal" style={{ width: ind.w, transform: `translateX(${ind.x}px)` }} /> : null}
    </div>
  );
}

/* ---------------------------------------------------------------- dialog + drawer (native <dialog>: focus trap, Esc, inert page) */
export function Dialog({ open, onClose, title, children, variant = "modal", footer, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; variant?: "modal" | "drawer"; footer?: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const phase = useSurface(ref, open, variant === "drawer" ? "--duration-medium" : "--modal-close-dur");
  return (
    <dialog ref={ref} onCancel={(e) => { e.preventDefault(); onClose(); }}
      onClick={(e) => { if (e.target === ref.current) onClose(); }}
      aria-label={title}
      className={cn("rw-dialog m-0 max-h-none max-w-none bg-transparent p-0 text-ink backdrop:bg-transparent", phase,
        variant === "drawer" ? "rw-drawer ml-auto h-dvh w-full sm:w-[min(560px,100vw)]" : cn("t-modal m-auto w-[calc(100vw-2rem)]", wide ? "max-w-3xl" : "max-w-lg"))}>
      <div className={cn("flex flex-col border border-line-strong bg-surface shadow-[var(--rw-shadow)]",
        variant === "drawer" ? "h-full border-y-0 border-r-0" : "max-h-[85dvh] rounded-2xl")}>
        <header className="flex items-center justify-between gap-4 border-b border-line px-5 py-4">
          <h2 className="text-lg">{title}</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="rw-press inline-flex size-8 items-center justify-center rounded-md text-ink-muted hover:bg-raised hover:text-ink"><X className="size-4" /></button>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
        {footer ? <footer className="flex flex-wrap justify-end gap-2 border-t border-line px-5 py-3">{footer}</footer> : null}
      </div>
    </dialog>
  );
}
