"use client";
// Signature: price-move ticker. Every entry is a detected pricing change (old → new, %), linked to its diff.
import Link from "next/link";
import type { Change } from "@/lib/types";
import { useApp } from "./app-context";
import { PriceDelta } from "./signals";

export function PriceTicker({ changes }: { changes: Change[] }) {
  const { companyName } = useApp();
  const moves = changes.filter((c) => c.price_old != null && c.price_new != null && c.price_old !== c.price_new).slice(0, 12);
  if (!moves.length) return null;
  const row = (dup: boolean) => (
    <div className="flex shrink-0 gap-10 pr-10" aria-hidden={dup || undefined}>
      {moves.map((c) => (
        <Link key={`${dup}-${c.id}`} href={`/history/${c.page_id}?old=${c.old_snapshot_id}&new=${c.new_snapshot_id}`} tabIndex={dup ? -1 : undefined}
          className="inline-flex items-baseline gap-2 whitespace-nowrap text-xs hover:text-signal">
          <span className="font-mono uppercase tracking-[0.06em] text-ink-muted">{companyName(c.company_id)}</span>
          <span>{c.item_key}</span>
          <PriceDelta from={c.price_old!} to={c.price_new!} />
        </Link>
      ))}
    </div>
  );
  return (
    <div className="rw-ticker relative overflow-hidden rounded-md border border-line bg-surface py-2" role="region" aria-label="Recent price moves">
      <span className="absolute inset-y-0 left-0 z-10 flex items-center bg-surface pl-3 pr-2 label-code text-evidence after:absolute after:inset-y-0 after:left-full after:w-8 after:bg-gradient-to-r after:from-surface after:to-transparent after:content-['']">Price moves</span>
      <div className="rw-ticker-track flex w-max pl-32">{row(false)}{moves.length > 2 ? row(true) : null}</div>
    </div>
  );
}
