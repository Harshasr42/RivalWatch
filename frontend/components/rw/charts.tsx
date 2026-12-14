"use client";
// Chart kit (dataviz skill rules): one axis, thin marks, recessive grid, hover by default, table view always available,
// direct labels, text in text tokens. Palette: --rw-viz-1..5 (validated per mode).
import { useRef, useState, type ReactNode } from "react";
import { gsap, MQ, useGSAP } from "@/components/motion/gsap";
import { useBarsIn } from "@/components/motion/hooks";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Table2, TrendingUp } from "lucide-react";
import { cn } from "@/lib/utils";

export const VIZ = ["var(--rw-viz-1)", "var(--rw-viz-2)", "var(--rw-viz-3)", "var(--rw-viz-4)", "var(--rw-viz-5)"];

/** Frame: title, optional legend, chart ↔ table toggle (the accessible view of the same data). */
export function ChartFrame({ title, legend, table, children, className }: { title: string; legend?: ReactNode; table: ReactNode; children: ReactNode; className?: string }) {
  const [asTable, setAsTable] = useState(false);
  return (
    <figure className={cn("min-w-0", className)}>
      <figcaption className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm font-medium">{title}</span>
        <span className="flex items-center gap-3">
          {legend}
          <button type="button" onClick={() => setAsTable((v) => !v)} aria-pressed={asTable}
            className="rw-press inline-flex h-7 items-center gap-1.5 rounded-md border border-line px-2 text-xs text-ink-muted hover:text-ink">
            {asTable ? <TrendingUp className="size-3.5" /> : <Table2 className="size-3.5" />}{asTable ? "Chart" : "Table"}
          </button>
        </span>
      </figcaption>
      {asTable ? <div className="overflow-x-auto">{table}</div> : children}
    </figure>
  );
}

export function DataTable({ head, rows }: { head: string[]; rows: (string | number)[][] }) {
  return (
    <table className="w-full text-sm">
      <thead><tr className="border-b border-line">{head.map((h) => <th key={h} scope="col" className="py-1.5 pr-4 text-left label-code font-normal">{h}</th>)}</tr></thead>
      <tbody>{rows.map((r, i) => <tr key={i} className="border-b border-line last:border-0">{r.map((c, j) => <td key={j} className={cn("py-1.5 pr-4", typeof c === "number" && "font-mono tnum")}>{c}</td>)}</tr>)}</tbody>
    </table>
  );
}

const axisTick = { fill: "var(--rw-muted)", fontSize: 11, fontFamily: "var(--font-mono)" };

function TipBox({ title, rows }: { title: string; rows: [string, ReactNode][] }) {
  return (
    <div className="rounded-md border border-line-strong bg-raised px-3 py-2 text-xs shadow-[var(--rw-shadow)]">
      <p className="mb-1 font-mono text-ink-muted">{title}</p>
      {rows.map(([k, v]) => <p key={k} className="flex justify-between gap-4"><span className="text-ink-muted">{k}</span><span className="font-mono tnum text-ink">{v}</span></p>)}
    </div>
  );
}

/** Single-series change over time (area, 2px line, crosshair tooltip). */
export function TrendArea({ data, x, y, label, height = 200, format = (v: number) => String(v) }: {
  data: Record<string, string | number>[]; x: string; y: string; label: string; height?: number; format?: (v: number) => string;
}) {
  const box = useRef<HTMLDivElement>(null);
  useGSAP(() => {
    const mm = gsap.matchMedia();
    mm.add(MQ.motion, () => { gsap.from(box.current, { opacity: 0, y: 8, duration: 0.6, ease: "power3.out" }); });
    return () => mm.revert();
  }, { scope: box });
  return (
    <div ref={box} style={{ height }} className="rw-chart">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -16 }}>
          <defs>
            <linearGradient id={`fill-${y}`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--rw-viz-1)" stopOpacity={0.28} />
              <stop offset="100%" stopColor="var(--rw-viz-1)" stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid vertical={false} stroke="var(--rw-line)" strokeDasharray="2 4" />
          <XAxis dataKey={x} tick={axisTick} tickLine={false} axisLine={{ stroke: "var(--rw-line-strong)" }} minTickGap={24} />
          <YAxis tick={axisTick} tickLine={false} axisLine={false} allowDecimals={false} width={40} />
          <Tooltip cursor={{ stroke: "var(--rw-line-strong)", strokeWidth: 1 }}
            content={({ active, payload, label: l }) => active && payload?.length ? <TipBox title={String(l)} rows={[[label, format(Number(payload[0].value))]]} /> : null} />
          <Area type="monotone" dataKey={y} name={label} stroke="var(--rw-viz-1)" strokeWidth={2} fill={`url(#fill-${y})`}
            dot={false} activeDot={{ r: 4, stroke: "var(--rw-surface)", strokeWidth: 2, fill: "var(--rw-viz-1)" }} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

/** Horizontal metric bars 0–1 with an optional min–max whisker (k draws) and a direct value label. */
export function MetricBars({ items, max = 1, format = (v: number) => v.toFixed(3) }: {
  items: { label: string; value: number; min?: number; max?: number; note?: string; color?: string }[]; max?: number; format?: (v: number) => string;
}) {
  const list = useRef<HTMLUListElement>(null);
  useBarsIn(list, items.length);
  return (
    <ul ref={list} className="space-y-2.5">
      {items.map((it, i) => {
        const w = Math.max(0, Math.min(1, it.value / max));
        return (
          <li key={it.label} className="rw-bar group grid grid-cols-[minmax(0,9rem)_1fr_auto] items-center gap-3" style={{ ["--i" as string]: i }} title={it.note}>
            <span className="truncate text-xs text-ink-muted">{it.label}</span>
            <span className="relative h-2.5 rounded-r-[4px] bg-line/60">
              <span className="rw-bar-fill absolute inset-y-0 left-0 rounded-r-[4px]" style={{ width: `${w * 100}%`, background: it.color ?? "var(--rw-viz-1)" }} />
              {it.min != null && it.max != null && it.max > it.min ? (
                <span aria-hidden className="absolute top-1/2 h-3.5 -translate-y-1/2 border-x border-ink" style={{ left: `${(it.min / max) * 100}%`, width: `${((it.max - it.min) / max) * 100}%` }} />
              ) : null}
            </span>
            <span className="font-mono text-xs tnum">{format(it.value)}{it.min != null && it.max != null && it.max !== it.min ? <span className="text-ink-faint"> ({format(it.min)}–{format(it.max)})</span> : null}</span>
          </li>
        );
      })}
    </ul>
  );
}

export function Legend({ items }: { items: { label: string; color: string }[] }) {
  return (
    <span className="flex flex-wrap items-center gap-3">
      {items.map((i, n) => <span key={`${n}-${i.label}`} className="inline-flex items-center gap-1.5 text-xs text-ink-muted"><span className="size-2.5 rounded-[2px]" style={{ background: i.color }} />{i.label}</span>)}
    </span>
  );
}
