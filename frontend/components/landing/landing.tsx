"use client";
import Link from "next/link";
import { useRef } from "react";
import { ArrowRight, ArrowUpRight } from "lucide-react";
import { Architecture } from "@/components/rw/architecture";
import { Logo } from "@/components/rw/logo";
import { ChangeTag, Confidence, EvidenceClipping, PriceDelta, Radar, SignalStrength } from "@/components/rw/signals";
import { ThemeToggle } from "@/components/rw/theme-toggle";
import { api } from "@/lib/api";
import { fmtDate, moveLabel } from "@/lib/format";
import { useResource } from "@/lib/use-resource";
import { useLandingMotion } from "./motion";

const NAV = [["#story", "How it works"], ["#architecture", "Architecture"], ["#demo", "Live demo"], ["/methodology", "Methodology"]] as const;

function Nav() {
  return (
    <header className="rw-nav fixed inset-x-0 top-0 z-50 border-b border-transparent">
      <div className="mx-auto flex h-16 max-w-[1280px] items-center gap-6 px-5 sm:px-8">
        <Link href="/" aria-label="RivalWatch home"><Logo className="h-6" /></Link>
        <nav aria-label="Landing" className="ml-6 hidden gap-6 md:flex">
          {NAV.map(([h, l]) => <a key={h} href={h} className="rw-underline text-sm text-ink-muted hover:text-ink">{l}</a>)}
        </nav>
        <div className="ml-auto flex items-center gap-2">
          <ThemeToggle />
          <Link href="/command" className="rw-press inline-flex h-9 items-center gap-2 rounded-md bg-signal px-3.5 text-sm font-medium text-signal-ink">Open the app <ArrowRight className="size-4" /></Link>
        </div>
      </div>
    </header>
  );
}

export function Hero({ headline }: { headline: React.ReactNode }) {
  return (
    <section className="rw-hero ground-grid relative flex min-h-[100svh] items-center overflow-hidden pt-16" aria-labelledby="hero-title">
      <div className="mx-auto grid w-full max-w-[1280px] items-center gap-12 px-5 sm:px-8 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,0.85fr)]">
        <div>
          <p className="rw-hero-kicker label-code text-signal">Competitive intelligence · evidence first</p>
          <h1 id="hero-title" className="mt-5 max-w-[14ch] text-[clamp(2.75rem,7vw,6rem)] leading-[0.95] tracking-[-0.04em]">{headline}</h1>
          <p className="rw-hero-sub mt-6 max-w-[54ch] text-lg text-ink-muted">
            RivalWatch watches your competitors’ public pages and news. It tells you <strong className="font-medium text-ink">what changed</strong>,
            <strong className="font-medium text-ink"> why it matters</strong> and <strong className="font-medium text-ink">what to do</strong>.
            Every claim is cut from the source page, highlighted where it was found, and waits for your confirmation.
          </p>
          <div className="rw-hero-cta mt-8 flex flex-wrap gap-3">
            <Link href="/command" className="rw-press inline-flex h-11 items-center gap-2 rounded-md bg-signal px-5 font-medium text-signal-ink">Open the command centre <ArrowRight className="size-4" /></Link>
            <a href="#demo" className="rw-press inline-flex h-11 items-center gap-2 rounded-md border border-line-strong px-5 font-medium hover:bg-raised">See the live demo</a>
          </div>
        </div>
        <div className="rw-hero-visual relative mx-auto aspect-square w-full max-w-[460px]">
          <Radar size={460} className="!size-full" pings={[{ a: 38, r: 0.72, hot: true }, { a: 128, r: 0.42 }, { a: 212, r: 0.86 }, { a: 300, r: 0.58 }]} />
          <div className="rw-hero-clip absolute -bottom-4 left-0 w-[min(340px,85%)]">
            <div className="mb-2 flex items-center gap-2"><SignalStrength level="high" ping /><span className="label-code">Pricing move · Shiftwell</span></div>
            <EvidenceClipping excerpt="Pro: $5 per user / month" url="shiftwell.example/pricing" fetchedAt="demo workspace · was $4" />
          </div>
        </div>
      </div>
      <div className="pointer-events-none absolute inset-x-0 bottom-6 flex justify-center"><span className="label-code animate-pulse">scroll</span></div>
    </section>
  );
}

