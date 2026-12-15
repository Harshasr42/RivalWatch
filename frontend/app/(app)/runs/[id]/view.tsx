"use client";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { gsap, MQ, useGSAP } from "@/components/motion/gsap";
import { FastForward, Pause, Play, RotateCcw } from "lucide-react";
import { useApp } from "@/components/rw/app-context";
import { Badge, Button, Crumb, ErrorState, LoadingBlock, PageHeader, Panel, Stat } from "@/components/rw/ui";
import { api, streamRun } from "@/lib/api";
import { fmtDate, host } from "@/lib/format";
import { applyEvent, emptyRun, STEPS, viewFor, type Cell, type PageLane, type RunModel, type RunView } from "@/lib/run-model";
import type { Run, RunEvent, Snapshot } from "@/lib/types";
import { cn } from "@/lib/utils";

const CELL: Record<Cell, string> = {
  idle: "border-line bg-ground text-ink-faint",
  active: "rw-cell-active border-signal bg-signal-wash text-signal",
  done: "border-signal/50 bg-signal/15 text-ink",
  skipped: "border-dashed border-line-strong bg-transparent text-ink-faint",
  warn: "border-evidence/60 bg-evidence/15 text-ink",
  failed: "border-removed/60 bg-removed/15 text-removed",
};
const GLYPH: Record<Cell, string> = { idle: "·", active: "●", done: "✓", skipped: "—", warn: "↻", failed: "✕" };

function Lane({ lane, index }: { lane: PageLane; index: number }) {
  const final = lane.status;
  const root = useRef<HTMLLIElement>(null);
  const prev = useRef<Record<string, Cell> | null>(null);
  const sig = STEPS.map((s) => lane.cells[s.key]).join(",");
  // Step animation: a lane rises in when its page starts; each cell pops as its state changes (transform/opacity only).
  useGSAP(() => {
    if (!matchMedia(MQ.motion).matches) { prev.current = lane.cells; return; }
    const cells = gsap.utils.toArray<HTMLElement>(".rw-cell", root.current);
    if (!prev.current) gsap.from(root.current, { opacity: 0, y: 8, duration: 0.35, ease: "power3.out" });
    else STEPS.forEach((s, i) => {
      if (prev.current![s.key] !== lane.cells[s.key] && lane.cells[s.key] !== "idle") {
        gsap.fromTo(cells[i], { scale: 0.86 }, { scale: 1, duration: 0.45, ease: "back.out(2.2)", overwrite: true });
      }
    });
    prev.current = lane.cells;
  }, { scope: root, dependencies: [sig] });
  return (
    <li ref={root} className="rw-lane grid gap-3 border-t border-line py-3 first:border-t-0 lg:grid-cols-[220px_minmax(0,1fr)] lg:items-center" style={{ ["--i" as string]: index }}>
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <Badge>{lane.kind ?? "page"}</Badge>
          {final ? <Badge tone={final === "ok" ? "signal" : final === "unchanged" || final === "skipped" ? "neutral" : final === "robots_blocked" || final === "blocked_by_site" ? "evidence" : "removed"}>{final.replaceAll("_", " ")}</Badge> : null}
        </div>
        <p className="mt-1 truncate font-mono text-xs" title={lane.url ?? undefined}>{lane.url ? host(lane.url) : `page #${lane.pageId}`}</p>
        <p className="mt-0.5 truncate text-2xs text-ink-muted" aria-live="polite">{lane.note ?? "waiting"}</p>
      </div>
      <ol className="grid grid-cols-8 gap-1" aria-label={`Algorithm steps for ${lane.url ?? lane.pageId}`}>
        {STEPS.map((s, i) => {
          const c = lane.cells[s.key];
          return (
            <li key={s.key} title={`${s.label}: ${c}`} aria-label={`${s.label}: ${c}`}
              className={cn("rw-cell relative flex h-11 flex-col items-center justify-center rounded-md border transition-[background-color,border-color,color] duration-[var(--duration-fast)]", CELL[c])}>
              <span className="font-mono text-2xs opacity-70 tnum">{String(i + 1).padStart(2, "0")}</span>
              <span aria-hidden className="font-mono text-sm leading-none">{i === 6 && lane.meaningful != null && c === "done" ? lane.meaningful : GLYPH[c]}</span>
            </li>
          );
        })}
      </ol>
    </li>
  );
}

function StepLegend({ model }: { model: RunModel }) {
  const lanes = Object.values(model.lanes);
  return (
    <ol className="grid grid-cols-2 gap-2 sm:grid-cols-4 xl:grid-cols-8">
      {STEPS.map((s, i) => {
        const n = (st: Cell) => lanes.filter((l) => l.cells[s.key] === st).length;
        const active = n("active") > 0;
        return (
          <li key={s.key} className={cn("rounded-md border p-3 transition-colors duration-[var(--duration-fast)]", active ? "border-signal bg-signal-wash" : "border-line bg-surface")} title={s.desc}>
            <p className="label-code"><span className="text-signal">{String(i + 1).padStart(2, "0")}</span> {s.label}</p>
            <p className="mt-1 font-mono text-sm tnum">{n("done") + n("warn")}<span className="text-ink-faint">/{lanes.length || "—"}</span></p>
            <p className="mt-0.5 font-mono text-2xs text-ink-muted tnum">
              {n("skipped") ? `${n("skipped")} skipped` : ""}{n("warn") ? ` ${n("warn")} retried` : ""}{n("failed") ? ` ${n("failed")} failed` : ""}{!n("skipped") && !n("warn") && !n("failed") ? " " : ""}
            </p>
          </li>
        );
      })}
    </ol>
  );
}

