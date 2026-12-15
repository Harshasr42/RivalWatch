"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Globe, Play, Plus, Radar as RadarIcon, Rss, Telescope, Trash2 } from "lucide-react";
import { useApp } from "@/components/rw/app-context";
import { CompanySourceBadges, DiscoveredSources, LaneBadge, SourceStatusBadge, sourceState } from "@/components/rw/sources";
import { Badge, Button, Dialog, Empty, Field, Load, LinkButton, PageHeader, Toggle, inputCls } from "@/components/rw/ui";
import { api } from "@/lib/api";
import { ago, host } from "@/lib/format";
import type { Company, CompanyDetail, Page, Run, SourceDiscovery } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { cn } from "@/lib/utils";

export const KINDS = ["home", "pricing", "features", "integrations", "customers", "security", "changelog", "blog", "careers", "other"];

/** Run now. In the demo workspace collection is offline, so this opens a replay of the company's latest recorded run instead. */
export function useRunNow() {
  const router = useRouter();
  const { workspace, toast } = useApp();
  return async (companyId: number, pageIds?: number[]) => {
    if (workspace?.active === "demo") {
      const runs = await api.runs(500);
      const mine = runs.ok ? runs.data.filter((r) => r.company_id === companyId) : [];
      const pick = mine.find((r) => (r.stats?.meaningful_changes ?? 0) > 0) ?? mine[0];
      if (!pick) { toast("No recorded run for this company in the demo workspace", "error"); return; }
      toast("Sandbox workspace: replaying a recorded run (collection is offline)", "info");
      router.push(`/runs/${pick.id}?replay=1`);
      return;
    }
    const r = await api.startRun(companyId, pageIds);
    if (r.ok) router.push(`/runs/${r.data.run_id}`);
    else toast(r.error, "error");
  };
}

