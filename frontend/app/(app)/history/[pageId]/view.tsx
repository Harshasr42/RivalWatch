"use client";
import Link from "next/link";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import { useMemo, useRef, useState } from "react";
import { gsap, MQ, useGSAP } from "@/components/motion/gsap";
import { useStaggerIn } from "@/components/motion/hooks";
import { ArrowLeftRight, ImageOff } from "lucide-react";
import { useApp } from "@/components/rw/app-context";
import { useEvidence } from "@/components/rw/evidence";
import { ChangeTag, EvidenceClipping, PriceDelta } from "@/components/rw/signals";
import { LaneBadge, SeverityBadge } from "@/components/rw/sources";
import { Badge, Button, Crumb, Empty, ErrorState, Load, LoadingBlock, PageHeader, Panel, Tabs } from "@/components/rw/ui";
import { api, urls } from "@/lib/api";
import { fieldLabel, fmtDate, fmtShort, host } from "@/lib/format";
import type { Diff, Snapshot } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { cn } from "@/lib/utils";

const TYPE_ORDER = ["Added", "Removed", "Modified", "Reworded", "No meaningful change"];

/** Scrubbable timeline: one tick per snapshot; the range input scrubs the "new" side, A/B markers show the pair. */
function Timeline({ snaps, a, b, onPick }: { snaps: Snapshot[]; a: number; b: number; onPick: (side: "a" | "b", idx: number) => void }) {
  const n = snaps.length;
  const [side, setSide] = useState<"a" | "b">("b"); // which end a click on a dot sets (Shift+click still sets A)
  const pos = (i: number) => (n === 1 ? 50 : (i / (n - 1)) * 100);
  const bar = useRef<HTMLDivElement>(null);
  // Scrub: the A–B span travels on transforms (x + scaleX), never left/width.
  useGSAP(() => {
    const x = pos(Math.min(a, b)), w = Math.abs(pos(b) - pos(a)) / 100;
    const reduce = !matchMedia(MQ.motion).matches;
    gsap.to(bar.current, { xPercent: x, scaleX: w, duration: reduce ? 0 : 0.35, ease: "power3.out", overwrite: true });
  }, { dependencies: [a, b, n] });
  return (
    <div className="px-2 pb-2 pt-3">
      <div role="radiogroup" aria-label="Clicking a snapshot sets" className="mb-5 inline-flex h-8 items-center gap-1 rounded-md border border-line-strong p-0.5 text-xs">
        <span className="px-2 text-ink-muted">Click sets</span>
        {(["a", "b"] as const).map((k) => <button key={k} type="button" role="radio" aria-checked={side === k} onClick={() => setSide(k)}
          className={cn("h-full rounded-[3px] px-2.5 font-mono uppercase", side === k ? "bg-raised text-ink" : "text-ink-muted")}>{k === "a" ? "A (from)" : "B (to)"}</button>)}
      </div>
      <div className="relative h-10">
        <div className="absolute inset-x-0 top-1/2 h-px bg-line-strong" aria-hidden />
        <div ref={bar} className="absolute inset-x-0 top-1/2 h-0.5 origin-left -translate-y-1/2 bg-signal/60 will-change-transform" aria-hidden />
        {snaps.map((s, i) => {
          const failed = !s.profile;
          return (
            <button key={s.id} type="button" onClick={(e) => onPick(e.shiftKey ? "a" : side, i)} disabled={failed}
              aria-label={`Snapshot #${s.id}, ${fmtDate(s.fetched_at)}, ${s.status}${i === a ? ", compare from" : ""}${i === b ? ", compare to" : ""}`}
              title={`#${s.id} · ${fmtDate(s.fetched_at, true)} · ${s.status}`}
              className="group absolute top-1/2 -translate-x-1/2 -translate-y-1/2 p-2 disabled:cursor-not-allowed" style={{ left: `${pos(i)}%` }}>
              <span className={cn("block size-2.5 rounded-full border transition-transform duration-[var(--duration-quick)] group-hover:scale-150",
                failed ? "border-removed bg-ground" : s.status === "unchanged" ? "border-line-strong bg-raised" : "border-signal bg-signal",
                (i === a || i === b) && "scale-150")} />
              {i === a || i === b ? (
                <span className={cn("absolute -top-6 left-1/2 -translate-x-1/2 rounded-sm px-1 font-mono text-2xs", i === b ? "bg-signal text-signal-ink" : "bg-evidence text-signal-ink")}>{i === b ? "B" : "A"}</span>
              ) : null}
            </button>
          );
        })}
      </div>
      <label className="mt-2 block">
        <span className="sr-only">Scrub the compared snapshot</span>
        <input type="range" min={0} max={Math.max(0, n - 1)} value={b} onChange={(e) => onPick("b", Number(e.target.value))} className="rw-range w-full" />
      </label>
      <div className="mt-1 flex justify-between font-mono text-2xs text-ink-faint">
        <span>{fmtShort(snaps[0]?.fetched_at)}</span><span>{n} snapshots</span><span>{fmtShort(snaps[n - 1]?.fetched_at)}</span>
      </div>
    </div>
  );
}