export default function LiveRunView() {
  const { id } = useParams<{ id: string }>();
  const replayParam = useSearchParams().get("replay");
  const runId = Number(id);
  const { companyName, toast, epoch } = useApp();
  const [run, setRun] = useState<(Run & { snapshots: Snapshot[] }) | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [mode, setMode] = useState<RunView | null>(null);
  const [cursor, setCursor] = useState(0); // replay: events applied so far
  const [playing, setPlaying] = useState(true);
  const [speed, setSpeed] = useState(1);
  const logRef = useRef<HTMLOListElement>(null);

  // Load the run; live runs stream over SSE with a database check as backstop, finished runs open at their final state.
  useEffect(() => {
    let live = true;
    let stop: (() => void) | undefined;
    let poll: ReturnType<typeof setInterval> | undefined;
    const settle = async (view: RunView) => { // finished (or replay requested): stored log + final run row
      stop?.(); clearInterval(poll);
      const [again, log] = await Promise.all([api.run(runId), api.runlog(runId, 2000)]);
      if (!live) return;
      if (again.ok) setRun(again.data);
      if (!log.ok) { setErr(log.error); return; }
      const ordered = [...log.data].sort((a, b) => (a.id ?? 0) - (b.id ?? 0));
      setEvents(ordered);
      setMode(view);
      setCursor(view === "replay" && !matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : ordered.length);
    };
    (async () => {
      const r = await api.run(runId);
      if (!live) return;
      if (!r.ok) { setErr(r.error); return; }
      setRun(r.data);
      const view = viewFor(r.data.status, !!replayParam);
      if (view !== "live") { await settle(view); return; }
      setMode("live");
      let closed = false;
      const finish = () => { if (!closed) { closed = true; toast("Run finished"); void settle("done"); } };
      stop = streamRun(runId, (e) => setEvents((x) => [...x, e]), finish, (m) => toast(m, "error"));
      poll = setInterval(async () => { // the stream can stall behind a proxy: the stored status is the truth
        const again = await api.run(runId);
        if (live && again.ok && again.data.status !== "running") finish();
      }, 2000);
    })();
    return () => { live = false; stop?.(); clearInterval(poll); };
  }, [runId, replayParam, toast, epoch]);

  // Replay pacing.
  useEffect(() => {
    if (mode !== "replay" || !playing || cursor >= events.length) return;
    const t = setTimeout(() => setCursor((c) => c + 1), 260 / speed);
    return () => clearTimeout(t);
  }, [mode, playing, cursor, events.length, speed]);

  const shown = mode === "replay" ? events.slice(0, cursor) : events;
  const model = useMemo(() => {
    const m = shown.reduce(applyEvent, emptyRun());
    for (const s of run?.snapshots ?? []) { // known pages: show their URL before their first event arrives
      const l = m.lanes[s.page_id];
      if (l && !l.url) m.lanes[s.page_id] = { ...l, url: s.url };
    }
    return m;
  }, [shown, run]);

  useEffect(() => { logRef.current?.lastElementChild?.scrollIntoView({ block: "nearest" }); }, [shown.length]);

  if (err) return <ErrorState error={err} />;
  if (!run || !mode) return <LoadingBlock rows={6} label="Loading run" />;

  const finished = model.done || mode === "done" || (mode === "replay" && cursor >= events.length);
  const stats = model.stats ?? (finished ? run.stats : null);
  const lanes = model.order.map((pid) => model.lanes[pid]).filter(Boolean);

  return (
    <div>
      <Crumb href="/runs">All runs</Crumb>
      <PageHeader code={`Run #${run.id} · ${run.trigger}${run.attempt ? ` · retry ${run.attempt}` : ""}`}
        title={<>{finished ? `Run #${run.id}` : "Live run"} · {run.company_id == null ? companyName(null) : <Link href={`/competitors/${run.company_id}`} className="hover:text-signal">{companyName(run.company_id)}</Link>}</>}
        lead={mode === "live"
          ? "Streaming from the pipeline over SSE. Each page moves through the paper’s algorithm, and a failure on one page never stops the run."
          : mode === "done" ? `Finished ${fmtDate(run.finished_at ?? run.started_at, true)}. Final state of every page, from the recorded run log.`
          : `Replay of the recorded run log from ${fmtDate(run.started_at, true)}. These are the events the pipeline stored; nothing is simulated.`}
        actions={mode === "replay" ? (
          <>
            <Button size="sm" onClick={() => setPlaying((p) => !p)} aria-label={playing ? "Pause replay" : "Play replay"} disabled={cursor >= events.length}>{playing ? <Pause /> : <Play />}{playing ? "Pause" : "Play"}</Button>
            <Button size="sm" onClick={() => setSpeed((s) => (s >= 4 ? 1 : s * 2))} aria-label="Replay speed"><FastForward /> {speed}×</Button>
            <Button size="sm" onClick={() => setCursor(events.length)}>Skip to end</Button>
            <Button size="sm" variant="ghost" onClick={() => { setCursor(0); setPlaying(true); }} aria-label="Restart replay"><RotateCcw /></Button>
          </>
        ) : (
          <>
            <Badge tone={finished ? "neutral" : "signal"}>{finished ? run.status : "● live"}</Badge>
            {mode === "done" ? <Button size="sm" onClick={() => { setMode("replay"); setCursor(0); setPlaying(true); }}><RotateCcw /> Replay</Button> : null}
          </>
        )} />

      <div className="mb-4 h-1 overflow-hidden rounded-full bg-line" role="progressbar" aria-label="Run progress"
        aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round((lanes.filter((l) => l.cells.persist === "done").length / Math.max(1, model.total ?? lanes.length)) * 100)}>
        <div className="h-full origin-left bg-signal transition-transform duration-[var(--duration-fast)]" style={{ transform: `scaleX(${lanes.filter((l) => l.cells.persist === "done").length / Math.max(1, model.total ?? lanes.length)})` }} />
      </div>

      <StepLegend model={model} />

      <div className="mt-6 grid gap-6 xl:grid-cols-[minmax(0,1fr)_340px]">
        <Panel code="Pages" title={`${lanes.length}${model.total ? ` of ${model.total}` : ""} page(s)`}>
          {lanes.length ? (
            <>
              <div aria-hidden className="mb-1 hidden grid-cols-[220px_minmax(0,1fr)] gap-3 lg:grid">
                <span />
                <span className="grid grid-cols-8 gap-1">{STEPS.map((s) => <span key={s.key} className="truncate text-center font-mono text-2xs uppercase tracking-[0.04em] text-ink-faint">{s.label}</span>)}</span>
              </div>
              <ol>{lanes.map((l, i) => <Lane key={l.pageId} lane={l} index={i} />)}</ol>
              <p className="mt-3 flex flex-wrap gap-x-4 gap-y-1 font-mono text-2xs text-ink-faint">{(Object.keys(GLYPH) as Cell[]).map((k) => <span key={k}>{GLYPH[k]} {k}</span>)}<span>Compare cell shows the number of meaningful changes</span></p>
            </>
          )
            : <p className="text-sm text-ink-muted">{events.length ? "Starting…" : "Waiting for the first event…"}</p>}
        </Panel>
        <Panel code="Log" title="Event stream" bodyClass="p-0">
          <ol ref={logRef} className="max-h-[520px] overflow-y-auto px-4 py-3 font-mono text-2xs leading-5" aria-live="polite" aria-label="Run events">
            {shown.map((e, i) => (
              <li key={e.id ?? i} className={cn("rw-arrive border-l-2 pl-2", e.level === "error" ? "border-removed text-removed" : e.level === "warn" ? "border-evidence text-ink" : "border-line text-ink-muted")}>
                <span className="text-ink-faint">{(e.data?.step ?? "·").toString().padEnd(8, " ")}</span> {e.message}
              </li>
            ))}
          </ol>
        </Panel>
      </div>

      {finished && stats ? (
        <Panel className="rw-arrive mt-6" code="Result" title={`Run ${model.status ?? run.status}`}
          actions={stats.meaningful_changes ? <Link href={`/moves?tab=changes&company=${run.company_id}`} className="text-sm text-signal hover:underline">Review {stats.meaningful_changes} change(s) →</Link> : null}>
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4 lg:grid-cols-7">
            <Stat label="Attempted" value={stats.attempted} note={stats.skipped ? "server fetches" : undefined} />
            <Stat label="Extracted" value={stats.ok} tone="signal" />
            <Stat label="Unchanged" value={stats.unchanged} note="hash match" />
            <Stat label="Failed" value={stats.collection_failure + stats.extraction_failure} tone={stats.collection_failure + stats.extraction_failure ? "removed" : undefined} />
            <Stat label="Robots blocked" value={stats.robots_blocked} />
            {stats.blocked_by_site ? <Stat label="Blocked by site" value={stats.blocked_by_site} note="use browser capture" /> : null}
            {stats.skipped ? <Stat label="Skipped" value={stats.skipped} note="manual capture" /> : null}
            <Stat label="Model calls" value={stats.model_calls} note={`${stats.model_calls_saved} saved by hashing`} />
            <Stat label="Meaningful changes" value={stats.meaningful_changes} tone="evidence" />
          </div>
        </Panel>
      ) : null}
    </div>
  );
}
