// Typed client for the RivalWatch API. Every call returns a Result; nothing throws to the UI.
import type * as T from "./types";

export const API = (process.env.NEXT_PUBLIC_API_URL || "https://rivalwatch-4oxl.onrender.com").replace(/\/$/, "");

export type Result<V> = { ok: true; data: V } | { ok: false; error: string; status?: number };

// Optional shared API token (backend API_TOKEN). Entered once by the user and kept in this browser only.
const TOKEN_KEY = "rw-api-token";
const token = () => (typeof window === "undefined" ? "" : localStorage.getItem(TOKEN_KEY) ?? "");
let asking: Promise<boolean> | null = null; // one prompt even when many requests 401 at once
const askToken = () => (asking ??= Promise.resolve().then(() => {
  const t = window.prompt("This RivalWatch API needs an access token (API_TOKEN):")?.trim();
  if (t) localStorage.setItem(TOKEN_KEY, t);
  setTimeout(() => { asking = null; }, 0);
  return !!t;
}));
/** For links the browser fetches itself (SSE, <img>, downloads), which cannot send an Authorization header. */
const authed = (url: string) => { const t = token(); return t ? `${url}${url.includes("?") ? "&" : "?"}token=${encodeURIComponent(t)}` : url; };

async function call<V>(path: string, init?: RequestInit & { json?: unknown }, retried = false): Promise<Result<V>> {
  const { json, ...rest } = init ?? {};
  try {
    const headers: Record<string, string> = { ...(json === undefined ? {} : { "Content-Type": "application/json" }), ...(rest.headers as Record<string, string>) };
    if (token()) headers.Authorization = `Bearer ${token()}`;
    const r = await fetch(API + path, { ...rest, body: json === undefined ? rest.body : JSON.stringify(json), headers });
    if (r.status === 401 && !retried && typeof window !== "undefined" && await askToken()) return call<V>(path, init, true);
    if (!r.ok) {
      let msg = `${r.status} ${r.statusText}`;
      try {
        const body = await r.json();
        msg = typeof body?.detail === "string" ? body.detail : Array.isArray(body?.detail) ? body.detail.map((d: { msg: string }) => d.msg).join("; ") : msg;
      } catch { /* non-JSON error body: keep the status line */ }
      return { ok: false, error: msg, status: r.status };
    }
    return { ok: true, data: (r.status === 204 ? null : await r.json()) as V };
  } catch (e) {
    return { ok: false, error: `The RivalWatch API is unreachable at ${API}. Is the backend running? (A sleeping free Render instance takes ~50 s to wake: retry shortly.) (${e instanceof Error ? e.message : String(e)})` };
  }
}

const get = <V>(p: string) => call<V>(p);
const post = <V>(p: string, json: unknown = {}) => call<V>(p, { method: "POST", json });
const put = <V>(p: string, json: unknown) => call<V>(p, { method: "PUT", json });
const patch = <V>(p: string, json: unknown) => call<V>(p, { method: "PATCH", json });
const del = (p: string) => call<null>(p, { method: "DELETE" });
const qs = (o: Record<string, string | number | boolean | null | undefined>) => {
  const e = Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== "");
  return e.length ? "?" + new URLSearchParams(e.map(([k, v]) => [k, String(v)])).toString() : "";
};

