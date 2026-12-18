// Typed client for the RivalWatch API. Every call returns a Result; nothing throws to the UI.
import type * as T from "./types";

// Same-origin by default (proxy.ts forwards /rw-api/* to the backend with the API token); NEXT_PUBLIC_API_URL calls it directly.
export const API = (process.env.NEXT_PUBLIC_API_URL || "/rw-api").replace(/\/$/, "");

const READ_TIMEOUT_MS = 25_000;

export type Result<V> = { ok: true; data: V } | { ok: false; error: string; status?: number };

async function call<V>(path: string, init?: RequestInit & { json?: unknown }): Promise<Result<V>> {
  const { json, ...rest } = init ?? {};
  try {
    const headers: Record<string, string> = { ...(json === undefined ? {} : { "Content-Type": "application/json" }), ...(rest.headers as Record<string, string>) };
    // Reads give up after 25 s with a readable error, so a page never sits on "Loading…" for a slow or hung backend.
    const signal = rest.signal ?? ((rest.method ?? "GET") === "GET" ? AbortSignal.timeout(READ_TIMEOUT_MS) : undefined);
    const r = await fetch(API + path, { ...rest, signal, body: json === undefined ? rest.body : JSON.stringify(json), headers });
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
    if (e instanceof DOMException && e.name === "TimeoutError") return { ok: false, error: `The request to ${path} took longer than ${READ_TIMEOUT_MS / 1000}s. Try again; the rest of the app is unaffected.` };
    return { ok: false, error: `The RivalWatch API is unreachable at ${API}. Is the backend running? (${e instanceof Error ? e.message : String(e)})` };
  }
}

const get = <V>(p: string) => call<V>(p);
const post = <V>(p: string, json: unknown = {}) => call<V>(p, { method: "POST", json });
const put = <V>(p: string, json: unknown) => call<V>(p, { method: "PUT", json });
const patch = <V>(p: string, json: unknown) => call<V>(p, { method: "PATCH", json });
const del = <V = null>(p: string) => call<V>(p, { method: "DELETE" });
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
  updateCompany: (id: number, b: Partial<Pick<T.Company, "name" | "is_baseline" | "schedule">> & { watches?: string[] }) => patch<T.Company>(`/companies/${id}`, b),
  deleteCompany: (id: number) => del(`/companies/${id}`),
  discoverPages: (id: number) => post<T.Page[]>(`/companies/${id}/discover`),
  addPage: (id: number, b: { url: string; kind?: string; tracked?: boolean; source_type?: "web_page" | "rss_changelog" | "ats_jobs" }) => post<T.Page>(`/companies/${id}/pages`, b),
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
  moveBrief: (id: number, refresh = false) => (refresh ? post<T.MoveBrief>(`/moves/${id}/brief`) : get<T.MoveBrief>(`/moves/${id}/brief`)),
  detectMoves: (cid: number) => post<{ created: number[] }>(`/companies/${cid}/moves/detect`),

  positioning: () => get<T.Positioning>("/positioning"),
  battlecard: (cid: number) => get<T.Battlecard>(`/companies/${cid}/battlecard`),
  buildBattlecard: (cid: number) => post<T.Battlecard>(`/companies/${cid}/battlecard`),
  saveBattlecard: (bid: number, sections: T.Battlecard["content"]["sections"]) => put<T.Battlecard>(`/battlecards/${bid}`, { sections }),

  briefings: () => get<T.Briefing[]>("/briefings"),
  briefing: (id: number) => get<T.Briefing>(`/briefings/${id}`),
  latestBriefing: () => get<T.Briefing>("/briefings/latest"),
  createBriefing: (days = 7) => post<T.Briefing>("/briefings", { days }),

  unreadCount: () => get<{ count: number }>(`/alerts/unread-count`),
  alerts: (unread = false) => get<T.Alert[]>(`/alerts${qs({ unread })}`),
  readAllAlerts: () => post<{ updated: number }>(`/alerts/read-all`),
  clearReadAlerts: () => del<{ deleted: number }>(`/alerts/read`),
  readAlert: (id: number) => post<T.Alert>(`/alerts/${id}/read`),
  alertRules: () => get<T.AlertRules>("/alert-rules"),
  createRule: (b: Omit<T.AlertRule, "id" | "created_at">) => post<T.AlertRule>("/alert-rules", b),
  updateRule: (id: number, b: Partial<Pick<T.AlertRule, "name" | "channels" | "enabled">>) => patch<T.AlertRule>(`/alert-rules/${id}`, b),
  deleteRule: (id: number) => del(`/alert-rules/${id}`),
  alertFeedback: (id: number, b: { relevant: boolean; reason?: T.FeedbackReason; note?: string }) =>
    post<{ alert_id: number; feedback_factor: number; counts: { relevant: number; not_relevant: number } }>(`/alerts/${id}/feedback`, b),
  priorities: () => get<T.PrioritiesView>("/priorities"),
  savePriorities: (b: T.Priorities) => put<T.Priorities>("/priorities", b),
  sendDigest: () => post<{ sent: number; skipped?: string }>("/alerts/digest"),
  testAlert: (channel: "telegram" | "email") => post<{ channel: string; result: string }>("/alerts/test", { channel }),

  ask: (question: string, company_id?: number) => post<T.AskAnswer>("/ask", { question, company_id }),
  askExamples: () => get<T.AskAnswer[]>("/ask/examples"),

  discoverCompetitors: () => post<unknown>("/competitors/discover"),
  suggestions: (status?: string) => get<T.Suggestion[]>(`/competitors/suggestions${qs({ status })}`),
  decideSuggestion: (id: number, action: "approve" | "dismiss") => post<T.Suggestion>(`/competitors/suggestions/${id}`, { action }),

  analytics: () => get<T.Analytics>("/analytics"),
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
  screenshot: (sid: number) => `${API}/snapshots/${sid}/screenshot`,
  visualDiffImage: (vid: number) => `${API}/visual-changes/${vid}/image`,
  exportChanges: (format: "json" | "csv", company_id?: number) => `${API}/exports/changes${qs({ format, company_id })}`,
  exportSnapshot: (sid: number) => `${API}/exports/snapshots/${sid}`,
  battlecardExport: (bid: number, format: "pdf" | "html" = "pdf") => `${API}/battlecards/${bid}/export${qs({ format })}`,
  briefingExport: (bid: number, format: "md" | "html" | "pdf" = "md") => `${API}/briefings/${bid}/export${qs({ format })}`,
};

/** Subscribe to a run's SSE stream. Returns a cleanup function. */
export function streamRun(runId: number, onEvent: (e: T.RunEvent) => void, onDone: () => void, onError: (msg: string) => void) {
  const es = new EventSource(`${API}/runs/${runId}/events`);
  es.addEventListener("progress", (m) => {
    try { onEvent(JSON.parse((m as MessageEvent).data)); } catch { /* malformed event: skip it, the stream continues */ }
  });
  es.addEventListener("done", () => { es.close(); onDone(); });
  es.onerror = () => { if (es.readyState === EventSource.CLOSED) onError("Live stream closed by the server."); };
  return () => es.close();
}