function VisualSlider({ a, b }: { a: Snapshot; b: Snapshot }) {
  const [x, setX] = useState(50);
  const [broken, setBroken] = useState<Record<number, boolean>>({});
  if (!a.screenshot_path || !b.screenshot_path || broken[a.id] || broken[b.id]) {
    return <Empty title="No screenshots for this pair" icon={<ImageOff className="size-8 text-ink-faint" />}>Screenshots are taken when a page renders. Failed or older snapshots may not have one.</Empty>;
  }
  return (
    <div>
      <div className="relative overflow-hidden rounded-md border border-line bg-ground" style={{ maxHeight: 640 }}>
        {/* eslint-disable-next-line @next/next/no-img-element -- API-served screenshots, sizes unknown */}
        <img src={urls.screenshot(b.id)} alt={`After: snapshot #${b.id}`} className="block w-full" onError={() => setBroken((s) => ({ ...s, [b.id]: true }))} />
        <div className="absolute inset-0" style={{ clipPath: `inset(0 ${100 - x}% 0 0)` }}>
          {/* eslint-disable-next-line @next/next/no-img-element -- API-served screenshots */}
          <img src={urls.screenshot(a.id)} alt={`Before: snapshot #${a.id}`} className="block w-full" onError={() => setBroken((s) => ({ ...s, [a.id]: true }))} />
        </div>
        <div className="pointer-events-none absolute inset-y-0 w-0.5 bg-signal" style={{ left: `${x}%` }} aria-hidden>
          <span className="absolute top-3 -translate-x-1/2 rounded-sm bg-signal px-1.5 py-0.5 font-mono text-2xs text-signal-ink">A | B</span>
        </div>
      </div>
      <label className="mt-3 flex items-center gap-3 text-xs text-ink-muted">
        <span className="font-mono">A #{a.id}</span>
        <input type="range" min={0} max={100} value={x} onChange={(e) => setX(Number(e.target.value))} className="rw-range flex-1" aria-label="Before / after position" />
        <span className="font-mono">B #{b.id}</span>
      </label>
    </div>
  );
}

function PixelDiff({ pageId, a, b }: { pageId: number; a: Snapshot; b: Snapshot }) {
  const vc = useResource(() => api.visualChanges({ page_id: pageId }), [pageId]);
  if (vc.state !== "ok") return null;
  const hit = vc.data.find((v) => v.old_snapshot_id === a.id && v.new_snapshot_id === b.id);
  if (!hit) return <p className="mt-4 text-xs text-ink-muted">No pixel diff is stored for this exact pair. Pixel diffs are computed between consecutive snapshots after each run.</p>;
  return (
    <div className="mt-6">
      <div className="mb-2 flex flex-wrap items-center gap-3">
        <p className="label-code">Pixel diff · highlighted regions</p>
        <Badge tone={hit.significant ? "evidence" : "neutral"}>{hit.changed_pct.toFixed(2)}% of pixels changed</Badge>
        <span className="font-mono text-2xs text-ink-muted">{hit.regions.length} region(s)</span>
      </div>
      {/* eslint-disable-next-line @next/next/no-img-element -- API-served diff image */}
      <img src={urls.visualDiffImage(hit.id)} alt={`Pixel diff between #${a.id} and #${b.id}, changed regions highlighted`} className="w-full rounded-md border border-line" />
    </div>
  );
}

