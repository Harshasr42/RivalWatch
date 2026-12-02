"use client";
// Source health + ingestion lanes: status badges, lane / severity / Evidence Gate badges, discovered feeds & job
// boards (one-click enable), and the Manual Snapshot dialog for pages RivalWatch may not or cannot collect.
import Link from "next/link";
import { useState } from "react";
import { ClipboardPaste, FileUp, Rss, ShieldAlert, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import { host } from "@/lib/format";
import type { CompanyDetail, ManualSnapshotResult, Page, Severity, SourceType, Verification } from "@/lib/types";
import { useApp } from "./app-context";
import { Badge, Button, Dialog, Field, Tabs, inputCls } from "./ui";

/* ---------------------------------------------------------------- source status */
export type SourceState = "auto_tracked" | "via_feed" | "snapshot_needed" | "untracked";
const FEED_LANES: SourceType[] = ["rss_changelog", "ats_jobs"];

/** Blocked by robots.txt or by the server: RivalWatch will not work around it, so a person supplies a snapshot. */
export const needsSnapshot = (p: Page) => p.latest?.collection_status === "robots_disallowed" || p.latest?.collection_status === "http_blocked";

export function sourceState(p: Page): SourceState {
  if (!p.tracked) return "untracked";
  if (needsSnapshot(p)) return "snapshot_needed";
  return FEED_LANES.includes(p.source_type) ? "via_feed" : "auto_tracked";
}

const STATE: Record<Exclude<SourceState, "untracked">, { label: string; tone: "signal" | "reworded" | "removed"; hint: string }> = {
  auto_tracked: { label: "Auto-Tracked", tone: "signal", hint: "Collected on schedule from the public page" },
  via_feed: { label: "Via RSS/ATS", tone: "reworded", hint: "Collected from an RSS / changelog feed or a public job board" },
  snapshot_needed: { label: "Snapshot Needed", tone: "removed", hint: "robots.txt disallows us or the site blocked the request; paste or upload a snapshot" },
};

export function SourceStatusBadge({ state, count }: { state: SourceState; count?: number }) {
  if (state === "untracked") return <Badge>untracked</Badge>;
  const s = STATE[state];
  return <span title={s.hint}><Badge tone={s.tone}>{s.label}{count != null ? ` ${count}` : ""}</Badge></span>;
}

/** Per-company summary: one badge per state with the number of tracked sources in it. */
export function CompanySourceBadges({ pages }: { pages: Page[] }) {
  const counts = pages.reduce<Record<string, number>>((m, p) => { const s = sourceState(p); m[s] = (m[s] ?? 0) + 1; return m; }, {});
  const order: SourceState[] = ["snapshot_needed", "via_feed", "auto_tracked"];
  return <span className="inline-flex flex-wrap gap-1.5">{order.filter((s) => counts[s]).map((s) => <SourceStatusBadge key={s} state={s} count={counts[s]} />)}</span>;
}

const LANE: Record<SourceType, string> = { web_page: "web", sitemap_page: "sitemap", rss_changelog: "rss/changelog", ats_jobs: "ats jobs", user_snapshot: "user snapshot" };
export function LaneBadge({ type }: { type?: SourceType | string | null }) {
  if (!type) return null;
  return <Badge tone={type === "user_snapshot" ? "evidence" : "neutral"}>{LANE[type as SourceType] ?? type}</Badge>;
}

const SEV_TONE = { low: "neutral", medium: "reworded", high: "evidence", critical: "removed" } as const;
export function SeverityBadge({ level }: { level?: Severity | null }) {
  if (!level) return null;
  return <Badge tone={SEV_TONE[level]} className={level === "critical" ? "bg-removed/10" : undefined}>{level} impact</Badge>;
}

/** Evidence Gate verdict: verified (anchored on an official-site snapshot / change) vs downgraded (third-party only). */
export function VerificationBadge({ status, compact }: { status?: Verification | "rejected" | null; compact?: boolean }) {
  if (!status) return null;
  if (status === "verified") return <span title="Cites a timestamped official-site snapshot or detected change"><Badge tone="signal"><ShieldCheck className="size-3" />{compact ? "" : "verified"}</Badge></span>;
  if (status === "rejected") return <Badge tone="removed">gate rejected</Badge>;
  return <span title="Only third-party evidence (news, social) or unverified moves; not confirmed on the official site"><Badge tone="evidence"><ShieldAlert className="size-3" />{compact ? "3rd-party" : "downgraded · 3rd-party"}</Badge></span>;
}

/* ---------------------------------------------------------------- discovered feeds + job boards */
export function DiscoveredSources({ pages, onTrack }: { pages: Page[]; onTrack: (p: Page, tracked: boolean) => void }) {
  const lanes = pages.filter((p) => FEED_LANES.includes(p.source_type));
  if (!lanes.length) return null;
  return (
    <div className="rounded-md border border-reworded/30 bg-reworded/5 p-3">
      <p className="mb-2 flex items-center gap-2 text-sm font-medium"><Rss className="size-4 text-reworded" aria-hidden /> Feeds & public job boards</p>
      <ul className="space-y-1.5">
        {lanes.map((p) => (
          <li key={p.id} className="flex flex-wrap items-center gap-2 text-sm">
            <LaneBadge type={p.source_type} />
            {p.discovered_via ? <span className="font-mono text-2xs text-ink-faint">{p.discovered_via}</span> : null}
            <span className="min-w-0 flex-1 truncate font-mono text-xs" title={p.url}>{host(p.url)}</span>
            {p.tracked ? <SourceStatusBadge state={sourceState(p)} />
              : <Button size="sm" variant="primary" onClick={() => onTrack(p, true)}>Enable</Button>}
          </li>
        ))}
      </ul>
    </div>
  );
}

/* ---------------------------------------------------------------- manual snapshot */
const MAX_BYTES = 5_000_000;

export function ManualSnapshotDialog({ open, onClose, company, page, onDone }: {
  open: boolean; onClose: () => void; company: CompanyDetail; page?: Page | null; onDone?: (r: ManualSnapshotResult) => void;
}) {
  const { toast } = useApp();
  const [mode, setMode] = useState<"paste" | "upload">("paste");
  const [url, setUrl] = useState(page?.url ?? company.base_url);
  const [text, setText] = useState("");
  const [file, setFile] = useState<{ name: string; html: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<ManualSnapshotResult | null>(null);
  const [lastPage, setLastPage] = useState(page?.id);
  if (page?.id !== lastPage) { setLastPage(page?.id); setUrl(page?.url ?? company.base_url); setRes(null); }

  const pick = async (f: File | undefined) => {
    setErr(null);
    if (!f) { setFile(null); return; }
    if (f.size > MAX_BYTES) { setErr("That file is larger than 5 MB."); return; }
    setFile({ name: f.name, html: await f.text() });
  };
  const content = mode === "paste" ? text : file?.html ?? "";
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    const r = await api.manualSnapshot({ url: url.trim(), content, page_id: page?.url === url.trim() ? page.id : undefined, company_id: company.id });
    setBusy(false);
    if (!r.ok) { setErr(r.error); return; }
    setRes(r.data); onDone?.(r.data);
    toast(`Snapshot stored: ${r.data.status}, ${r.data.meaningful_changes} meaningful change(s)`);
  };
  const close = () => { onClose(); setTimeout(() => { setRes(null); setText(""); setFile(null); setErr(null); }, 200); };

  return (
    <Dialog open={open} onClose={close} title="Manual snapshot" wide
      footer={res ? <Button variant="primary" onClick={close}>Done</Button> : <><Button onClick={close}>Cancel</Button><Button type="submit" form="manual-snapshot" variant="primary" busy={busy} disabled={!content.trim()}>Run pipeline</Button></>}>
      {res ? (
        <div className="space-y-3 text-sm">
          <p>Snapshot <span className="font-mono">#{res.snapshot?.id ?? "—"}</span> stored as <Badge tone={res.status === "ok" || res.status === "unchanged" ? "signal" : "removed"}>{res.status}</Badge> with lane <LaneBadge type="user_snapshot" />.</p>
          {res.snapshot?.reason ? <p className="text-ink-muted">{res.snapshot.reason}</p> : null}
          <p>{res.meaningful_changes} meaningful change(s) detected; they wait in the review queue like any other change.</p>
          <div className="flex flex-wrap gap-3">
            <Link href={`/history/${res.page_id}`} className="text-signal hover:underline">Open page history →</Link>
            <Link href={`/runs/${res.run_id}`} className="text-signal hover:underline">Run log →</Link>
          </div>
        </div>
      ) : (
        <form id="manual-snapshot" onSubmit={submit} className="space-y-4">
          <p className="text-sm text-ink-muted">
            For pages RivalWatch does not collect itself (robots.txt disallows it or the site blocks automated requests).
            You supply what you see in your own browser; it runs through the same cleaner, extractor, diff and Evidence Gate,
            stored with the <span className="font-mono">user_snapshot</span> lane.
          </p>
          <Field label="Page URL" hint="The page the content came from. Used for citations and to match earlier snapshots.">
            {(id) => <input id={id} className={inputCls} type="url" required value={url} onChange={(e) => setUrl(e.target.value)} />}
          </Field>
          <Tabs label="Snapshot input" value={mode} onChange={setMode}
            tabs={[{ key: "paste", label: <span className="inline-flex items-center gap-1.5"><ClipboardPaste className="size-4" /> Paste page copy</span> }, { key: "upload", label: <span className="inline-flex items-center gap-1.5"><FileUp className="size-4" /> Upload .html</span> }]} />
          {mode === "paste" ? (
            <Field label="Page copy" hint="Select all on the page (Ctrl/Cmd+A), copy, paste here. Plain text or HTML.">
              {(id) => <textarea id={id} value={text} onChange={(e) => setText(e.target.value)} rows={10} maxLength={MAX_BYTES} className={`${inputCls} h-auto py-2 font-mono text-xs`} />}
            </Field>
          ) : (
            <Field label="Saved page (.html)" hint={file ? `${file.name} · ${(file.html.length / 1024).toFixed(0)} KB` : "In your browser: File → Save page as… (HTML only)."}>
              {(id) => <input id={id} type="file" accept=".html,.htm,text/html" onChange={(e) => pick(e.target.files?.[0])} className="block w-full text-sm file:mr-3 file:rounded-md file:border file:border-line-strong file:bg-surface file:px-3 file:py-1.5 file:text-sm" />}
            </Field>
          )}
          <p className="text-xs text-ink-muted">One click from any tab: install the <span className="font-mono">browser-capture</span> extension or bookmarklet from the repository (see <span className="font-mono">browser-capture/README.md</span>).</p>
          {err ? <p role="alert" className="text-sm text-removed">{err}</p> : null}
        </form>
      )}
    </Dialog>
  );
}