const STORY = [
  {
    k: "what", n: "01", title: "What changed", body: "Every tracked page is rendered, cleaned and hashed. If the hash matches last time, nothing is sent to the model. If it changed, Gemini extracts a profile where every item carries its verbatim excerpt. A diff then labels each change Added, Removed, Modified or Reworded.",
    visual: (
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-3"><ChangeTag type="Modified" /><span className="label-code">Shiftwell · pricing tiers · Pro</span><PriceDelta from={4} to={5} period="user/mo" /></div>
        <div className="grid gap-2 sm:grid-cols-2">
          <EvidenceClipping excerpt="Pro: $4 per user / month" url="before · shiftwell.example/pricing" fetchedAt="previous snapshot" />
          <EvidenceClipping excerpt="Pro: $5 per user / month" url="after · shiftwell.example/pricing" fetchedAt="new snapshot" />
        </div>
      </div>
    ),
  },
  {
    k: "why", n: "02", title: "Why it matters", body: "Changes and news become strategic moves: pricing, repositioning, launches, removals, expansion, hiring, funding. The model proposes a move; rules and the evidence gate decide. Weak evidence is never shown. Significance shows as signal strength, with a one-line so-what.",
    visual: (
      <div className="rounded-lg border border-line bg-surface p-4">
        <div className="flex items-center gap-3"><SignalStrength level="medium" /><span className="label-code">{moveLabel("pricing_move")} · medium · Shiftwell</span></div>
        <p className="mt-2 font-display text-lg leading-snug">Shiftwell increasing its Pro plan price by 25 percent indicates they are gaining pricing power and shifting towards higher monetization.</p>
        <div className="mt-2 flex items-center gap-3 text-xs text-ink-muted"><Confidence value={0.78} /><span className="font-mono">llm+gate · gate passed · C4</span></div>
      </div>
    ),
  },
  {
    k: "do", n: "03", title: "What to do", body: "Positioning shows where you stand: feature gaps, “only you”, the pricing ladder and market overlap. Battlecards and the weekly briefing turn it into actions for sales and product, and every line keeps its citation.",
    visual: (
      <div className="rounded-lg border border-signal/50 bg-surface p-4">
        <p className="label-code text-signal">Battlecard · how to win</p>
        <p className="mt-2 text-sm leading-6">Highlight our robust tip management features to win tip-dependent hospitality customers since Shiftwell removed tip pooling. <span className="ml-1 inline-flex h-5 items-center rounded-sm border border-evidence px-1 font-mono text-2xs text-evidence">M15</span></p>
        <p className="mt-2 text-sm leading-6">Emphasize our strong focus on restaurants and retail chains with 10 to 500 hourly staff, as Shiftwell has pivoted away from restaurants. <span className="ml-1 inline-flex h-5 items-center rounded-sm border border-line-strong px-1 font-mono text-2xs text-ink-muted">P265.1</span> <span className="inline-flex h-5 items-center rounded-sm border border-line-strong px-1 font-mono text-2xs text-ink-muted">M9</span></p>
      </div>
    ),
  },
];

function Story() {
  return (
    <section id="story" className="rw-story relative border-t border-line" aria-label="What, why, what to do">
      <div className="rw-story-pin mx-auto grid min-h-[100svh] max-w-[1280px] items-center gap-10 px-5 py-20 sm:px-8 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
        <div>
          <p className="label-code">The loop · examples from the demo workspace</p>
          <h2 className="mt-3 text-[clamp(2rem,4.5vw,3.5rem)] leading-[1.02]">From a changed page to a decision you can defend.</h2>
          <ol className="rw-story-steps mt-8 space-y-6">
            {STORY.map((s) => (
              <li key={s.k} className="rw-story-step" data-step={s.k}>
                <p className="flex items-baseline gap-3"><span className="font-mono text-sm text-signal">{s.n}</span><span className="font-display text-2xl">{s.title}</span></p>
                <p className="mt-1.5 max-w-[52ch] text-ink-muted">{s.body}</p>
              </li>
            ))}
          </ol>
        </div>
        <div className="relative grid min-h-[340px]">
          {STORY.map((s) => <div key={s.k} className="rw-story-visual [grid-area:1/1] self-center" data-step={s.k}>{s.visual}</div>)}
        </div>
      </div>
    </section>
  );
}