function TextDiff({ lines }: { lines: string[] }) {
  const body = lines.filter((l) => !l.startsWith("---") && !l.startsWith("+++"));
  if (!body.length) return <p className="text-sm text-ink-muted">The cleaned text is identical: same SHA-256, so the model was not called.</p>;
  return (
    <pre className="max-h-[520px] overflow-auto rounded-md border border-line bg-ground py-2 font-mono text-[0.75rem] leading-5">
      {body.map((l, i) => (
        <div key={i} className={cn("px-3", l.startsWith("+") && "bg-added/10 text-added", l.startsWith("-") && "bg-removed/10 text-removed", l.startsWith("@@") && "mt-1 text-ink-faint")}>
          {l || " "}
        </div>
      ))}
    </pre>
  );
}

function DiffChanges({ diff, a, b }: { diff: Diff; a: Snapshot; b: Snapshot }) {
  const show = useEvidence();
  const [open, setOpen] = useState<Record<number, boolean>>({});
  const list = useRef<HTMLDivElement>(null);
  useStaggerIn(list, ".rw-diff-row, .rw-diff-verdict", `${diff.old}-${diff.new}-${diff.mode}`);
  const meaningful = diff.changes.filter((c) => c.change_type !== "No meaningful change");
  if (!meaningful.length) {
    return (
      <div ref={list}><div className="rw-diff-verdict rounded-md border border-line bg-ground p-4">
        <ChangeTag type="No meaningful change" />
        <p className="mt-2 text-sm text-ink-muted">
          {a.content_hash === b.content_hash ? "The page text is byte-identical (same hash)." : "The text differs, but only in formatting, ordering or wording the detector treats as the same items."}
          {diff.changes.length ? ` ${diff.changes.length} item(s) were matched as unchanged.` : ""}
        </p>
      </div></div>
    );
  }
  const sorted = [...meaningful].sort((x, y) => TYPE_ORDER.indexOf(x.change_type) - TYPE_ORDER.indexOf(y.change_type));
  return (
    <div ref={list}>
      <div className="mb-3 flex flex-wrap gap-2">
        {TYPE_ORDER.slice(0, 4).map((t) => {
          const n = meaningful.filter((c) => c.change_type === t).length;
          return n ? <span key={t} className="inline-flex items-center gap-1.5"><ChangeTag type={t} /><span className="font-mono text-xs tnum">{n}</span></span> : null;
        })}
      </div>
      <ul className="divide-y divide-line rounded-md border border-line">
        {sorted.map((c, i) => (
          <li key={i} className="rw-diff-row t-acc" data-open={open[i] ? "true" : "false"}>
            <button type="button" onClick={() => setOpen((o) => ({ ...o, [i]: !o[i] }))} aria-expanded={!!open[i]}
              className="flex w-full flex-wrap items-center gap-3 px-3 py-2.5 text-left hover:bg-raised/50">
              <ChangeTag type={c.change_type} />
              <span className="label-code">{fieldLabel(c.field)}</span>
              <span className="min-w-0 flex-1 truncate text-sm">{c.item_key}</span>
              <SeverityBadge level={c.impact_severity} />
              {c.source_type && c.source_type !== "web_page" ? <LaneBadge type={c.source_type} /> : null}
              {c.price_old != null && c.price_new != null ? <PriceDelta from={c.price_old} to={c.price_new} /> : null}
              {c.similarity != null ? <span className="font-mono text-2xs text-ink-muted">sim {c.similarity.toFixed(3)}</span> : null}
              <span className="t-acc-chevron text-ink-faint" aria-hidden>
                <svg width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="M4 6 L8 10 L12 6" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" /></svg>
              </span>
            </button>
            <div className="t-acc-panel">
              <div className="t-acc-panel-inner">
                <div className="grid gap-2 px-3 pb-3 md:grid-cols-2">
                  {(c.before_snippet ?? c.old_evidence) ? <EvidenceClipping excerpt={(c.before_snippet ?? c.old_evidence)!} url={`before · A #${a.id}`} fetchedAt={fmtDate(a.fetched_at)} /> : <p className="rounded-sm border border-dashed border-line px-3 py-2 text-xs text-ink-faint">Not in A</p>}
                  {(c.after_snippet ?? c.new_evidence) ? <EvidenceClipping excerpt={(c.after_snippet ?? c.new_evidence)!} url={`after · B #${b.id}`} fetchedAt={fmtDate(b.fetched_at)} /> : <p className="rounded-sm border border-dashed border-line px-3 py-2 text-xs text-ink-faint">Not in B</p>}
                  {c.confidence_score != null ? <p className="font-mono text-2xs text-ink-muted md:col-span-2">confidence score {c.confidence_score.toFixed(2)} · lane {c.source_type ?? "web_page"}</p> : null}
                  <div className="flex gap-3 md:col-span-2">
                    {c.old_evidence ? <button type="button" className="text-xs text-signal hover:underline" onClick={() => show({ snapshotId: a.id, excerpt: c.old_evidence, title: "Evidence in A" })}>Show in A’s page text</button> : null}
                    {c.new_evidence ? <button type="button" className="text-xs text-signal hover:underline" onClick={() => show({ snapshotId: b.id, excerpt: c.new_evidence, title: "Evidence in B" })}>Show in B’s page text</button> : null}
                  </div>
                </div>
              </div>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function HistoryView() {
  const { pageId } = useParams<{ pageId: string }>();
  const pid = Number(pageId);
  const params = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const { epoch, companyName } = useApp();
  const snaps = useResource(() => api.snapshots(pid), [pid, epoch]);
  const [mode, setMode] = useState<"hybrid" | "rule">("hybrid");
  const [view, setView] = useState<"changes" | "text" | "visual">("changes");

  const asc = useMemo(() => (snaps.state === "ok" ? [...snaps.data].reverse() : []), [snaps]);
  const usable = asc.map((s, i) => (s.profile ? i : -1)).filter((i) => i >= 0);
  const idxOf = (id: string | null) => (id ? asc.findIndex((s) => s.id === Number(id)) : -1);
  let b = idxOf(params.get("new"));
  if (b < 0) b = usable[usable.length - 1] ?? -1;
  let a = idxOf(params.get("old"));
  if (a < 0) { // default: the latest earlier version whose text differs (the last real change), else the previous one
    const earlier = [...usable].reverse().filter((i) => i < b);
    a = earlier.find((i) => asc[i].content_hash !== asc[b]?.content_hash) ?? earlier[0] ?? b;
  }

  const pick = (side: "a" | "b", i: number) => {
    const p = new URLSearchParams(params.toString());
    if (!asc[i]?.profile) return;
    if (side === "b") { p.set("new", String(asc[i].id)); if (a >= i) { const prev = [...usable].reverse().find((j) => j < i); p.set("old", String(asc[prev ?? i].id)); } }
    else p.set("old", String(asc[i].id));
    router.replace(`${path}?${p.toString()}`, { scroll: false });
  };
  const swap = () => { const p = new URLSearchParams(params.toString()); p.set("old", String(asc[b].id)); p.set("new", String(asc[a].id)); router.replace(`${path}?${p}`, { scroll: false }); };

  const A = asc[a], B = asc[b];
  const diff = useResource(() => (A && B ? api.diff(A.id, B.id, mode) : Promise.resolve({ ok: false as const, error: "Pick two snapshots" })), [A?.id, B?.id, mode]);
  const page = useResource(() => api.changes({ page_id: pid }), [pid]);
  const companyId = page.state === "ok" ? page.data[0]?.company_id : undefined;

  if (snaps.state === "loading") return <LoadingBlock rows={5} />;
  if (snaps.state === "error") return <ErrorState error={snaps.error} onRetry={snaps.reload} />;
  if (!asc.length) return <Empty title="No snapshots for this page yet" action={<Link href="/competitors" className="text-signal">Run it from Competitors →</Link>}>A snapshot is stored every time the page is collected, including failures with their reason.</Empty>;

  return (
    <div>
      <Crumb href="/history">All tracked pages</Crumb>
      <PageHeader code={`History · page #${pid}${companyId ? ` · ${companyName(companyId)}` : ""}`} title={asc[asc.length - 1].title ?? host(asc[0].url)}
        lead={<a href={asc[0].url} target="_blank" rel="noreferrer" className="font-mono text-sm hover:text-ink">{asc[0].url}</a>}
        actions={<>
          <div role="radiogroup" aria-label="Detection mode" className="inline-flex h-9 rounded-md border border-line-strong p-0.5">
            {(["hybrid", "rule"] as const).map((m) => <button key={m} type="button" role="radio" aria-checked={mode === m} onClick={() => setMode(m)} className={cn("rounded-[3px] px-2.5 text-xs", mode === m ? "bg-raised text-ink" : "text-ink-muted")}>{m === "hybrid" ? "Hybrid (semantic)" : "Rule only"}</button>)}
          </div>
          <Button size="sm" onClick={swap} disabled={a === b}><ArrowLeftRight /> Swap A/B</Button>
        </>} />

      <Panel code="Timeline" title="Snapshots" className="mb-6">
        <Timeline snaps={asc} a={a} b={b} onPick={pick} />
      </Panel>

      {A && B ? (
        <div className="mb-4 grid gap-3 sm:grid-cols-2">
          {[["A", A], ["B", B]].map(([k, s]) => {
            const snap = s as Snapshot;
            return (
              <div key={k as string} className="min-w-0 rounded-lg border border-line bg-surface p-3">
                <div className="flex items-center gap-2"><Badge tone={k === "A" ? "evidence" : "signal"}>{k as string}</Badge><span className="font-mono text-xs">#{snap.id}</span><Badge>{snap.status}</Badge><LaneBadge type={snap.source_type} /></div>
                <p className="mt-1.5 text-sm">{fmtDate(snap.fetched_at, true)}</p>
                <p className="mt-0.5 truncate font-mono text-2xs text-ink-muted">sha256 {snap.content_hash?.slice(0, 16)}… · {snap.model_id ?? "no model"} · {snap.prompt_version}/{snap.schema_version}</p>
              </div>
            );
          })}
        </div>
      ) : null}

      <Tabs label="Comparison view" value={view} onChange={setView}
        tabs={[{ key: "changes", label: "Changes", count: diff.state === "ok" ? diff.data.changes.filter((c) => c.change_type !== "No meaningful change").length : undefined }, { key: "text", label: "Text diff" }, { key: "visual", label: "Visual before / after" }]} />
      <div className="mt-4" role="tabpanel">
        {a === b ? <p className="text-sm text-ink-muted">A and B are the same snapshot. Pick another point on the timeline.</p> : (
          <Load r={diff} rows={3}>
            {(d) => view === "changes" ? <DiffChanges diff={d} a={A} b={B} /> : view === "text" ? <TextDiff lines={d.text_diff} /> : <><VisualSlider a={A} b={B} /><PixelDiff pageId={pid} a={A} b={B} /></>}
          </Load>
        )}
      </div>
    </div>
  );
}
