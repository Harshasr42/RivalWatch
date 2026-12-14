"use client";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useRef } from "react";
import { useStaggerIn } from "@/components/motion/hooks";
import { useApp } from "@/components/rw/app-context";
import { useEvidence } from "@/components/rw/evidence";
import { ChangeRow, MoveCard, useReviewList } from "@/components/rw/items";
import { RealEmpty } from "@/components/rw/onboarding";
import { Empty, Kbd, Load, LinkButton, PageHeader, Tabs, inputCls } from "@/components/rw/ui";
import { api } from "@/lib/api";
import { fieldLabel } from "@/lib/format";
import type { Change, Move } from "@/lib/types";
import { useResource, type Resource } from "@/lib/use-resource";
import { cn } from "@/lib/utils";

type Tab = "moves" | "changes";
const STATUSES = ["pending", "confirmed", "rejected", "all"] as const;

function MovesList({ r, status }: { r: Resource<Move[]>; status: string }) {
  const show = useEvidence();
  const items = r.state === "ok" ? r.data.filter((m) => status === "all" || m.review_status === status) : [];
  const ul = useRef<HTMLUListElement>(null);
  useStaggerIn(ul, ".rw-item", `${r.state}-${status}`);
  const list = useReviewList({
    items,
    review: async (id, a) => {
      const res = await api.reviewMove(id, a);
      if (!res.ok) return res.error;
      if (r.state === "ok") r.setData((xs) => xs.map((x) => (x.id === id ? res.data : x)));
      return null;
    },
    onEvidence: (m) => {  // first piece of evidence that points into a stored page capture
      const e = m.evidence.map((x) => ({ x, snapshotId: x.kind === "profile" ? x.ref_id : x.snapshot_id })).find((y) => y.snapshotId);
      if (e) show({ snapshotId: e.snapshotId!, excerpt: e.x.excerpt, title: m.so_what });
    },
  });
  return (
    <Load r={r} rows={4} empty={(all) => items.length ? null : !all.length ? (
      <RealEmpty title="No moves yet" action={<LinkButton href="/competitors" variant="primary">Run a competitor</LinkButton>}>
        Run #1 stores a baseline snapshot. Moves appear when Run #2 (or a Manual Snapshot) finds a meaningful diff against it, and only if the evidence gate passes.
      </RealEmpty>
    ) : (
      <Empty title={status === "pending" ? "No moves waiting for review" : `No ${status === "all" ? "" : status} moves`}>
        Moves come from detected changes and external news. The LLM proposes, an evidence gate decides, and weak evidence is never shown.
      </Empty>
    )}>
      {() => (
        <ul ref={ul} className="space-y-3">
          {items.map((m, i) => (
            <li key={m.id} onClick={() => list.setFocus(i)}>
              <MoveCard move={m} focused={i === list.focus} busy={list.busy === m.id} fresh={list.fresh === m.id} onReview={(a) => list.act(m.id, a)} />
            </li>
          ))}
        </ul>
      )}
    </Load>
  );
}

