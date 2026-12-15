"use client";
// App-wide state: active workspace, companies (id → name), unread alerts (drives the radar ping), toasts.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { CheckCircle2, Info, TriangleAlert, Undo2, X } from "lucide-react";
import { api } from "@/lib/api";
import type { Alert, Company, Workspace } from "@/lib/types";
import { cn } from "@/lib/utils";

type Toast = { id: number; tone: "ok" | "info" | "error"; text: string; action?: { label: string; run: () => void }; leaving?: boolean };

type Ctx = {
  workspace: Workspace | null;
  apiError: string | null;
  companies: Company[];
  companiesLoaded: boolean; // false until the first fetch finishes (avoid flashing "no companies")
  companyName: (id: number | null | undefined) => string;
  baseline: Company | undefined;
  reloadCompanies: () => void;
  switchWorkspace: (name: "real" | "demo") => Promise<void>;
  unread: Alert[];
  unreadCount: number; // true total; `unread` is only the newest page of them
  pingAt: number; // timestamp of the last new-alert arrival (radar ping)
  reloadAlerts: () => void;
  toast: (text: string, tone?: Toast["tone"], action?: Toast["action"]) => void;
  epoch: number; // bumps on workspace switch: pages key their resources on it
  guide: string | null; // open Guide drawer section ("top" = from the start), null = closed
  openGuide: (section?: string) => void;
  closeGuide: () => void;
};

const AppCtx = createContext<Ctx | null>(null);
export const useApp = () => {
  const c = useContext(AppCtx);
  if (!c) throw new Error("useApp outside AppProvider");
  return c;
};

const POLL_MS = 20000;

export function AppProvider({ children }: { children: ReactNode }) {
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const [companies, setCompanies] = useState<Company[]>([]);
  const [companiesLoaded, setCompaniesLoaded] = useState(false);
  const [unread, setUnread] = useState<Alert[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const countFailed = useRef(false);
  const [pingAt, setPingAt] = useState(0);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [epoch, setEpoch] = useState(0);
  const [guide, setGuide] = useState<string | null>(null);
  const openGuide = useCallback((section = "top") => setGuide(section), []);
  const closeGuide = useCallback(() => setGuide(null), []);
  const seen = useRef<Set<number> | null>(null);
  const tid = useRef(0);

  const toast = useCallback((text: string, tone: Toast["tone"] = "ok", action?: Toast["action"]) => {
    const id = ++tid.current;
    setToasts((t) => [...t.slice(-3), { id, tone, text, action }]);
    setTimeout(() => setToasts((t) => t.map((x) => (x.id === id ? { ...x, leaving: true } : x))), action ? 7000 : 4500);
  }, []);

  const loadCompanies = useCallback(async () => {
    const r = await api.companies();
    if (r.ok) { setCompanies(r.data); setCompaniesLoaded(true); }
  }, []);

  const loadAlerts = useCallback(async () => {
    const r = await api.alerts(true);
    if (!r.ok) return;
    setUnread(r.data);
    const n = await api.unreadCount();
    if (n.ok) { setUnreadCount(n.data.count); countFailed.current = false; }
    else if (!countFailed.current) { countFailed.current = true; toast(`Unread count unavailable: ${n.error}`, "error"); } // keep the last true total; never substitute the capped list length
    const ids = new Set(r.data.map((a) => a.id));
    if (seen.current) {
      const fresh = r.data.filter((a) => !seen.current!.has(a.id));
      if (fresh.length) {
        setPingAt(Date.now());
        toast(fresh.length === 1 ? `New alert: ${fresh[0].title}` : `${fresh.length} new alerts`, "info");
      }
    }
    seen.current = ids;
  }, [toast]);

  useEffect(() => {
    let live = true;
    (async () => {
      const w = await api.workspace();
      if (!live) return;
      if (w.ok) { setWorkspace(w.data); setApiError(null); } else setApiError(w.error);
      await Promise.all([loadCompanies(), loadAlerts()]);
    })();
    const t = setInterval(() => { if (document.visibilityState === "visible") loadAlerts(); }, POLL_MS);
    return () => { live = false; clearInterval(t); };
  }, [loadCompanies, loadAlerts, epoch]);

  const switchWorkspace = useCallback(async (name: "real" | "demo") => {
    const r = await api.setWorkspace(name);
    if (!r.ok) { toast(r.error, "error"); return; }
    seen.current = null;
    setWorkspace(r.data);
    setEpoch((e) => e + 1);
    toast(name === "demo" ? "Switched to the Sandbox workspace (sample data, offline)" : "Switched to the Live workspace");
  }, [toast]);

  const value = useMemo<Ctx>(() => ({
    workspace, apiError, companies, companiesLoaded,
    companyName: (id) => (id == null ? "Not recorded" : companies.find((c) => c.id === id)?.name ?? `#${id}`),
    baseline: companies.find((c) => c.is_baseline),
    reloadCompanies: loadCompanies, switchWorkspace, unread, unreadCount, pingAt, reloadAlerts: loadAlerts, toast, epoch, guide, openGuide, closeGuide,
  }), [workspace, apiError, companies, companiesLoaded, loadCompanies, switchWorkspace, unread, unreadCount, pingAt, loadAlerts, toast, epoch, guide, openGuide, closeGuide]);

  return (
    <AppCtx.Provider value={value}>
      {children}
      <div aria-live="polite" aria-atomic="false" className="pointer-events-none fixed inset-x-3 bottom-3 z-[60] flex flex-col items-end gap-2 sm:inset-x-auto sm:right-5 sm:bottom-5">
        {toasts.map((t) => <ToastItem key={t.id} t={t} onGone={() => setToasts((x) => x.filter((y) => y.id !== t.id))} />)}
      </div>
    </AppCtx.Provider>
  );
}

/** transitions-dev toast: .is-open rises it in (open clock); removing .is-open sends it out (close clock), then unmount. */
function ToastItem({ t, onGone }: { t: Toast; onGone: () => void }) {
  const [leaving, setLeaving] = useState(false);
  const [shown, setShown] = useState(false); // rendered into className (never toggled imperatively)
  const out = leaving || t.leaving;
  useEffect(() => {
    if (!out) { const r = requestAnimationFrame(() => setShown(true)); return () => cancelAnimationFrame(r); }
    const ms = matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--toast-close")) || 250;
    const timer = setTimeout(onGone, ms);
    return () => clearTimeout(timer);
  }, [out, onGone]);
  return (
    <div role={t.tone === "error" ? "alert" : "status"}
      className={cn("t-toast pointer-events-auto", shown && !out && "is-open", "flex w-full max-w-sm items-start gap-3 rounded-lg border bg-surface px-4 py-3 text-sm shadow-[var(--rw-shadow)] sm:w-auto",
        t.tone === "error" ? "border-removed/50" : "border-line-strong")}>
      {t.tone === "ok" ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-signal" /> : t.tone === "error" ? <TriangleAlert className="mt-0.5 size-4 shrink-0 text-removed" /> : <Info className="mt-0.5 size-4 shrink-0 text-evidence" />}
      <p className="min-w-0 flex-1 break-words">{t.text}</p>
      {t.action ? (
        <button type="button" onClick={() => { t.action!.run(); setLeaving(true); }}
          className="rw-press inline-flex items-center gap-1 rounded-sm font-medium text-signal hover:underline"><Undo2 className="size-3.5" />{t.action.label}</button>
      ) : null}
      <button type="button" aria-label="Dismiss" onClick={() => setLeaving(true)} className="text-ink-faint hover:text-ink"><X className="size-4" /></button>
    </div>
  );
}
