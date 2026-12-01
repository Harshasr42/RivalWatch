import type { Metadata } from "next";
import Image from "next/image";
import { Logo, Mark } from "@/components/rw/logo";
import { ChangeTag, Confidence, Coverage, EvidenceClipping, PriceDelta, Radar, SignalStrength } from "@/components/rw/signals";
import { ThemeToggle } from "@/components/rw/theme-toggle";

export const metadata: Metadata = { title: "Design board", robots: { index: false } };

const SWATCHES = [
  ["bg", "Ground"], ["surface", "Surface"], ["raised", "Raised"], ["line", "Line"], ["line-strong", "Line strong"],
  ["fg", "Ink"], ["muted", "Ink muted"], ["faint", "Ink faint"],
  ["signal", "Signal"], ["evidence", "Evidence"], ["added", "Added"], ["removed", "Removed"], ["modified", "Modified"], ["reworded", "Reworded"],
] as const;
const HEX = {
  dark: { bg: "#161C1A", surface: "#1F2725", raised: "#273130", line: "#2F3A37", "line-strong": "#43504C", fg: "#E3E2DA", muted: "#A3ACA7", faint: "#919B96", signal: "#9FC7B8", evidence: "#E8C26A", added: "#9FC7B8", removed: "#EC9A88", modified: "#E8C26A", reworded: "#A9BCDC" },
  light: { bg: "#F3ECDD", surface: "#FBF7EE", raised: "#EBE2CF", line: "#E0D5BF", "line-strong": "#C4B597", fg: "#1D1A15", muted: "#574E41", faint: "#62594B", signal: "#2F6650", evidence: "#7A4F00", added: "#2F6650", removed: "#A23A26", modified: "#7F5500", reworded: "#3D5378" },
} as const;

function Section({ code, title, children }: { code: string; title: string; children: React.ReactNode }) {
  return (
    <section className="border-t border-line py-10">
      <div className="mb-6 flex items-baseline gap-4">
        <span className="label-code text-signal">{code}</span>
        <h2 className="text-2xl">{title}</h2>
      </div>
      {children}
    </section>
  );
}

function Palette({ theme }: { theme: "dark" | "light" }) {
  return (
    <div data-theme={theme} className="rounded-lg border border-line bg-ground p-5 text-ink">
      <p className="label-code mb-4">{theme === "dark" ? "Dark · primary" : "Light · supported"}</p>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-7">
        {SWATCHES.map(([k, name]) => (
          <div key={k} className="min-w-0">
            <div className="h-12 rounded-sm border border-line" style={{ background: `var(--rw-${k})` }} />
            <p className="mt-1.5 truncate text-xs">{name}</p>
            <p className="font-mono text-2xs text-ink-muted">{HEX[theme][k]}</p>
          </div>
        ))}
      </div>
    </div>
  );
}

function MoveCard({ theme }: { theme: "dark" | "light" }) {
  return (
    <article data-theme={theme} className="rounded-lg border border-line bg-ground p-4 text-ink">
      <div className="rounded-md border border-line bg-surface p-4">
        <header className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <SignalStrength level="high" ping />
            <span className="label-code">Pricing move · Shiftwell</span>
          </div>
          <time className="label-code">wk 48</time>
        </header>
        <h3 className="mt-3 text-xl">Team plan up 25%, annual-only</h3>
        <p className="mt-1 text-sm text-ink-muted">So what: they&rsquo;re pushing small teams to commit. Your monthly plan is now the cheaper start.</p>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <ChangeTag type="modified" />
          <PriceDelta from={8} to={10} period="user/mo" />
          <Confidence value={0.92} />
        </div>
        <EvidenceClipping className="mt-4" before="Scheduling for growing teams." excerpt="Team — $10 per user / month, billed annually" after="Includes shift swaps"
          url="shiftwell.example/pricing" fetchedAt="2026-11-26 09:14 UTC" />
        <div className="mt-4 flex gap-2">
          <button className="h-8 rounded-md bg-signal px-3 text-sm font-medium text-signal-ink">Confirm <kbd className="ml-1 font-mono text-2xs opacity-70">C</kbd></button>
          <button className="h-8 rounded-md border border-line-strong px-3 text-sm">Reject <kbd className="ml-1 font-mono text-2xs text-ink-muted">R</kbd></button>
        </div>
      </div>
    </article>
  );
}

