"use client";
// The paper's 4-layer architecture: each layer talks only to the adjacent one. Interactive: pick a layer → its modules + contract.
import { useState } from "react";
import { cn } from "@/lib/utils";

export const LAYERS = [
  {
    key: "acq", n: "01", name: "Acquisition", tech: "Playwright · BeautifulSoup",
    modules: ["collector.py: render public pages, robots.txt, timeout, polite per-host delay, clear user-agent, full-page screenshot", "discovery.py: sitemap + nav links, same origin", "cleaner.py: stable text + SHA-256", "external/: GDELT, Google News RSS, Wikidata, GitHub, HN, Reddit, Gemini grounding"],
    out: "RawPage | Err(kind, reason): a failure is never treated as empty",
  },
  {
    key: "data", n: "02", name: "Data", tech: "SQLite · SQLAlchemy",
    modules: ["snapshots: url, time, text, hash, profile, confidence, model id, prompt/schema version, screenshot", "changes + reviews (append-only, undo)", "runs + run_events (the live log)", "evidence index (embeddings for Ask)"],
    out: "Snapshot rows; the previous snapshot for comparison",
  },
  {
    key: "intel", n: "03", name: "Intelligence", tech: "Gemini · Pydantic · embeddings",
    modules: ["extractor.py: structured output, evidence on every item", "validator.py: rules R1–R5, retry with feedback", "confidence.py: evidence, match, retries, self-rating", "change_detector.py: rule diff + semantic layer", "moves · positioning · battlecards · briefing · ask"],
    out: "Profile (schema-validated) + changes with evidence from both snapshots",
  },
  {
    key: "pres", n: "04", name: "Presentation", tech: "FastAPI · SSE · Next.js",
    modules: ["REST + SSE live progress", "review queue: confirm/reject with keys + undo", "evidence viewer: exact excerpt highlighted", "alerts: in-app, Telegram, email"],
    out: "Human decisions flow back as review status",
  },
] as const;

export function Architecture({ className, compact, live }: { className?: string; compact?: boolean; live?: boolean }) {
  const [sel, setSel] = useState<string>("intel");
  const cur = LAYERS.find((l) => l.key === sel)!;
  return (
    <div className={cn("rw-arch", className)}>
      <ol className="relative grid gap-3 md:grid-cols-4" aria-label="Architecture layers">
        {live ? (
          <span aria-hidden className="pointer-events-none absolute inset-x-2 -bottom-4 hidden h-2 overflow-hidden md:block">
            <span className="absolute inset-x-0 top-[5px] h-px bg-line-strong" />
            {[0, 1, 2].map((i) => (
              <span key={i} className="rw-flow-packet absolute inset-y-0 left-0 w-full opacity-0 will-change-transform">
                <span className="absolute top-0.5 left-0 size-[7px] -translate-x-full rounded-full bg-evidence shadow-[0_0_10px_var(--rw-evidence)]" />
              </span>
            ))}
          </span>
        ) : null}
        {LAYERS.map((l, i) => (
          <li key={l.key} className="relative">
            <button type="button" onClick={() => setSel(l.key)} aria-pressed={sel === l.key} data-layer={l.key}
              className={cn("rw-layer relative z-10 flex h-full w-full flex-col rounded-lg border p-4 text-left transition-[border-color,background-color] duration-[var(--duration-fast)]",
                sel === l.key ? "border-signal bg-signal-wash" : "border-line bg-surface hover:border-line-strong")}>
              {live ? <span aria-hidden className="rw-layer-glow pointer-events-none absolute inset-0 rounded-lg border border-evidence/70 bg-evidence/5 opacity-0" /> : null}
              <span className="label-code text-signal">{l.n}</span>
              <span className="mt-1 font-display text-xl">{l.name}</span>
              <span className="mt-0.5 font-mono text-2xs text-ink-muted">{l.tech}</span>
            </button>
            {i < LAYERS.length - 1 ? (
              <span aria-hidden className="rw-link absolute left-1/2 top-full z-0 h-3 w-px bg-line-strong md:left-full md:top-1/2 md:h-px md:w-3" />
            ) : null}
          </li>
        ))}
      </ol>
      {!compact ? (
        <div className={cn("rw-arrive rounded-lg border border-line bg-surface p-4", live ? "mt-4 md:mt-8" : "mt-4")} key={cur.key} aria-live="polite">
          <p className="label-code">{cur.n} · {cur.name}</p>
          <ul className="mt-2 grid gap-1.5 text-sm md:grid-cols-2">{cur.modules.map((m) => <li key={m} className="flex gap-2"><span aria-hidden className="text-signal">›</span><span className="font-mono text-xs leading-5">{m}</span></li>)}</ul>
          <p className="mt-3 border-t border-dashed border-line pt-2 text-xs text-ink-muted"><span className="label-code mr-2">hands on</span>{cur.out}</p>
        </div>
      ) : null}
    </div>
  );
}