/** Pages panel: discovered + custom pages, tick to track. Shared by Add and the company detail. */
export function PagePicker({ company, onChange, discovery }: { company: CompanyDetail; onChange: (pages: Page[]) => void; discovery?: SourceDiscovery | null }) {
  const { workspace, toast } = useApp();
  const [discovering, setDiscovering] = useState(false);
  const [probing, setProbing] = useState(false);
  const [report, setReport] = useState<SourceDiscovery | null>(discovery ?? null);
  const [url, setUrl] = useState("");
  const [kind, setKind] = useState("other");
  const [source, setSource] = useState<"web_page" | "rss_changelog" | "ats_jobs">("web_page");
  const [err, setErr] = useState<string | null>(null);
  const demo = workspace?.active === "demo";

  const discover = async () => {
    setDiscovering(true);
    const r = await api.discoverPages(company.id);
    setDiscovering(false);
    if (r.ok) { onChange(r.data); toast(`Found ${r.data.length} page(s) via sitemap and navigation. Tick the ones to track.`); }
    else toast(r.error, "error");
  };
  const probeSources = async () => {
    setProbing(true);
    const r = await api.discoverSources(company.id);
    setProbing(false);
    if (!r.ok) { toast(r.error, "error"); return; }
    setReport(r.data);
    onChange([...company.pages, ...r.data.added]);
    toast(`${r.data.sources.length} source(s) found, ${r.data.added.length} new. Enable the ones to track.`);
  };
  const track = async (p: Page, tracked: boolean) => {
    const r = await api.updatePage(p.id, { tracked });
    if (r.ok) onChange(company.pages.map((x) => (x.id === p.id ? r.data : x)));
    else toast(r.error, "error");
  };
  const remove = async (p: Page) => {
    const r = await api.deletePage(p.id);
    if (r.ok) onChange(company.pages.filter((x) => x.id !== p.id));
    else toast(r.error, "error");
  };
  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    const r = await api.addPage(company.id, { url: url.trim(), kind, tracked: true, source_type: source });
    if (r.ok) { onChange([...company.pages, r.data]); setUrl(""); } else setErr(r.error);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-ink-muted">
          {company.pages.filter((p) => p.tracked).length} of {company.pages.length} page(s) tracked. Discovery reads the sitemap and nav links on the same origin and respects robots.txt.
        </p>
        <div className="flex flex-wrap gap-2">
          <Button onClick={probeSources} busy={probing} disabled={demo} title={demo ? "Discovery uses the network, so it is off in the demo workspace" : "Allowed sitemap pages, RSS / changelog feeds and public Greenhouse / Lever / Ashby boards"}>
            <Rss /> Discover feeds & job boards
          </Button>
          <Button onClick={discover} busy={discovering} disabled={demo} title={demo ? "Discovery uses the network, so it is off in the demo workspace" : undefined}>
            <RadarIcon /> Auto-discover pages
          </Button>
        </div>
      </div>
      {report ? (
        <p className="text-xs text-ink-muted">
          Probed {report.sitemaps_checked?.length ?? 0} sitemap(s), robots.txt {report.robots_status ?? "unknown"}: {report.sources.length} source(s) found.
          {report.skipped.length ? <span title={report.skipped.join("\n")}> {report.skipped.length} probe(s) skipped (robots.txt or not found).</span> : null}
          {report.error ? <span className="text-removed"> {report.error}</span> : null}
        </p>
      ) : null}
      <DiscoveredSources pages={company.pages} onTrack={track} />
      {company.pages.length ? (
        <ul className="divide-y divide-line rounded-md border border-line">
          {company.pages.map((p) => (
            <li key={p.id} className="flex items-center gap-3 px-3 py-2">
              <Toggle checked={p.tracked} onChange={(v) => track(p, v)} label={`Track ${p.url}`} />
              <Badge>{p.kind}</Badge>
              {p.source_type && p.source_type !== "web_page" ? <LaneBadge type={p.source_type} /> : null}
              <span className="min-w-0 flex-1 truncate font-mono text-xs" title={p.url}>{host(p.url)}</span>
              {p.tracked ? <span className="hidden md:inline" title={p.latest?.reason ?? undefined}><SourceStatusBadge state={sourceState(p)} /></span> : null}
              <span className="hidden font-mono text-2xs text-ink-faint sm:inline">{p.discovered_via ?? (p.custom ? "custom" : "")}</span>
              <Link href={`/history/${p.id}`} className="text-xs text-ink-muted hover:text-ink">History</Link>
              <button type="button" onClick={() => remove(p)} aria-label={`Remove ${p.url}`} className="text-ink-faint hover:text-removed"><Trash2 className="size-4" /></button>
            </li>
          ))}
        </ul>
      ) : <p className="rounded-md border border-dashed border-line-strong px-3 py-4 text-sm text-ink-muted">No pages yet. Auto-discover them or add a URL below.</p>}
      <form onSubmit={add} className="grid gap-2 sm:grid-cols-[1fr_170px_140px_auto]">
        <label className="sr-only" htmlFor="custom-url">Custom page URL</label>
        <input id="custom-url" className={inputCls} placeholder="https://example.com/pricing" value={url} onChange={(e) => setUrl(e.target.value)} aria-invalid={!!err || undefined} required />
        <label className="sr-only" htmlFor="custom-source">Source type</label>
        <select id="custom-source" className={inputCls} value={source} onChange={(e) => setSource(e.target.value as typeof source)}>
          <option value="web_page">Web page</option>
          <option value="rss_changelog">RSS / changelog feed</option>
          <option value="ats_jobs">Job board (Greenhouse, Lever, Ashby)</option>
        </select>
        <label className="sr-only" htmlFor="custom-kind">Page kind</label>
        <select id="custom-kind" className={inputCls} value={kind} onChange={(e) => setKind(e.target.value)}>{KINDS.map((k) => <option key={k}>{k}</option>)}</select>
        <Button type="submit"><Plus /> Add URL</Button>
        {err ? <p role="alert" className="text-xs text-removed sm:col-span-4">{err}</p> : null}
      </form>
    </div>
  );
}

