"use client";
// Onboarding: Getting Started checklist (LIVE only), SANDBOX escape hatch for empty states, and the Guide drawer.
import Link from "next/link";
import { useEffect, useSyncExternalStore, type ReactNode } from "react";
import { CheckCircle2, Circle, FlaskConical, X } from "lucide-react";
import { api } from "@/lib/api";
import type { Change, Move } from "@/lib/types";
import type { Resource } from "@/lib/use-resource";
import { useResource } from "@/lib/use-resource";
import { cn } from "@/lib/utils";
import { useApp } from "./app-context";
import { Button, Dialog, Empty, LinkButton, Panel } from "./ui";

const DISMISSED = "rw.onboarding.dismissed";
export const ASKED = "rw.onboarding.asked";
export const BATTLECARDS_VISITED = "rw.onboarding.battlecards";

const readFlag = (k: string) => { try { return localStorage.getItem(k) === "1"; } catch { return false; } };
export const setFlag = (k: string) => {
  try { localStorage.setItem(k, "1"); } catch { /* storage unavailable: checklist just won't remember */ }
  window.dispatchEvent(new Event("rw-flag"));
};
export const clearFlag = (k: string) => {
  try { localStorage.removeItem(k); } catch { /* storage unavailable: nothing was remembered */ }
  window.dispatchEvent(new Event("rw-flag"));
};
const subscribe = (cb: () => void) => {
  window.addEventListener("rw-flag", cb); window.addEventListener("storage", cb);
  return () => { window.removeEventListener("rw-flag", cb); window.removeEventListener("storage", cb); };
};
/** localStorage flag; `server` is the value before hydration. */
const useFlag = (k: string, server: boolean) => useSyncExternalStore(subscribe, () => readFlag(k), () => server);

export function DemoButton() {
  const { workspace, switchWorkspace } = useApp();
  if (workspace?.active !== "real") return null;
  return (
    <Button disabled={!workspace.demo_available} onClick={() => switchWorkspace("demo")}
      title={workspace.demo_available ? "Fictional companies, 13 recorded weeks, offline" : "Build it: backend\\.venv\\Scripts\\python -m rivalwatch.demo.seed"}>
      <FlaskConical /> Try Sandbox
    </Button>
  );
}

/** Empty state that, in LIVE mode, also offers the SANDBOX workspace next to the primary action. */
export function RealEmpty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return <Empty title={title} action={<>{action}<DemoButton /></>}>{children}</Empty>;
}

type Step = { done: boolean; title: string; body: ReactNode; actions: ReactNode };

