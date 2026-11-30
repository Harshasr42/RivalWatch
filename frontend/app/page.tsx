"use client";
// TEMPORARY Sprint-1 console. Deliberately plain; the real UI is designed in Sprint 3.
import { useCallback, useEffect, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

type Company = { id: number; name: string; base_url: string; is_baseline: boolean };
type Page = { id: number; url: string; kind: string; tracked: boolean };
type Change = {
  id: number; field: string; change_type: string; item_key: string; old_value: string | null;
  new_value: string | null; old_evidence: string | null; new_evidence: string | null; similarity: number | null;
  price_pct: number | null; detail: string | null; review_status: string; confidence: number | null;
  low_confidence: boolean; priority: string; url: string; new_snapshot_id: number; old_snapshot_id: number;
};
type Evidence = { url: string; fetched_at: string; text: string; items: { excerpt: string; spans: number[][] }[] };

async function call<T>(path: string, init?: RequestInit): Promise<{ ok: true; data: T } | { ok: false; error: string }> {
  try {
    const r = await fetch(API + path, { ...init, headers: { "Content-Type": "application/json" } });
    if (!r.ok) return { ok: false, error: `${r.status} ${await r.text()}` };
    return { ok: true, data: r.status === 204 ? (null as T) : await r.json() };
  } catch (e) {
    return { ok: false, error: `API unreachable (${String(e)})` };
  }
}

function Highlighted({ ev, excerpt }: { ev: Evidence; excerpt: string | null }) {
  const item = ev.items.find((i) => i.excerpt === excerpt) ?? ev.items[0];
  const span = item?.spans[0];
  if (!span) return <pre className="whitespace-pre-wrap text-xs">{ev.text}</pre>;
  return (
    <pre className="whitespace-pre-wrap text-xs">
      {ev.text.slice(0, span[0])}
      <mark className="bg-yellow-200">{ev.text.slice(span[0], span[1])}</mark>
      {ev.text.slice(span[1])}
    </pre>
  );
}

export default function Console() {
  const [companies, setCompanies] = useState<Company[]>([]);
  const [sel, setSel] = useState<number | null>(null);
  const [pages, setPages] = useState<Page[]>([]);
  const [changes, setChanges] = useState<Change[]>([]);
  const [cursor, setCursor] = useState(0);
  const [log, setLog] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [ev, setEv] = useState<{ data: Evidence; excerpt: string | null } | null>(null);
  const [lastReviewed, setLastReviewed] = useState<number | null>(null);
  const [evalSummary, setEvalSummary] = useState<string>("");

  const loadCompanies = useCallback(async () => {
    const r = await call<Company[]>("/companies");
    if (r.ok) setCompanies(r.data); else setError(r.error);
  }, []);
  const loadCompany = useCallback(async (id: number) => {
    const r = await call<{ pages: Page[] }>(`/companies/${id}`);
    if (r.ok) setPages(r.data.pages); else setError(r.error);
    const c = await call<Change[]>(`/changes?status=pending&company_id=${id}`);
    if (c.ok) { setChanges(c.data); setCursor(0); }
  }, []);

  useEffect(() => {
    loadCompanies();
    call<{ available: boolean; results?: { provider: string; model_id: string; end_to_end: { change_detection: Record<string, { f1: number }> } } }>("/evaluation")
      .then((r) => {
        if (r.ok && r.data.available && r.data.results) {
          const d = r.data.results.end_to_end.change_detection;
          setEvalSummary(`${r.data.results.provider}/${r.data.results.model_id} — e2e change F1 rule ${d.rule.f1}, hybrid ${d.hybrid.f1}`);
        } else setEvalSummary("no results.json yet");
      });
  }, [loadCompanies]);
  useEffect(() => { if (sel) loadCompany(sel); }, [sel, loadCompany]);

  const review = useCallback(async (action: "confirm" | "reject") => {
    const c = changes[cursor];
    if (!c) return;
    const r = await call(`/changes/${c.id}/review`, { method: "POST", body: JSON.stringify({ action }) });
    if (!r.ok) return setError(r.error);
    setLastReviewed(c.id);
    setChanges((cs) => cs.filter((x) => x.id !== c.id));
  }, [changes, cursor]);
  const undo = useCallback(async () => {
    if (lastReviewed == null || !sel) return;
    const r = await call(`/changes/${lastReviewed}/undo`, { method: "POST" });
    if (!r.ok) return setError(r.error);
    setLastReviewed(null);
    loadCompany(sel);
  }, [lastReviewed, sel, loadCompany]);
  const showEvidence = useCallback(async (snapId: number, excerpt: string | null) => {
    const r = await call<Evidence>(`/snapshots/${snapId}/evidence${excerpt ? `?excerpt=${encodeURIComponent(excerpt)}` : ""}`);
    if (r.ok) setEv({ data: r.data, excerpt }); else setError(r.error);
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).tagName === "INPUT") return;
      if (e.key === "j") setCursor((c) => Math.min(c + 1, changes.length - 1));
      if (e.key === "k") setCursor((c) => Math.max(c - 1, 0));
      if (e.key === "c") review("confirm");
      if (e.key === "r") review("reject");
      if (e.key === "u") undo();
      if (e.key === "e" && changes[cursor]) showEvidence(changes[cursor].new_snapshot_id, changes[cursor].new_evidence);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [changes, cursor, review, undo, showEvidence]);

  async function addCompany(form: FormData) {
    const r = await call("/companies", { method: "POST", body: JSON.stringify({
      name: form.get("name"), base_url: form.get("url"), is_baseline: form.get("baseline") === "on" }) });
    if (!r.ok) return setError(r.error);
    loadCompanies();
  }
  async function run() {
    if (!sel) return;
    const r = await call<{ run_id: number }>("/runs", { method: "POST", body: JSON.stringify({ company_id: sel }) });
    if (!r.ok) return setError(r.error);
    setLog([]);
    const es = new EventSource(`${API}/runs/${r.data.run_id}/events`);
    es.addEventListener("progress", (m) => setLog((l) => [...l, JSON.parse((m as MessageEvent).data).message]));
    es.addEventListener("done", () => { es.close(); loadCompany(sel); });
    es.onerror = () => es.close();
  }

  return (
    <main className="mx-auto max-w-6xl p-6 font-mono text-sm">
      <h1 className="text-lg font-bold">RivalWatch — Sprint 1 temporary console</h1>
      <p className="text-neutral-500">Eval: {evalSummary}</p>
      {error && <p className="my-2 bg-red-100 p-2" onClick={() => setError(null)}>{error} (click to dismiss)</p>}

      <section className="my-4 grid grid-cols-3 gap-4">
        <div>
          <h2 className="font-bold">Companies</h2>
          <ul>{companies.map((c) => (
            <li key={c.id}><button className={sel === c.id ? "underline" : ""} onClick={() => setSel(c.id)}>
              {c.is_baseline ? "★ " : ""}{c.name}</button></li>))}</ul>
          <form action={addCompany} className="mt-2 flex flex-col gap-1">
            <input name="name" placeholder="name" className="border px-1" required />
            <input name="url" placeholder="https://…" className="border px-1" required />
            <label><input type="checkbox" name="baseline" /> my company (baseline)</label>
            <button className="border">add</button>
          </form>
        </div>
        <div className="col-span-2">
          <h2 className="font-bold">Pages {sel && <>
            <button className="ml-2 border px-1" onClick={async () => { const r = await call(`/companies/${sel}/discover`, { method: "POST" }); if (!r.ok) setError(r.error); loadCompany(sel); }}>discover</button>
            <button className="ml-2 border px-1" onClick={run}>run now</button></>}</h2>
          <ul>{pages.map((p) => (
            <li key={p.id}><label><input type="checkbox" checked={p.tracked} onChange={async () => {
              await call(`/pages/${p.id}`, { method: "PATCH", body: JSON.stringify({ tracked: !p.tracked }) }); if (sel) loadCompany(sel);
            }} /> [{p.kind}] {p.url}</label></li>))}</ul>
          {sel && <form className="mt-1" action={async (f) => { const r = await call(`/companies/${sel}/pages`, { method: "POST", body: JSON.stringify({ url: f.get("u") }) }); if (!r.ok) setError(r.error); loadCompany(sel); }}>
            <input name="u" placeholder="custom URL" className="border px-1" /> <button className="border px-1">add</button></form>}
          <pre className="mt-2 max-h-40 overflow-auto bg-neutral-100 p-2 text-xs">{log.join("\n")}</pre>
        </div>
      </section>

      <section>
        <h2 className="font-bold">Review queue ({changes.length}) — j/k move · c confirm · r reject · u undo · e evidence</h2>
        <ul>{changes.map((c, i) => (
          <li key={c.id} className={`border-b py-1 ${i === cursor ? "bg-blue-50" : ""}`} onClick={() => setCursor(i)}>
            {c.priority === "low" && <span className="mr-1 bg-neutral-200 px-1">low priority</span>}
            <b>{c.change_type}</b> {c.field} · {c.item_key} {c.detail && <>· {c.detail}</>}
            {c.similarity != null && <> · sim {c.similarity}</>}
            {c.confidence != null && <> · conf {c.confidence.toFixed(2)}{c.low_confidence && " ⚠ low"}</>}
            <div className="text-xs text-neutral-600">
              {c.old_value && <>old: {c.old_value} </>}{c.new_value && <>→ new: {c.new_value}</>}
              {c.old_evidence && <button className="ml-2 underline" onClick={() => showEvidence(c.old_snapshot_id, c.old_evidence)}>old evidence</button>}
              {c.new_evidence && <button className="ml-2 underline" onClick={() => showEvidence(c.new_snapshot_id, c.new_evidence)}>new evidence</button>}
            </div>
          </li>))}</ul>
      </section>

      {ev && (
        <section className="mt-4 border p-2">
          <h2 className="font-bold">Evidence — {ev.data.url} @ {ev.data.fetched_at} <button onClick={() => setEv(null)}>✕</button></h2>
          <Highlighted ev={ev.data} excerpt={ev.excerpt} />
        </section>
      )}
    </main>
  );
}