function AddCompany({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: (c: Company) => void }) {
  const { toast, baseline } = useApp();
  const [name, setName] = useState("");
  const [url, setUrl] = useState("https://");
  const [isBaseline, setIsBaseline] = useState(false);
  const [schedule, setSchedule] = useState<"manual" | "daily" | "weekly">("weekly");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [created, setCreated] = useState<CompanyDetail | null>(null);
  const [discovery, setDiscovery] = useState<SourceDiscovery | null>(null);
  const { workspace } = useApp();

  const reset = () => { setName(""); setUrl("https://"); setIsBaseline(false); setErr(null); setCreated(null); setDiscovery(null); };
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) { setErr("Enter the company name."); return; }
    let parsed: URL | null = null;
    try { parsed = new URL(url.trim()); } catch { /* reported below */ }
    if (!parsed || !/^https?:$/.test(parsed.protocol) || !parsed.hostname.includes(".")) { setErr("Enter a full website address, such as https://example.com."); return; }
    setBusy(true); setErr(null);
    // real workspace: probe allowed sitemap pages, feeds and public ATS boards while creating (robots.txt respected)
    const r = await api.createCompany({ name: name.trim(), base_url: url.trim(), is_baseline: isBaseline, schedule, discover_sources: workspace?.active === "real" });
    setBusy(false);
    if (!r.ok) { setErr(r.error); return; }
    const { discovery: found, ...company } = r.data;
    setDiscovery(found ?? null);
    setCreated({ ...company, pages: found?.added ?? [] });
    onDone(r.data);
    toast(`${r.data.name} added`);
  };
  const close = () => { onClose(); setTimeout(reset, 200); };

  return (
    <Dialog open={open} onClose={close} title={created ? `Pages to track · ${created.name}` : "Add a company"} wide={!!created}
      footer={created ? <Button variant="primary" onClick={close}>Done</Button> : null}>
      {created ? <PagePicker company={created} discovery={discovery} onChange={(pages) => setCreated({ ...created, pages })} /> : (
        <form id="add-company" onSubmit={submit} noValidate className="space-y-4">
          <Field label="Company name">{(id) => <input id={id} className={inputCls} value={name} onChange={(e) => setName(e.target.value)} required maxLength={200} autoFocus />}</Field>
          <Field label="Website" hint="Public pages only. RivalWatch respects robots.txt, waits politely between requests, and checks for allowed sitemap pages, RSS / changelog feeds and public job boards.">
            {(id) => <input id={id} className={inputCls} type="url" value={url} onChange={(e) => setUrl(e.target.value)} required aria-invalid={!!err || undefined} />}
          </Field>
          <Field label="Schedule">{(id) => (
            <select id={id} className={inputCls} value={schedule} onChange={(e) => setSchedule(e.target.value as typeof schedule)}>
              <option value="manual">Manual only</option><option value="daily">Daily</option><option value="weekly">Weekly</option>
            </select>
          )}</Field>
          <label className="flex items-start gap-3 text-sm">
            <Toggle checked={isBaseline} onChange={setIsBaseline} label="This is my company (baseline)" />
            <span>This is <strong>my company</strong> (the baseline for positioning){baseline ? <span className="block text-xs text-ink-muted">Replaces {baseline.name} as the baseline.</span> : null}</span>
          </label>
          {err ? <p role="alert" className="text-sm text-removed">{err}</p> : null}
          <div className="flex justify-end gap-2"><Button onClick={close}>Cancel</Button><Button type="submit" variant="primary" busy={busy}>Add and pick pages</Button></div>
        </form>
      )}
    </Dialog>
  );
}