export const api = {
  workspace: () => get<T.Workspace>("/workspace"),
  setWorkspace: (name: "real" | "demo") => put<T.Workspace>("/workspace", { name }),
  health: () => get<{ ok: boolean; llm: string | null; workspace: string }>("/health"),
  settings: () => get<T.Settings>("/settings"),
  saveSettings: (v: Record<string, string | number>) => put<T.Settings["effective"]>("/settings", v),

  companies: () => get<T.Company[]>("/companies"),
  company: (id: number) => get<T.CompanyDetail>(`/companies/${id}`),
  createCompany: (b: { name: string; base_url: string; is_baseline?: boolean; schedule?: string; discover_sources?: boolean }) => post<T.Company & { discovery?: T.SourceDiscovery }>("/companies", b),
  discoverSources: (id: number) => post<T.SourceDiscovery>(`/companies/${id}/sources/discover`),
  manualSnapshot: (b: { url: string; content: string; title?: string; page_id?: number; company_id?: number }) => post<T.ManualSnapshotResult>("/snapshots/manual", b),
  updateCompany: (id: number, b: Partial<Pick<T.Company, "name" | "is_baseline" | "schedule">>) => patch<T.Company>(`/companies/${id}`, b),
  deleteCompany: (id: number) => del(`/companies/${id}`),
  discoverPages: (id: number) => post<T.Page[]>(`/companies/${id}/discover`),
  addPage: (id: number, b: { url: string; kind?: string; tracked?: boolean }) => post<T.Page>(`/companies/${id}/pages`, b),
  updatePage: (pid: number, b: { tracked?: boolean; kind?: string }) => patch<T.Page>(`/pages/${pid}`, b),
  deletePage: (pid: number) => del(`/pages/${pid}`),

  startRun: (company_id: number, page_ids?: number[]) => post<{ run_id: number }>("/runs", { company_id, page_ids }),
  runs: (limit = 50) => get<T.Run[]>(`/runs${qs({ limit })}`),
  run: (id: number) => get<T.Run & { snapshots: T.Snapshot[] }>(`/runs/${id}`),
  runlog: (run_id?: number, limit = 200) => get<T.RunEvent[]>(`/runlog${qs({ run_id, limit })}`),

  snapshots: (pageId: number) => get<T.Snapshot[]>(`/pages/${pageId}/snapshots`),
  snapshot: (id: number) => get<T.Snapshot>(`/snapshots/${id}`),
  evidence: (id: number, excerpt?: string) => get<T.EvidenceDoc>(`/snapshots/${id}/evidence${qs({ excerpt })}`),
  diff: (oldId: number, newId: number, mode: "rule" | "hybrid" = "hybrid") => get<T.Diff>(`/diffs${qs({ old: oldId, new: newId, mode })}`),

  changes: (q: { status?: string; company_id?: number; page_id?: number; meaningful?: boolean } = {}) => get<T.Change[]>(`/changes${qs(q)}`),
  reviewChange: (id: number, action: "confirm" | "reject") => post<T.Change>(`/changes/${id}/review`, { action }),
  undoChange: (id: number) => post<T.Change>(`/changes/${id}/undo`),

  moves: (q: { company_id?: number; status?: string; include_hidden?: boolean } = {}) => get<T.Move[]>(`/moves${qs(q)}`),
  reviewMove: (id: number, action: "confirm" | "reject") => post<T.Move>(`/moves/${id}/review`, { action }),
  detectMoves: (cid: number) => post<{ created: number[] }>(`/companies/${cid}/moves/detect`),

  positioning: () => get<T.Positioning>("/positioning"),
  battlecard: (cid: number) => get<T.Battlecard>(`/companies/${cid}/battlecard`),
  buildBattlecard: (cid: number) => post<T.Battlecard>(`/companies/${cid}/battlecard`),
  saveBattlecard: (bid: number, sections: T.Battlecard["content"]["sections"]) => put<T.Battlecard>(`/battlecards/${bid}`, { sections }),

  briefings: () => get<T.Briefing[]>("/briefings"),
  briefing: (id: number) => get<T.Briefing>(`/briefings/${id}`),
  latestBriefing: () => get<T.Briefing>("/briefings/latest"),
  createBriefing: (days = 7) => post<T.Briefing>("/briefings", { days }),

  alerts: (unread = false) => get<T.Alert[]>(`/alerts${qs({ unread })}`),
  readAlert: (id: number) => post<T.Alert>(`/alerts/${id}/read`),
  alertRules: () => get<T.AlertRules>("/alert-rules"),
  createRule: (b: Omit<T.AlertRule, "id" | "created_at">) => post<T.AlertRule>("/alert-rules", b),
  updateRule: (id: number, b: Partial<Pick<T.AlertRule, "name" | "channels" | "enabled">>) => patch<T.AlertRule>(`/alert-rules/${id}`, b),
  deleteRule: (id: number) => del(`/alert-rules/${id}`),
  testAlert: (channel: "telegram" | "email") => post<{ channel: string; result: string }>("/alerts/test", { channel }),

  ask: (question: string, company_id?: number) => post<T.AskAnswer>("/ask", { question, company_id }),
  askExamples: () => get<T.AskAnswer[]>("/ask/examples"),

  discoverCompetitors: () => post<unknown>("/competitors/discover"),
  suggestions: (status?: string) => get<T.Suggestion[]>(`/competitors/suggestions${qs({ status })}`),
  decideSuggestion: (id: number, action: "approve" | "dismiss") => post<T.Suggestion>(`/competitors/suggestions/${id}`, { action }),

  hiring: () => get<T.HiringSummary[]>("/hiring"),
  companyHiring: (cid: number) => get<T.HiringDetail>(`/companies/${cid}/hiring`),
  company360: (cid: number) => get<T.Company360>(`/companies/${cid}/360`),
  timeline: (cid: number) => get<T.TimelineEntry[]>(`/companies/${cid}/timeline`),
  refreshExternal: (cid: number) => post<unknown>(`/companies/${cid}/external/refresh`),
  externalItems: (q: { company_id?: number; resolution?: string } = {}) => get<T.ExternalItem[]>(`/external/items${qs(q)}`),
  reviewExternal: (id: number, action: "confirm" | "reject") => post<T.ExternalItem>(`/external/${id}/review`, { action }),
  connectors: () => get<T.Connectors>("/connectors"),

  visualChanges: (q: { page_id?: number; company_id?: number; significant?: boolean } = {}) => get<T.VisualChange[]>(`/visual-changes${qs(q)}`),
  visualDiff: (pid: number) => post<unknown>(`/pages/${pid}/visual-diff`),

  evaluation: () => get<T.Evaluation>("/evaluation"),
  preview: () => get<T.Preview>("/preview"),
};

/** Direct URLs (images, downloads). */
export const urls = {
  screenshot: (sid: number) => authed(`${API}/snapshots/${sid}/screenshot`),
  visualDiffImage: (vid: number) => authed(`${API}/visual-changes/${vid}/image`),
  exportChanges: (format: "json" | "csv", company_id?: number) => authed(`${API}/exports/changes${qs({ format, company_id })}`),
  exportSnapshot: (sid: number) => authed(`${API}/exports/snapshots/${sid}`),
  battlecardExport: (bid: number, format: "pdf" | "html" = "pdf") => authed(`${API}/battlecards/${bid}/export${qs({ format })}`),
  briefingExport: (bid: number, format: "md" | "html" | "pdf" = "md") => authed(`${API}/briefings/${bid}/export${qs({ format })}`),
};

/** Subscribe to a run's SSE stream. Returns a cleanup function. */
export function streamRun(runId: number, onEvent: (e: T.RunEvent) => void, onDone: () => void, onError: (msg: string) => void) {
  const es = new EventSource(authed(`${API}/runs/${runId}/events`));
  es.addEventListener("progress", (m) => {
    try { onEvent(JSON.parse((m as MessageEvent).data)); } catch { /* malformed event: skip it, the stream continues */ }
  });
  es.addEventListener("done", () => { es.close(); onDone(); });
  es.onerror = () => { if (es.readyState === EventSource.CLOSED) onError("Live stream closed by the server."); };
  return () => es.close();
}