export function GettingStarted({ moves, changes }: { moves: Resource<Move[]>; changes: Resource<Change[]> }) {
  const { workspace, companies, openGuide, epoch } = useApp();
  const dismissed = useFlag(DISMISSED, true); // hidden until localStorage is read (no hydration flash)
  const visitedBattlecards = useFlag(BATTLECARDS_VISITED, false);
  const asked = useFlag(ASKED, false);
  const show = workspace?.active === "real" && !dismissed;
  const captured = useResource(async () => {
    if (!show) return { ok: true as const, data: false };
    const ds = await Promise.all(companies.map((c) => api.company(c.id)));
    return { ok: true as const, data: ds.some((d) => d.ok && d.data.pages.some((p) => p.source_type === "user_snapshot" || p.latest?.source_type === "user_snapshot")) };
  }, [show, epoch, companies.map((c) => c.id).join()]);
  const priorities = useResource(() => (show ? api.priorities() : Promise.resolve({ ok: false as const, error: "hidden" })), [show, epoch]);
  if (!show) return null;

  const steps: Step[] = [
    { done: companies.some((c) => c.is_baseline), title: "Add your own company", body: "Your company is the baseline: positioning, gaps and battlecards compare every competitor against it.",
      actions: <LinkButton href="/competitors" variant="ghost">Add my company →</LinkButton> },
    { done: companies.some((c) => !c.is_baseline), title: "Add a competitor & run Auto-Discovery", body: "Enter a homepage; RivalWatch finds pricing, changelog, careers and sitemap pages that robots.txt allows.",
      actions: <LinkButton href="/competitors" variant="ghost">Add competitor →</LinkButton> },
    { done: (captured.state === "ok" && captured.data) || (changes.state === "ok" && changes.data.some((c) => c.source_type === "user_snapshot")),
      title: "Capture a page via Chrome Extension or Manual Snapshot", body: "For pages RivalWatch can’t collect itself. Stored with the user_snapshot lane.",
      actions: <><LinkButton href="/competitors" variant="ghost">Manual snapshot →</LinkButton><Button variant="ghost" size="sm" onClick={() => openGuide("capture")}>Extension setup</Button></> },
    { done: moves.state === "ok" && moves.data.some((m) => m.review_status !== "pending"), title: "Review an Evidence-Gated Move", body: "Confirm or reject a proposed move. Every claim cites a verified change.",
      actions: <LinkButton href="/moves" variant="ghost">Open moves →</LinkButton> },
    { done: priorities.state === "ok" && priorities.data.customized, title: "Set your alert priorities", body: "Tell RivalWatch which topics and competitors matter. Alerts are ranked by them, and only important ones interrupt you.",
      actions: <LinkButton href="/alerts?tab=rules" variant="ghost">Set priorities →</LinkButton> },
    { done: visitedBattlecards, title: "Open a cited battlecard", body: "Battlecards summarise each competitor; every line links to the evidence behind it.",
      actions: <LinkButton href="/battlecards" variant="ghost">Open battlecards →</LinkButton> },
    { done: asked, title: "Ask RivalWatch a question", body: "Plain-language questions, answered only from stored evidence with citations. Also from Ctrl+K.",
      actions: <LinkButton href="/ask" variant="ghost">Ask →</LinkButton> },
  ];
  const n = steps.filter((s) => s.done).length;
  const dismiss = () => setFlag(DISMISSED);

  return (
    <Panel className="mb-6" code={`${n}/${steps.length}`} title="Getting started"
      actions={<button type="button" onClick={dismiss} aria-label="Dismiss getting started" className="rw-press inline-flex size-8 items-center justify-center rounded-md text-ink-muted hover:bg-raised hover:text-ink"><X className="size-4" /></button>}>
      <p className="mb-3 max-w-[70ch] text-sm text-ink-muted">
        RivalWatch watches your competitors’ public web pages, uses AI to pull out pricing, features and positioning, and shows what changed, with the page text that proves it. A few steps get you to a first result. New to a term?{" "}
        <button type="button" onClick={() => openGuide("glossary")} className="text-signal hover:underline">Open the glossary</button>.
      </p>
      <div className="mb-4 h-1 overflow-hidden rounded-full bg-raised" role="progressbar" aria-valuemin={0} aria-valuemax={steps.length} aria-valuenow={n} aria-label="Getting started progress">
        <div className="h-full bg-signal transition-[width] duration-[var(--duration-medium)]" style={{ width: `${(n / steps.length) * 100}%` }} />
      </div>
      <ol className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {steps.map((s, i) => (
          <li key={s.title} className={cn("flex flex-col gap-2 rounded-md border border-line p-3", s.done && "opacity-70")}>
            <div className="flex items-start gap-2">
              {s.done ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-signal" aria-label="Done" /> : <Circle className="mt-0.5 size-4 shrink-0 text-ink-faint" aria-label="To do" />}
              <p className={cn("text-sm font-medium", s.done && "line-through decoration-ink-faint")}><span className="font-mono text-ink-faint">{i + 1}.</span> {s.title}</p>
            </div>
            <p className="text-xs text-ink-muted">{s.body}</p>
            <div className="mt-auto flex flex-wrap gap-1">{s.actions}</div>
          </li>
        ))}
      </ol>
    </Panel>
  );
}

export const SHORTCUTS: [string, string][] = [
  ["Ctrl K", "Command palette"], ["?", "This guide"], ["g then c / m / p / r / h …", "Go to a page (letters in the palette)"],
  ["j / k", "Next / previous item (Moves, review lists)"], ["c / r", "Confirm / reject the focused item"], ["u", "Undo last review"],
  ["e", "Open evidence of the focused item"], ["Esc", "Close dialog or drawer"],
];

const SECTIONS: { id: string; title: string; href?: string; cta?: string; body: ReactNode }[] = [
  { id: "how", title: "How RivalWatch works",
    body: <ol className="list-decimal space-y-1 pl-5">
      <li><span className="text-ink">Collect:</span> public pages you choose, fetched politely and only where robots.txt allows it.</li>
      <li><span className="text-ink">Extract:</span> AI reads each page into value proposition, target market, features and pricing. Every item must quote the page.</li>
      <li><span className="text-ink">Verify:</span> the Evidence Gate checks that each claim cites evidence found in the stored page. You confirm or reject what it proposes.</li>
      <li><span className="text-ink">Compare:</span> each new snapshot is diffed against the previous one to find what was added, removed or modified.</li>
      <li><span className="text-ink">Decide:</span> changes become moves, battlecards and alerts, each citing its evidence.</li>
    </ol> },
  { id: "discovery", title: "Auto-Discovery", href: "/competitors", cta: "Add a competitor",
    body: <p>Add a competitor’s homepage and RivalWatch discovers its pricing, changelog/RSS, careers (ATS) and sitemap pages. It honours robots.txt; a blocked page is reported, never worked around. Suggested competitors are under Setup → Find competitors.</p> },
  { id: "capture", title: "Chrome Capture Extension", href: "/competitors", cta: "Manual snapshot",
    body: <>
      <p>For pages RivalWatch can’t collect, send what you see in your own browser. It runs through the same cleaner, diff and Evidence Gate, stored with the <span className="font-mono">user_snapshot</span> lane.</p>
      <ol className="mt-2 list-decimal space-y-1 pl-5">
        <li>Set <span className="font-mono">CAPTURE_TOKEN</span> (16+ chars) in the repo’s <span className="font-mono">.env</span> and restart the backend.</li>
        <li>Open <span className="font-mono">chrome://extensions</span>, enable Developer mode, Load unpacked → <span className="font-mono">browser-capture/extension</span>.</li>
        <li>In the extension’s Options, set the API URL (default <span className="font-mono">http://127.0.0.1:8000</span>) and paste the token.</li>
        <li>On a tracked competitor’s page, click the RivalWatch icon → Send to RivalWatch.</li>
      </ol>
      <p className="mt-2">No extension? Use Manual snapshot on a competitor’s page to paste copy or upload saved HTML. Details: <span className="font-mono">browser-capture/README.md</span>.</p>
    </> },
  { id: "review", title: "Evidence Gate & Human Review", href: "/moves", cta: "Review moves",
    body: <p>Run #1 stores a baseline. Run #2 (or a Manual Snapshot) diffs against it; meaningful changes become proposed Moves. A move is shown only if its claims cite verified changes, and it waits as pending until you confirm or reject it.</p> },
  { id: "battlecards", title: "Battlecards & Positioning", href: "/battlecards", cta: "Open battlecards",
    body: <p>Build a battlecard per competitor from profile items, moves and external evidence; uncited lines are dropped. Positioning compares features and pricing against your baseline company and is linked from Battlecards.</p> },
  { id: "ask", title: "Ask RivalWatch (optional)", href: "/ask", cta: "Ask a question",
    body: <p>Ask in plain language. Answers come only from stored evidence with inline citations; if nothing supports an answer, it says so. Open it from the sidebar, the Ask button in the top bar, or type a question in Ctrl+K.</p> },
];

const GLOSSARY: [string, string][] = [
  ["Baseline", "Your own company. Positioning compares every competitor against it."],
  ["Snapshot", "A stored copy of one page at one moment: cleaned text, a content hash, a timestamp and, when the page rendered, a screenshot."],
  ["Run", "One pass of collect, extract and compare over a company’s tracked pages. Runs lists every one."],
  ["Added / Removed / Modified", "An item appeared, disappeared or changed value (for example a price) between two snapshots."],
  ["Reworded", "Same meaning in different words. Hidden automatically, except for strategic fields such as value proposition and target market, which go to review at low priority."],
  ["Move", "A reading of what one or more changes mean strategically (pricing, repositioning, launch). It is shown only if it cites verified changes, and stays pending until you confirm or reject it."],
  ["Evidence Gate", "The check that claims cite stored evidence. Unsupported claims are dropped or held back."],
  ["Verified / downgraded", "Verified: cites a timestamped change on the company’s own site. Downgraded: rests only on third-party evidence such as news or social, so treat it as a signal until confirmed."],
  ["Observed vs AI interpretation", "Observed evidence is text stored from a page. An interpretation is a model’s or rule’s reading of it, shown with whether you have reviewed it."],
  ["Confidence", "A heuristic score, not a calibrated probability. For extracted items it combines evidence, match, retries and the model’s own rating."],
  ["Precision / recall / F1", "Of what was reported, how much was right (precision). Of what was there, how much was found (recall). F1 combines the two."],
  ["ECE / Brier", "Calibration measures: how far stated confidence is from actual accuracy (ECE), and the mean squared error of confidence against right or wrong (Brier). Lower is better for both."],
  ["Blind set", "Fixture pages whose answers were frozen before tuning. Written by the same team, so blind to tuning but not independent of the authors."],
];

export function GuideDrawer() {
  const { guide, closeGuide } = useApp();
  useEffect(() => {
    if (!guide || guide === "top") return;
    const t = setTimeout(() => document.getElementById(`guide-${guide}`)?.scrollIntoView({ block: "start" }), 60);
    return () => clearTimeout(t);
  }, [guide]);
  return (
    <Dialog open={guide !== null} onClose={closeGuide} title="Guide" variant="drawer">
      <div className="space-y-6 text-sm text-ink-muted">
        {SECTIONS.map((s) => (
          <section key={s.id} id={`guide-${s.id}`} aria-labelledby={`guide-${s.id}-h`} className="scroll-mt-2">
            <h3 id={`guide-${s.id}-h`} className="mb-1.5 font-display text-base text-ink">{s.title}</h3>
            {s.body}
            {s.href ? <Link href={s.href} onClick={closeGuide} className="mt-2 inline-block text-signal hover:underline">{s.cta} →</Link> : null}
          </section>
        ))}
        <section id="guide-checklist" aria-labelledby="guide-checklist-h" className="scroll-mt-2">
          <h3 id="guide-checklist-h" className="mb-1.5 font-display text-base text-ink">Getting started checklist</h3>
          <p>The getting-started checklist sits at the top of the Command centre in the Live workspace. Dismissed it? Bring it back.</p>
          <Link href="/command" onClick={() => { clearFlag(DISMISSED); closeGuide(); }} className="mt-2 inline-block text-signal hover:underline">Show it again →</Link>
        </section>
        <section id="guide-glossary" aria-labelledby="guide-glossary-h" className="scroll-mt-2">
          <h3 id="guide-glossary-h" className="mb-1.5 font-display text-base text-ink">Glossary</h3>
          <dl className="divide-y divide-line">
            {GLOSSARY.map(([term, def]) => (
              <div key={term} className="py-2"><dt className="font-medium text-ink">{term}</dt><dd className="mt-0.5">{def}</dd></div>
            ))}
          </dl>
        </section>
        <section id="guide-shortcuts" aria-labelledby="guide-shortcuts-h" className="scroll-mt-2">
          <h3 id="guide-shortcuts-h" className="mb-1.5 font-display text-base text-ink">Keyboard shortcuts</h3>
          <dl className="divide-y divide-line">
            {SHORTCUTS.map(([k, v]) => (
              <div key={k} className="flex items-center justify-between gap-4 py-2"><dt className="font-mono text-xs text-ink">{k}</dt><dd>{v}</dd></div>
            ))}
          </dl>
        </section>
      </div>
    </Dialog>
  );
}