function CompanyRow({ c, run, onSchedule, onDelete }: { c: Company; run: Run | undefined; onSchedule: (s: Company["schedule"]) => void; onDelete: () => void }) {
  const runNow = useRunNow();
  const { workspace } = useApp();
  const detail = useResource(() => api.company(c.id), [c.id]);
  const pages = detail.state === "ok" ? detail.data.pages : null;
  const [busy, setBusy] = useState(false);
  return (
    <li className="grid gap-3 rounded-lg border border-line bg-surface p-4 md:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_auto] md:items-center">
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <Link href={`/competitors/${c.id}`} className="truncate font-display text-lg hover:text-signal">{c.name}</Link>
          {c.is_baseline ? <Badge tone="signal">my company</Badge> : null}
        </div>
        <a href={c.base_url} target="_blank" rel="noreferrer" className="mt-0.5 inline-flex items-center gap-1 font-mono text-xs text-ink-muted hover:text-ink"><Globe className="size-3" />{host(c.base_url)}</a>
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-ink-muted">
        <span className="font-mono tnum">{pages ? `${pages.filter((p) => p.tracked).length}/${pages.length} pages tracked` : "…"}</span>
        {pages ? <CompanySourceBadges pages={pages} /> : null}
        <span className="font-mono">last run {run ? ago(run.started_at) : "never"}{run?.status === "failed" ? " · failed" : ""}</span>
        <label className="flex items-center gap-2">
          <select aria-label={`Schedule for ${c.name}`} value={c.schedule} onChange={(e) => onSchedule(e.target.value as Company["schedule"])} className={cn(inputCls, "h-8 w-28 text-xs")}>
            <option value="manual">manual</option><option value="daily">daily</option><option value="weekly">weekly</option>
          </select>
        </label>
      </div>
      <div className="flex gap-2">
        <Button size="sm" variant="primary" busy={busy} onClick={async () => { setBusy(true); await runNow(c.id); setBusy(false); }}
          disabled={pages !== null && !pages.some((p) => p.tracked)} title={pages && !pages.some((p) => p.tracked) ? "Track at least one page first" : undefined}>
          <Play /> {workspace?.active === "demo" ? "Replay run" : "Run now"}
        </Button>
        <Button size="sm" variant="ghost" onClick={onDelete} aria-label={`Delete ${c.name}`}><Trash2 /></Button>
      </div>
    </li>
  );
}

export default function CompetitorsView() {
  const { epoch, reloadCompanies, toast } = useApp();
  const list = useResource(() => api.companies(), [epoch]);
  const runs = useResource(() => api.runs(500), [epoch]);
  const [adding, setAdding] = useState(false);
  const [pickRev, setPickRev] = useState(0); // bumps when the add dialog closes so rows refetch their tracked pages
  const [confirmDel, setConfirmDel] = useState<Company | null>(null);

  const lastRun = (id: number) => (runs.state === "ok" ? runs.data.find((r) => r.company_id === id) : undefined);
  const update = async (c: Company, schedule: Company["schedule"]) => {
    const r = await api.updateCompany(c.id, { schedule });
    if (r.ok && list.state === "ok") { list.setData((xs) => xs.map((x) => (x.id === c.id ? r.data : x))); toast(`${c.name}: ${schedule} schedule`); }
    else if (!r.ok) toast(r.error, "error");
  };
  const del = async (c: Company) => {
    const r = await api.deleteCompany(c.id);
    setConfirmDel(null);
    if (r.ok) { list.reload(); reloadCompanies(); toast(`${c.name} deleted`); } else toast(r.error, "error");
  };

  return (
    <div>
      <PageHeader code="Watch · competitors" title="Competitors"
        lead="Your company (the baseline) and every competitor you watch. Pick the pages to track, set a schedule, or run the pipeline now."
        actions={<><LinkButton href="/discovery"><Telescope /> Suggest competitors</LinkButton><Button variant="primary" onClick={() => setAdding(true)}><Plus /> Add company</Button></>} />
      <Load r={list} rows={4}
        empty={(xs) => xs.length ? null : (
          <Empty title="No companies yet" action={<Button variant="primary" onClick={() => setAdding(true)}><Plus /> Add your first company</Button>}>
            Start with your own company as the baseline, then add competitors. Or switch to the Sandbox workspace (top bar) to explore recorded data.
          </Empty>
        )}>
        {(xs) => (
          <ul className="space-y-3">
            {xs.map((c) => <CompanyRow key={`${c.id}-${pickRev}`} c={c} run={lastRun(c.id)} onSchedule={(s) => update(c, s)} onDelete={() => setConfirmDel(c)} />)}
          </ul>
        )}
      </Load>
      <AddCompany open={adding} onClose={() => { setAdding(false); setPickRev((n) => n + 1); }} onDone={() => { list.reload(); reloadCompanies(); }} />
      <Dialog open={!!confirmDel} onClose={() => setConfirmDel(null)} title={`Delete ${confirmDel?.name ?? ""}?`}
        footer={<><Button onClick={() => setConfirmDel(null)}>Cancel</Button><Button variant="danger" onClick={() => confirmDel && del(confirmDel)}><Trash2 /> Delete</Button></>}>
        <p className="text-sm text-ink-muted">This removes the company, its tracked pages and their snapshots from this workspace. It cannot be undone.</p>
      </Dialog>
    </div>
  );
}
