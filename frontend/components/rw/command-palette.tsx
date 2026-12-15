"use client";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { Building2, CornerDownLeft, MessageSquareText, Moon, Play, RefreshCw, Search } from "lucide-react";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useSurface } from "@/components/motion/surface";
import { useApp } from "./app-context";
import { NAV } from "./nav";
import { setTheme } from "./theme-toggle";

type Item = { id: string; label: string; hint: string; group: string; icon: React.ComponentType<{ className?: string }>; run: () => void };

export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const router = useRouter();
  const { companies, workspace, switchWorkspace, toast } = useApp();
  const ref = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);

  const phase = useSurface(ref, open);
  useEffect(() => { if (open) requestAnimationFrame(() => input.current?.focus()); }, [open]);
  useEffect(() => { // Escape closes from anywhere while open, not only when the input has focus
    if (!open) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { e.preventDefault(); onClose(); } };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [open, onClose]);

  const items = useMemo<Item[]>(() => {
    const go = (href: string) => () => { onClose(); router.push(href); };
    const nav: Item[] = NAV.map((n) => ({ id: n.href, label: n.label, hint: n.desc, group: "Go to", icon: n.icon, run: go(n.href) }));
    const cosAsk: Item[] = companies.filter((c) => !c.is_baseline).flatMap((c) => [
      { id: `b${c.id}`, label: `Battlecard: ${c.name}`, hint: "Battlecards", group: "Companies", icon: Building2, run: go(`/battlecards?company=${c.id}`) },
      { id: `m${c.id}`, label: `Moves: ${c.name}`, hint: "Moves & review", group: "Companies", icon: Building2, run: go(`/moves?company=${c.id}`) },
    ]);
    const cos: Item[] = companies.map((c) => ({ id: `c${c.id}`, label: c.name, hint: c.is_baseline ? "Your company (baseline)" : c.base_url, group: "Companies", icon: Building2, run: go(`/competitors/${c.id}`) }));
    const actions: Item[] = [
      { id: "theme", label: "Toggle light / dark theme", hint: "Appearance", group: "Actions", icon: Moon,
        run: () => { setTheme(document.documentElement.dataset.theme === "light" ? "dark" : "light"); onClose(); } },
      { id: "ws", label: workspace?.active === "demo" ? "Switch to Live workspace" : "Switch to Sandbox workspace", hint: "Workspace", group: "Actions", icon: RefreshCw,
        run: () => { switchWorkspace(workspace?.active === "demo" ? "real" : "demo"); onClose(); } },
      { id: "brief", label: "Generate this week’s briefing", hint: "Briefings", group: "Actions", icon: Play,
        run: async () => { onClose(); const r = await api.createBriefing(7); if (r.ok) { toast("Briefing generated"); router.push(`/briefings?id=${r.data.id}`); } else toast(r.error, "error"); } },
      ...companies.filter((c) => !c.is_baseline).map((c) => ({ id: `run${c.id}`, label: `Run now: ${c.name}`, hint: "Collect → … → Persist, live", group: "Actions", icon: Play,
        run: async () => { onClose(); const r = await api.startRun(c.id); if (r.ok) router.push(`/runs/${r.data.run_id}`); else toast(r.error, "error"); } })),
    ];
    return [...nav, ...cos, ...cosAsk, ...actions];
  }, [companies, workspace, router, onClose, switchWorkspace, toast]);

  const filtered = useMemo(() => {
    const t = q.trim().toLowerCase();
    if (!t) return items.filter((i) => (i.group !== "Actions" || !i.id.startsWith("run")) && !/^[bm]\d/.test(i.id));
    const ask: Item = { id: "ask-q", label: `Ask RivalWatch: “${q.trim()}”`, hint: "Answer from stored evidence", group: "Ask", icon: MessageSquareText,
      run: () => { router.push(`/ask?q=${encodeURIComponent(q.trim())}`); onClose(); } };
    const hits = items.filter((i) => (i.label + " " + i.hint + " " + i.group).toLowerCase().includes(t)).slice(0, 30);
    return t.length >= 3 ? [...hits, ask] : hits;
  }, [q, items, router, onClose]);
  const cur = Math.min(sel, Math.max(0, filtered.length - 1));

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setSel((cur + 1) % Math.max(1, filtered.length)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setSel((cur - 1 + filtered.length) % Math.max(1, filtered.length)); }
    else if (e.key === "Enter") { e.preventDefault(); filtered[cur]?.run(); }
  };

  let lastGroup = "";
  return (
    <dialog ref={ref} aria-label="Command palette" onCancel={(e) => { e.preventDefault(); onClose(); }} onClose={() => { setQ(""); setSel(0); }}
      onClick={(e) => { if (e.target === ref.current) onClose(); }}
      className={cn("rw-dialog t-modal m-0 mx-auto mt-[12vh] w-[calc(100vw-2rem)] max-w-xl bg-transparent p-0 text-ink backdrop:bg-transparent", phase)}>
      <div className="overflow-hidden rounded-xl border border-line-strong bg-surface shadow-[var(--rw-shadow)]" onKeyDown={onKey}>
        <div className="flex items-center gap-3 border-b border-line px-4">
          <Search className="size-4 text-ink-faint" aria-hidden />
          <input ref={input} value={q} onChange={(e) => { setQ(e.target.value); setSel(0); }} placeholder="Type a page, company, action, or a question to ask…"
            role="combobox" aria-expanded="true" aria-controls="rw-palette-list" aria-activedescendant={filtered[cur] ? `pal-${filtered[cur].id}` : undefined}
            aria-label="Search commands" className="h-12 min-w-0 flex-1 bg-transparent text-base outline-none placeholder:text-ink-faint" />
          <kbd className="font-mono text-2xs text-ink-faint">Esc</kbd>
        </div>
        <ul id="rw-palette-list" role="listbox" className="max-h-[min(60dvh,420px)] overflow-y-auto p-1.5">
          {filtered.length === 0 ? <li className="px-3 py-6 text-center text-sm text-ink-muted">Nothing matches “{q}”.</li> : null}
          {filtered.map((it, i) => {
            const head = it.group !== lastGroup ? (lastGroup = it.group) : null;
            const Icon = it.icon;
            return (
              <li key={it.id} role="presentation">
                {head ? <p className="label-code px-3 pb-1 pt-2.5">{head}</p> : null}
                <div id={`pal-${it.id}`} role="option" aria-selected={i === cur} onMouseMove={() => setSel(i)} onClick={() => it.run()}
                  className={cn("flex cursor-pointer items-center gap-3 rounded-md px-3 py-2 text-sm", i === cur ? "bg-raised" : "")}>
                  <Icon className={cn("size-4 shrink-0", i === cur ? "text-signal" : "text-ink-faint")} />
                  <span className="truncate">{it.label}</span>
                  <span className="ml-auto truncate text-xs text-ink-faint">{it.hint}</span>
                  {i === cur ? <CornerDownLeft className="size-3.5 shrink-0 text-ink-faint" aria-hidden /> : null}
                </div>
              </li>
            );
          })}
        </ul>
      </div>
    </dialog>
  );
}