export default function DesignBoard() {
  return (
    <main className="ground-grid min-h-screen">
      <div className="mx-auto max-w-[1280px] px-6 pb-24 pt-10 sm:px-10">
        <header className="flex items-start justify-between gap-6">
          <div>
            <p className="label-code">RivalWatch · design board · v1 · sprint 3</p>
            <h1 className="mt-4 max-w-[16ch] text-4xl sm:text-5xl">Signal Room.</h1>
            <p className="mt-4 max-w-[62ch] text-lg text-ink-muted">
              An intelligence console, not a SaaS dashboard. Competitor moves arrive as <em className="not-italic text-signal">signals</em>.
              Every claim is shown as a <em className="not-italic text-evidence">clipping</em> cut from the source page and highlighted where it was found.
              The room is quiet graphite with phosphor sage for signal and highlighter amber for evidence. Nothing glows unless it means something.
            </p>
          </div>
          <ThemeToggle />
        </header>

        <Section code="01" title="Mark & wordmark">
          <div className="grid gap-4 md:grid-cols-[2fr_1fr_1fr]">
            <div className="flex items-center justify-center rounded-lg border border-line bg-surface p-10"><Logo className="h-10 max-w-full sm:h-14" /></div>
            <div className="flex items-end justify-center gap-6 rounded-lg border border-line bg-surface p-6">
              <Image unoptimized src="/brand/icon.svg" alt="Favicon at 16 px" width={16} height={16} /><Image unoptimized src="/brand/icon.svg" alt="Favicon at 32 px" width={32} height={32} /><Mark className="size-24" />
            </div>
            <div data-theme="light" className="flex items-center justify-center rounded-lg border border-line bg-ground p-6"><Logo className="h-8" /></div>
          </div>
          <p className="mt-3 max-w-[70ch] text-sm text-ink-muted">
            The mark is a radar quadrant: three range rings, a sweep line, and the amber ping where the sweep meets evidence. The wordmark is Schibsted Grotesk 600, outlined to paths.
            It is drawn inside a 32-unit grid with 2.5 units of clearance (checked at 16, 32 and 96 px). Below 32 px a simplified favicon drops the axes and the inner ring.
          </p>
        </Section>

        <Section code="02" title="Palette">
          <div className="grid gap-4"><Palette theme="dark" /><Palette theme="light" /></div>
          <p className="mt-3 text-sm text-ink-muted">All text pairs meet WCAG AA (≥4.5:1) on ground and surface. Ink on the evidence highlight: 10.2:1 dark, 12.5:1 light. Change colours are also never the only cue: each tag carries a glyph (+ − Δ ≈ =).</p>
        </Section>

        <Section code="03" title="Type">
          <div className="grid gap-8 md:grid-cols-3">
            <div>
              <p className="label-code mb-2">Display · Schibsted Grotesk var</p>
              <p className="font-display text-5xl leading-none tracking-[-0.04em]">What changed.</p>
              <p className="mt-2 font-display text-2xl">Why it matters. What to do.</p>
            </div>
            <div>
              <p className="label-code mb-2">UI · IBM Plex Sans 400/500/600</p>
              <p className="text-lg">Crewloop added an AI auto-scheduler to its Pro tier.</p>
              <p className="mt-2 text-sm text-ink-muted">Dense UI runs at 13/20 and body at 15/24. The ladder is a minor second below 17px and opens up above it.</p>
            </div>
            <div>
              <p className="label-code mb-2">Evidence · JetBrains Mono var</p>
              <p className="font-mono text-sm leading-6">sha256 4f1c…a90e · <mark>“Pro — $14 per user / month”</mark></p>
              <p className="mt-2 font-mono text-xs text-ink-muted">snapshot #2291 · prompt p2 · gemini-3.5-flash-lite</p>
            </div>
          </div>
          <div className="mt-8 flex flex-wrap items-baseline gap-x-6 gap-y-2 text-ink-muted">
            {["6xl 120", "5xl 80", "4xl 56", "3xl 40", "2xl 28", "xl 22", "lg 17", "base 15", "sm 13", "xs 12", "2xs 11"].map((s) => (
              <span key={s} className="font-mono text-xs">{s}</span>
            ))}
          </div>
        </Section>

        <Section code="04" title="Space, radius, elevation">
          <div className="flex flex-wrap items-end gap-3">
            {[4, 8, 12, 16, 24, 32, 48, 64, 96].map((s) => (
              <div key={s} className="text-center">
                <div className="bg-signal/70" style={{ width: s, height: s }} />
                <p className="mt-1 font-mono text-2xs text-ink-muted">{s}</p>
              </div>
            ))}
            <div className="ml-auto flex items-end gap-3">
              {[2, 4, 6, 10].map((r) => (
                <div key={r} className="text-center">
                  <div className="size-12 border border-line-strong bg-surface" style={{ borderRadius: r }} />
                  <p className="mt-1 font-mono text-2xs text-ink-muted">r{r}</p>
                </div>
              ))}
            </div>
          </div>
          <p className="mt-3 max-w-[70ch] text-sm text-ink-muted">Spacing uses a 4px base: 4–16 inside components, 24/32 between groups, 48–96 between page sections. Radius stays small (2–6px; 10px for sheets) to give an instrument and dossier feel. Elevation is a hairline plus one soft shadow. No glass and no glow.</p>
        </Section>

        <Section code="05" title="Components & signature details">
          <div className="grid gap-4 lg:grid-cols-2">
            <MoveCard theme="dark" />
            <MoveCard theme="light" />
          </div>
          <div className="mt-4 grid gap-4 md:grid-cols-3 [&>*]:min-w-0">
            <div className="flex items-center gap-5 rounded-lg border border-line bg-surface p-5">
              <Radar className="shrink-0" size={120} pings={[{ a: 40, r: 0.7, hot: true }, { a: 140, r: 0.4 }, { a: 250, r: 0.85 }]} />
              <div>
                <p className="label-code text-signal">Signature 1</p>
                <p className="mt-1 text-sm">The radar sweep pings when a new move or alert lands. It lives in the top bar.</p>
              </div>
            </div>
            <div className="rounded-lg border border-line bg-surface p-5">
              <p className="label-code text-signal">Signature 2 · 3</p>
              <p className="mt-1 text-sm">Significance is shown as signal strength, and evidence as cut clippings.</p>
              <div className="mt-3 flex items-center gap-4">
                <SignalStrength level="low" /><SignalStrength level="medium" /><SignalStrength level="high" /><SignalStrength level="high" ping />
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                {(["added", "removed", "modified", "reworded", "no_meaningful_change"] as const).map((t) => <ChangeTag key={t} type={t} />)}
              </div>
            </div>
            <div className="rounded-lg border border-line bg-surface p-5">
              <p className="label-code text-signal">Signature 4 · 5</p>
              <p className="mt-1 text-sm">The price-move ticker, and the coverage meter for Company 360.</p>
              <div className="rw-ticker mt-3 overflow-hidden border-y border-line py-2">
                <div className="rw-ticker-track flex w-max gap-8 whitespace-nowrap">
                  {[0, 1].map((k) => (
                    <div key={k} className="flex gap-8" aria-hidden={k === 1}>
                      <span className="text-xs">SHIFTWELL Team <PriceDelta from={8} to={10} /></span>
                      <span className="text-xs">CLOCKYARD Plus <PriceDelta from={6} to={5} /></span>
                      <span className="text-xs">CREWLOOP Pro <PriceDelta from={12} to={14} /></span>
                    </div>
                  ))}
                </div>
              </div>
              <div className="mt-4"><Coverage sources={[{ name: "Wikidata", state: "ok" }, { name: "GDELT", state: "unavailable" }, { name: "Google News", state: "ok" }, { name: "GitHub", state: "ok" }, { name: "Hacker News", state: "empty" }, { name: "Reddit", state: "unavailable" }]} /></div>
            </div>
          </div>
        </Section>

        <Section code="06" title="Motion tone">
          <div className="grid gap-4 text-sm md:grid-cols-3">
            <div className="rounded-lg border border-line bg-surface p-5"><p className="label-code mb-2">App · instrument-precise</p>Motion runs 120–240 ms on ease-instrument, with no bounce. Hover is 120 ms. Panels and drawers take 240 ms in and 180 ms out. Only transform and opacity animate.</div>
            <div className="rounded-lg border border-line bg-surface p-5"><p className="label-code mb-2">Reveal · signal arrives</p>Moves, alerts and diff reveals ping: scale 0.96→1 with opacity, in a 40 ms stagger capped at 6 items. Pipeline steps light up in sequence as SSE events arrive.</div>
            <div className="rounded-lg border border-line bg-surface p-5"><p className="label-code mb-2">Landing · cinematic, ≤1.5 s</p>The hero decrypts on load. Packets flow through the 4-layer diagram, and a pinned scroll story runs what → why → what to do. Lenis is used on the landing page only. Reduced motion turns all of it off.</div>
          </div>
        </Section>

        <footer className="border-t border-line pt-6 text-xs text-ink-muted">
          Sample content comes from the fictional demo workspace (Rotaly, Shiftwell, Crewloop, Clockyard). Fonts: Schibsted Grotesk, IBM Plex Sans and JetBrains Mono, all SIL OFL 1.1 and self-hosted.
        </footer>
      </div>
    </main>
  );
}