function ChangesList({ r, status }: { r: Resource<Change[]>; status: string }) {
  const show = useEvidence();
  const items = r.state === "ok" ? r.data : [];
  const ul = useRef<HTMLUListElement>(null);
  useStaggerIn(ul, ".rw-item", `${r.state}-${status}`);
  const patch = (c: Change) => r.state === "ok" && r.setData((xs) => xs.map((x) => (x.id === c.id ? { ...x, ...c } : x)));
  const list = useReviewList({
    items,
    review: async (id, a) => { const res = await api.reviewChange(id, a); if (!res.ok) return res.error; patch(res.data); return null; },
    undo: async (id) => { const res = await api.undoChange(id); if (!res.ok) return res.error; patch(res.data); return null; },
    onEvidence: (c) => show({ snapshotId: c.new_evidence ? c.new_snapshot_id : c.old_snapshot_id, excerpt: c.new_evidence ?? c.old_evidence, title: `${fieldLabel(c.field)}: ${c.item_key}` }),
  });
  return (
    <Load r={r} rows={4} empty={(xs) => xs.length ? null : status === "all" ? (
      <RealEmpty title="No changes detected yet" action={<LinkButton href="/competitors" variant="primary">Run a competitor</LinkButton>}>
        Changes appear when Run #2 (or a Manual Snapshot) is compared with the first snapshot of a page.
      </RealEmpty>
    ) : (
      <Empty title={status === "pending" ? "Review queue is clear" : "Nothing here"}>
        Added, Removed and Modified changes wait here for a human decision. Reworded changes to the value proposition or target market are queued at low priority. Formatting-only changes are never shown.
      </Empty>
    )}>
      {() => (
        <ul ref={ul} className="space-y-3">
          {items.map((c, i) => (
            <li key={c.id} onClick={() => list.setFocus(i)}>
              <ChangeRow change={c} focused={i === list.focus} busy={list.busy === c.id} fresh={list.fresh === c.id} onReview={(a) => list.act(c.id, a)} />
            </li>
          ))}
        </ul>
      )}
    </Load>
  );
}

export default function MovesView() {
  const params = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const { epoch, companies } = useApp();
  const tab = (params.get("tab") as Tab) ?? "moves";
  const status = params.get("status") ?? "pending";
  const company = params.get("company") ? Number(params.get("company")) : undefined;
  const set = (k: string, v: string | null) => {
    const p = new URLSearchParams(params.toString());
    if (v == null || v === "") p.delete(k); else p.set(k, v);
    router.replace(`${path}?${p.toString()}`, { scroll: false });
  };

  const moves = useResource(() => api.moves({ company_id: company }), [epoch, company]);
  const changes = useResource(() => api.changes({ status: status === "all" ? undefined : status, company_id: company, meaningful: true }), [epoch, company, status]);

  return (
    <div>
      <PageHeader code="Understand · moves feed" title="Moves"
        lead={<>Strategic moves (why it matters) and the website changes behind them (what changed). Confirm or reject each. Keys: <Kbd>j</Kbd> <Kbd>k</Kbd> to move, <Kbd>c</Kbd> confirm, <Kbd>r</Kbd> reject, <Kbd>e</Kbd> evidence{tab === "changes" ? <>, <Kbd>u</Kbd> undo</> : null}.</>} />
      <div className="mb-5 flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
        <Tabs label="Feed" value={tab} onChange={(k) => set("tab", k === "moves" ? null : k)}
          tabs={[
            { key: "moves", label: "Strategic moves", count: moves.state === "ok" ? moves.data.filter((m) => m.review_status === "pending").length : undefined },
            { key: "changes", label: "Website changes", count: changes.state === "ok" && status === "pending" ? changes.data.length : undefined },
          ]} />
        <div className="flex flex-wrap gap-2">
          <div role="radiogroup" aria-label="Review status" className="inline-flex h-9 rounded-md border border-line-strong p-0.5">
            {STATUSES.map((s) => (
              <button key={s} type="button" role="radio" aria-checked={status === s} onClick={() => set("status", s === "pending" ? null : s)}
                className={cn("rounded-[3px] px-2.5 text-xs capitalize transition-colors", status === s ? "bg-raised text-ink" : "text-ink-muted hover:text-ink")}>{s}</button>
            ))}
          </div>
          <label className="sr-only" htmlFor="company-filter">Company</label>
          <select id="company-filter" value={company ?? ""} onChange={(e) => set("company", e.target.value || null)} className={cn(inputCls, "w-44")}>
            <option value="">All companies</option>
            {companies.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </div>
      </div>
      <div role="tabpanel">{tab === "moves" ? <MovesList r={moves} status={status} /> : <ChangesList r={changes} status={status} />}</div>
    </div>
  );
}
