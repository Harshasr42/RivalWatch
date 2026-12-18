"use client";
import { useState } from "react";
import { Save } from "lucide-react";
import { useApp } from "@/components/rw/app-context";
import { Button, Field, Load, inputCls } from "@/components/rw/ui";
import { api } from "@/lib/api";
import { TOPICS, type Priorities, type PrioritiesView, type Topic } from "@/lib/types";
import { useResource } from "@/lib/use-resource";

export const TOPIC_LABEL: Record<Topic, string> = {
  pricing: "Pricing", product: "Product & features", positioning: "Positioning", hiring: "Hiring",
  funding_leadership: "Funding & leadership", expansion: "Expansion",
};
const WEIGHT_OPTIONS: [number, string][] = [[0, "Ignore"], [0.5, "Low"], [1, "Normal"], [1.5, "High"]];

function Editor({ p, onSaved, compact }: { p: PrioritiesView; onSaved: () => void; compact?: boolean }) {
  const { companies, toast } = useApp();
  const [v, setV] = useState<Priorities>({ topics: p.topics, keywords: p.keywords, competitors: p.competitors, delivery: p.delivery });
  const [kw, setKw] = useState(p.keywords.join(", "));
  const [busy, setBusy] = useState(false);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    const keywords = kw.split(",").map((k) => k.trim()).filter((k) => k.length >= 2);
    const r = await api.savePriorities({ ...v, keywords });
    setBusy(false);
    if (r.ok) { toast("Alert priorities saved. They apply to new alerts."); onSaved(); } else toast(r.error, "error");
  };
  if (!p.has_baseline) return <p className="text-sm text-ink-muted">Add your own company first: priorities are stored with it.</p>;
  const rivals = companies.filter((c) => !c.is_baseline);
  return (
    <form onSubmit={save} className="space-y-5">
      <fieldset>
        <legend className="mb-2 text-sm font-medium">How much each topic matters to you</legend>
        <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
          {TOPICS.map((t) => (
            <label key={t} className="grid grid-cols-[1fr_auto] items-center gap-x-3 text-sm">
              <span>{TOPIC_LABEL[t]}</span>
              <span className="font-mono text-xs tabular-nums text-ink-muted">{v.topics[t].toFixed(1)}</span>
              <input type="range" min={0} max={1} step={0.1} value={v.topics[t]} className="col-span-2 accent-[var(--rw-signal)]"
                aria-label={`${TOPIC_LABEL[t]} weight`} onChange={(e) => setV({ ...v, topics: { ...v.topics, [t]: Number(e.target.value) } })} />
            </label>
          ))}
        </div>
      </fieldset>
      <Field label="Keywords" hint="Comma-separated. An alert mentioning one is more relevant (your own features count automatically).">
        {(id) => <input id={id} className={inputCls} value={kw} onChange={(e) => setKw(e.target.value)} placeholder="SSO, enterprise, India" />}
      </Field>
      {!compact && rivals.length ? (
        <fieldset>
          <legend className="mb-2 text-sm font-medium">Competitor weight</legend>
          <ul className="divide-y divide-line">
            {rivals.map((c) => (
              <li key={c.id} className="flex items-center justify-between gap-3 py-2 text-sm">
                <label htmlFor={`cw-${c.id}`}>{c.name}</label>
                <select id={`cw-${c.id}`} className={`${inputCls} w-32`} value={v.competitors[String(c.id)] ?? 1}
                  onChange={(e) => setV({ ...v, competitors: { ...v.competitors, [String(c.id)]: Number(e.target.value) } })}>
                  {WEIGHT_OPTIONS.map(([w, l]) => <option key={w} value={w}>{l}</option>)}
                </select>
              </li>
            ))}
          </ul>
        </fieldset>
      ) : null}
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Delivery" hint={`Immediate pushes alerts scoring ≥ ${p.immediate_min} to Telegram/email; the rest wait for the digest.`}>
          {(id) => (
            <select id={id} className={inputCls} value={v.delivery.mode} onChange={(e) => setV({ ...v, delivery: { ...v.delivery, mode: e.target.value as Priorities["delivery"]["mode"] } })}>
              <option value="immediate">Immediate for important alerts</option><option value="digest">Digest only</option>
            </select>
          )}
        </Field>
        <Field label="Digest frequency">
          {(id) => (
            <select id={id} className={inputCls} value={v.delivery.frequency} onChange={(e) => setV({ ...v, delivery: { ...v.delivery, frequency: e.target.value as Priorities["delivery"]["frequency"] } })}>
              <option value="daily">Daily</option><option value="weekly">Weekly</option>
            </select>
          )}
        </Field>
      </div>
      <div className="flex justify-end"><Button type="submit" variant="primary" busy={busy}><Save /> Save priorities</Button></div>
    </form>
  );
}

export function PrioritiesEditor({ compact }: { compact?: boolean }) {
  const { epoch } = useApp();
  const r = useResource(() => api.priorities(), [epoch]);
  return <Load r={r} rows={4}>{(p) => <Editor key={JSON.stringify(p)} p={p} onSaved={r.reload} compact={compact} />}</Load>;
}
