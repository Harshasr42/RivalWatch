"use client";
import { useState } from "react";
import { Download, Save } from "lucide-react";
import { useApp } from "@/components/rw/app-context";
import { WorkspaceSwitch } from "@/components/rw/shell";
import { Badge, Button, Field, Load, LinkButton, PageHeader, Panel, inputCls } from "@/components/rw/ui";
import { api, urls } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import type { Settings } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { cn } from "@/lib/utils";

const FEATURE_LABEL: Record<string, string> = { extraction: "Extraction (Gemini)", semantic_layer: "Semantic layer (embeddings)", grounding: "Google Search grounding", telegram: "Telegram alerts", email: "Email alerts", reddit: "Reddit mentions", github: "GitHub activity" };

function Tunables({ s, onSaved }: { s: Settings; onSaved: () => void }) {
  const { toast } = useApp();
  const e = s.effective;
  const [v, setV] = useState({ retry_limit: String(e.retry_limit), mode: e.mode, reworded_threshold: String(e.reworded_threshold), pair_threshold: String(e.pair_threshold), low_confidence_threshold: String(e.low_confidence_threshold) });
  const [busy, setBusy] = useState(false);
  const save = async (ev: React.FormEvent) => {
    ev.preventDefault();
    setBusy(true);
    const r = await api.saveSettings({ ...v, retry_limit: Number(v.retry_limit), reworded_threshold: Number(v.reworded_threshold), pair_threshold: Number(v.pair_threshold), low_confidence_threshold: Number(v.low_confidence_threshold) });
    setBusy(false);
    if (r.ok) { toast("Settings saved for this workspace"); onSaved(); } else toast(r.error, "error");
  };
  const num = (k: keyof typeof v, label: string, hint: string, step = "0.01", min = "0", max = "1") => (
    <Field label={label} hint={hint}>{(id) => <input id={id} type="number" step={step} min={min} max={max} className={inputCls} value={v[k]} onChange={(x) => setV({ ...v, [k]: x.target.value })} required />}</Field>
  );
  return (
    <form onSubmit={save} className="grid gap-4 sm:grid-cols-2">
      {num("retry_limit", "Validator retries (n)", "Invalid model output is retried with feedback up to n times.", "1", "0", "5")}
      <Field label="Polite delay per host (s)" hint="Wait between requests to the same site. Set REQUEST_DELAY in .env and restart.">{(id) => <input id={id} className={inputCls} value={s.request_delay} readOnly />}</Field>
      <Field label="Change detection" hint="Hybrid adds the embedding layer to tell Reworded from Modified.">{(id) => (
        <select id={id} className={inputCls} value={v.mode} onChange={(x) => setV({ ...v, mode: x.target.value as "rule" | "hybrid" })}><option value="hybrid">Hybrid (rule + semantic)</option><option value="rule">Rule only</option></select>
      )}</Field>
      {num("reworded_threshold", "Reworded threshold", "Cosine similarity at or above this means the same meaning.")}
      {num("pair_threshold", "Pairing threshold", "Minimum similarity to pair an old item with a new one as Modified.")}
      {num("low_confidence_threshold", "Low-confidence flag", "Fields scoring below this are flagged for review.")}
      <div className="flex items-end sm:col-span-2"><Button type="submit" variant="primary" busy={busy}><Save /> Save</Button></div>
    </form>
  );
}