function ArchitectureSection() {
  return (
    <section id="architecture" className="border-t border-line" aria-labelledby="arch-title">
      <div className="mx-auto flex min-h-[100svh] max-w-[1280px] flex-col justify-center px-5 py-20 sm:px-8">
        <p className="label-code">Architecture</p>
        <h2 id="arch-title" className="mt-3 max-w-[22ch] text-[clamp(2rem,4.5vw,3.5rem)] leading-[1.02]">Four layers. Each talks only to the next.</h2>
        <p className="mt-4 max-w-[62ch] text-ink-muted">Collection never touches the model, and the model never touches the page. The LLM is the only non-deterministic step, and a schema validator stands between it and your data. Pick a layer to see what it does and what it hands on.</p>
        <Architecture className="rw-arch-live mt-10" live />
      </div>
    </section>
  );
}

function Demo() {
  const p = useResource(() => api.preview(), []);
  const d = p.state === "ok" && p.data.available ? p.data : null;
  return (
    <section id="demo" className="border-t border-line bg-surface/40" aria-labelledby="demo-title">
      <div className="mx-auto flex min-h-[100svh] max-w-[1280px] flex-col justify-center px-5 py-20 sm:px-8">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="label-code text-evidence">Live demo · fictional companies · offline</p>
            <h2 id="demo-title" className="mt-3 text-[clamp(2rem,4.5vw,3.5rem)] leading-[1.02]">This week in a shift-scheduling market.</h2>
            <p className="mt-3 max-w-[60ch] text-ink-muted">Read live from the demo workspace: five fictional rota apps over 13 recorded weeks, with real pipeline output and replayed model responses.</p>
          </div>
          <Link href="/command" className="rw-press inline-flex h-10 items-center gap-2 rounded-md border border-line-strong px-4 text-sm hover:bg-raised">Explore it in the app <ArrowUpRight className="size-4" /></Link>
        </div>
        {p.state === "loading" ? <div className="mt-10 h-72 rounded-lg bg-raised rw-skeleton" /> : !d ? (
          <p className="mt-10 rounded-lg border border-dashed border-line-strong p-6 text-sm text-ink-muted">
            {p.state === "error" ? `The API isn’t reachable (${p.error}). Start everything with start.cmd.` : p.state === "ok" && !p.data.available ? p.data.hint : ""}
          </p>
        ) : (
          <div className="mt-10 grid gap-6 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,0.8fr)]">
            <ul className="space-y-3">
              {d.moves.map((m) => (
                <li key={m.id} className="rw-demo-card rounded-lg border border-line bg-surface p-4">
                  <div className="flex flex-wrap items-center gap-3"><SignalStrength level={m.significance} /><span className="label-code">{moveLabel(m.type)} · {m.company}</span><time className="ml-auto label-code">{fmtDate(m.occurred_at)}</time></div>
                  <p className="mt-2 font-display text-lg leading-snug">{m.so_what}</p>
                  {m.evidence[0] ? <p className="mt-2 font-mono text-xs text-ink-muted"><mark>{m.evidence[0].excerpt}</mark></p> : null}
                </li>
              ))}
            </ul>
            <div className="space-y-6">
              <div className="rounded-lg border border-line bg-surface p-4">
                <p className="label-code text-evidence">Price moves</p>
                <ul className="mt-3 divide-y divide-line">
                  {d.price_moves.slice(0, 5).map((x, i) => <li key={i} className="flex flex-wrap items-center gap-2 py-2 text-sm"><span className="font-mono text-xs uppercase text-ink-muted">{x.company}</span><span>{x.item_key}</span><span className="ml-auto"><PriceDelta from={x.price_old} to={x.price_new} /></span></li>)}
                </ul>
              </div>
              {d.briefing ? (
                <div className="rounded-lg border border-signal/40 bg-surface p-4">
                  <p className="label-code text-signal">Briefing · week to {fmtDate(d.briefing.period_end)}</p>
                  <ul className="mt-2 space-y-2 text-sm leading-6">{[...d.briefing.summary, ...d.briefing.actions].slice(0, 3).map((l, i) => <li key={i}>{l.text} <span className="font-mono text-2xs text-ink-faint">[{l.citations.join(", ")}]</span></li>)}</ul>
                </div>
              ) : null}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}

function Principles() {
  const P = [
    ["Traceable", "Every claim links to a source excerpt, its URL and the date. Click to see it highlighted in the stored page text."],
    ["Validated", "Model output must pass a schema and rules R1–R5. Invalid output is retried with feedback or recorded as a failure, never guessed."],
    ["Reviewed", "You confirm or reject every change and move, with keyboard shortcuts and undo. RivalWatch assists; it does not act alone."],
    ["Polite", "Public pages only, robots.txt respected, delays between requests, a clear user-agent. No logins and no personal data."],
  ];
  return (
    <section className="border-t border-line" aria-labelledby="principles-title">
      <div className="mx-auto flex min-h-[100svh] max-w-[1280px] flex-col justify-center px-5 py-20 sm:px-8">
        <p className="label-code">Principles</p>
        <h2 id="principles-title" className="mt-3 max-w-[20ch] text-[clamp(2rem,4.5vw,3.5rem)] leading-[1.02]">Intelligence you can show your CEO.</h2>
        <dl className="mt-12 grid gap-x-10 gap-y-10 border-t border-line pt-10 md:grid-cols-2">
          {P.map(([k, v], i) => (
            <div key={k} className="grid grid-cols-[3rem_1fr] gap-4">
              <dt className="font-mono text-sm text-signal">{String(i + 1).padStart(2, "0")}</dt>
              <dd><p className="font-display text-2xl">{k}</p><p className="mt-2 max-w-[48ch] text-ink-muted">{v}</p></dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}

function Close() {
  return (
    <section className="ground-grid border-t border-line" aria-labelledby="close-title">
      <div className="mx-auto flex min-h-[70svh] max-w-[1280px] flex-col items-start justify-center px-5 py-20 sm:px-8">
        <h2 id="close-title" className="max-w-[16ch] text-[clamp(2.5rem,6vw,5rem)] leading-[0.98]">Know their next move before your next meeting.</h2>
        <div className="mt-8 flex flex-wrap gap-3">
          <Link href="/command" className="rw-press inline-flex h-11 items-center gap-2 rounded-md bg-signal px-5 font-medium text-signal-ink">Open the command centre <ArrowRight className="size-4" /></Link>
          <Link href="/competitors" className="rw-press inline-flex h-11 items-center gap-2 rounded-md border border-line-strong px-5 font-medium hover:bg-raised">Add a competitor</Link>
        </div>
      </div>
      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-[1280px] flex-wrap items-center gap-x-6 gap-y-2 px-5 py-6 text-xs text-ink-muted sm:px-8">
          <Logo className="h-4" />
          <span>Final-year project · Dept. of CSE, Global Academy of Technology, Bengaluru</span>
          <span>Gunashreya S Budihal · Harsha S R · Jeevan Kumar H N · Guide: Prof. Ravi Babu</span>
          <Link href="/methodology" className="ml-auto hover:text-ink">Methodology</Link>
          <Link href="/evaluation" className="hover:text-ink">Evaluation</Link>
        </div>
      </footer>
    </section>
  );
}

export function Landing({ headline }: { headline: React.ReactNode }) {
  const root = useRef<HTMLDivElement>(null);
  useLandingMotion(root);
  return (
    <div ref={root} className="rw-landing">
      <a href="#story" className="sr-only rounded-md bg-signal px-3 py-2 text-sm font-medium text-signal-ink focus-visible:not-sr-only focus-visible:fixed focus-visible:left-3 focus-visible:top-3 focus-visible:z-[70]">Skip to content</a>
      <Nav />
      <main>
        <Hero headline={headline} />
        <Story />
        <ArchitectureSection />
        <Demo />
        <Principles />
        <Close />
      </main>
    </div>
  );
}
