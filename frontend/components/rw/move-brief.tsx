"use client";
// Decision brief for one move (Increment C). Cited evidence (observations, implications) uses the evidence chips and
// clippings; inference (interpretation, alternatives, unknowns, options) is set apart with a dashed rule and italics.
import { useState } from "react";
import { RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import type { MoveBrief } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { CitedText } from "./evidence";
import { Button, InfoTip, Load } from "./ui";

function Inference({ label, items }: { label: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <section className="border-l border-dashed border-line-strong pl-3">
      <p className="label-code">{label} · inference</p>
      <ul className="mt-1 list-disc space-y-1 pl-4 text-sm italic text-ink-muted">
        {items.map((t) => <li key={t}>{t}</li>)}
      </ul>
    </section>
  );
}

function Body({ b }: { b: MoveBrief }) {
  const dropped = b.gate?.dropped.length ?? 0;
  return (
    <div className="space-y-4">
      <section>
        <p className="label-code">Observed · cited evidence</p>
        <div className="mt-1 space-y-1.5">{b.observations.map((l, i) => <CitedText key={i} line={l} evidence={b.evidence} />)}</div>
      </section>
      {b.interpretation ? (
        <section className="border-l border-dashed border-line-strong pl-3">
          <p className="label-code">Interpretation · inference, confidence {b.interpretation.confidence.toFixed(2)}</p>
          <p className="mt-1 text-sm italic">{b.interpretation.text}</p>
          <p className="mt-1 text-xs text-ink-muted">{b.interpretation.reasoning}</p>
        </section>
      ) : null}
      <Inference label="Other explanations" items={b.alternative_explanations} />
      {b.implications.length ? (
        <section>
          <p className="label-code">What it may mean for us · cited</p>
          <div className="mt-1 space-y-1.5">
            {b.implications.map((l, i) => (
              <div key={i}>
                <span className="label-code text-signal">{l.relates_to}</span>
                <CitedText line={l} evidence={b.evidence} />
              </div>
            ))}
          </div>
        </section>
      ) : null}
      <Inference label="Options to consider" items={b.options_to_consider} />
      <Inference label="Unknowns" items={b.unknowns} />
      {b.who_is_affected.length ? <p className="text-xs text-ink-muted">Affects on our side: {b.who_is_affected.join(", ")}</p> : null}
      <p className="text-xs text-ink-muted">
        {b.source === "rules" ? "Rule template (no LLM)" : "LLM draft, gated"}{dropped ? ` · ${dropped} line${dropped === 1 ? "" : "s"} dropped by the gate` : ""}
        {" "}<InfoTip label="brief gate">Every observation and implication must cite this move&apos;s evidence. Lines that state the competitor&apos;s intent as fact, or give orders instead of options, are dropped.</InfoTip>
      </p>
    </div>
  );
}

export function MoveBriefPanel({ moveId }: { moveId: number }) {
  const [refresh, setRefresh] = useState(0);
  const r = useResource(() => api.moveBrief(moveId, refresh > 0), [moveId, refresh]);
  return (
    <div className="rw-arrive mt-3 rounded-md border border-line bg-ground p-3">
      <div className="mb-2 flex items-center justify-between gap-2">
        <p className="label-code">Decision brief</p>
        <Button size="sm" variant="ghost" disabled={r.state === "loading"} onClick={() => setRefresh((n) => n + 1)}><RefreshCw /> Regenerate</Button>
      </div>
      <Load r={r} rows={3}>{(b) => <Body b={b} />}</Load>
    </div>
  );
}