export default function SettingsView() {
  const { epoch, workspace, companies } = useApp();
  const s = useResource(() => api.settings(), [epoch]);
  const conn = useResource(() => api.connectors(), [epoch]);
  return (
    <div>
      <PageHeader code="System · settings" title="Settings" lead="Models, retries and delays, schedules, connectors and grounding usage, the Live / Sandbox switch, and exports. Secrets live only in .env and are never shown here." />
      <Load r={s} rows={6}>
        {(d) => (
          <div className="grid gap-6 xl:grid-cols-2">
            <Panel code="01" title="Workspace">
              <div className="flex flex-wrap items-center gap-3"><WorkspaceSwitch /><span className="text-sm text-ink-muted">{workspace?.label}</span></div>
              <p className="mt-3 text-xs text-ink-muted">Two separate databases that never mix. Sandbox is sample data, offline and replays recorded model outputs. Live watches live public pages.</p>
            </Panel>
            <Panel code="02" title="Models">
              <dl className="grid grid-cols-[150px_1fr] gap-y-2 text-sm">
                <dt className="text-ink-muted">Extraction model</dt><dd className="font-mono text-xs">{d.model_id}</dd>
                <dt className="text-ink-muted">Embedding model</dt><dd className="font-mono text-xs">{d.embed_model_id}</dd>
                <dt className="text-ink-muted">Rate limit</dt><dd className="font-mono text-xs">{d.max_rpm} req/min · timeout {d.timeout}s</dd>
                <dt className="text-ink-muted">Tuned params</dt>
                <dd className="text-xs">{typeof d.tuned_params === "string" ? d.tuned_params : <>reworded {d.tuned_params.reworded_threshold} · pair {d.tuned_params.pair_threshold} · tuned {fmtDate(d.tuned_params.tuned_at)} on {d.tuned_params.provider}</>}</dd>
              </dl>
              <p className="mt-3 text-xs text-ink-muted">Change models with <code className="font-mono">MODEL_ID</code> / <code className="font-mono">EMBED_MODEL_ID</code> in .env. Every snapshot stores the exact model id it used.</p>
            </Panel>
            <Panel code="03" title="Pipeline" className="xl:col-span-2"><Tunables key={JSON.stringify(d.effective)} s={d} onSaved={s.reload} /></Panel>
            <Panel code="04" title="Features & setup">
              <ul className="divide-y divide-line">
                {Object.entries(d.features).map(([k, f]) => (
                  <li key={k} className="flex flex-wrap items-center gap-2 py-2">
                    <span className={cn("size-2 rounded-full", f.enabled ? "bg-signal" : "bg-evidence")} aria-hidden />
                    <span className="text-sm">{FEATURE_LABEL[k] ?? k}</span>
                    <Badge tone={f.enabled ? "signal" : "evidence"} className="ml-auto">{f.enabled ? "on" : "off"}</Badge>
                    {f.hint ? <p className="w-full pl-4 text-xs text-ink-muted">{f.hint}</p> : null}
                  </li>
                ))}
              </ul>
            </Panel>
            <Panel code="05" title="Connectors & grounding usage">
              <Load r={conn} rows={3}>
                {(c) => (
                  <div>
                    <div className="mb-4">
                      <div className="flex items-baseline justify-between text-sm"><span>Grounding with Google Search · {c.grounding_usage.month}</span><span className="font-mono tnum">{c.grounding_usage.calls}/{c.grounding_usage.cap}</span></div>
                      <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-line"><div className="h-full rounded-full bg-[var(--rw-viz-1)]" style={{ width: `${Math.min(100, (c.grounding_usage.calls / c.grounding_usage.cap) * 100)}%` }} /></div>
                      <p className="mt-1 text-xs text-ink-muted">Stops at the cap, before the free allowance runs out. Google is reached only via official Gemini grounding, never by scraping.</p>
                    </div>
                    <ul className="divide-y divide-line">
                      {c.connectors.map((x) => (
                        <li key={x.name} className="flex flex-wrap items-center gap-2 py-2 text-sm">
                          <span className="font-mono text-xs">{x.name}</span>
                          {x.mode ? <span className="text-2xs text-ink-faint">{x.mode}</span> : null}
                          <Badge tone={x.enabled ? "signal" : "evidence"} className="ml-auto">{x.enabled ? "active" : "off"}</Badge>
                          {x.hint ? <p className="w-full text-xs text-ink-muted">{x.hint}</p> : null}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </Load>
            </Panel>
            <Panel code="06" title="Schedules">
              <ul className="divide-y divide-line text-sm">
                {companies.map((c) => <li key={c.id} className="flex justify-between py-2"><span>{c.name}</span><span className="font-mono text-xs text-ink-muted">{c.schedule}</span></li>)}
              </ul>
              <p className="mt-3 text-xs text-ink-muted">
                {d.schedules.length ? `${d.schedules.length} scheduled job(s), next: ${d.schedules.map((j) => fmtDate(j.next_run, true)).join(", ")}.` : "No scheduled jobs are active in this workspace (schedules run in the Live workspace only)."} A failed run retries with exponential backoff. Edit schedules on Competitors.
              </p>
            </Panel>
            <Panel code="07" title="Export">
              <div className="flex flex-wrap gap-2">
                <LinkButton href={urls.exportChanges("csv")} download><Download /> Changes CSV</LinkButton>
                <LinkButton href={urls.exportChanges("json")} download><Download /> Changes JSON</LinkButton>
              </div>
              <p className="mt-3 text-xs text-ink-muted">Each snapshot also exports as JSON from its evidence viewer.</p>
            </Panel>
          </div>
        )}
      </Load>
    </div>
  );
}
