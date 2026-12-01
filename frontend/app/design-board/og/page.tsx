// Source for app/opengraph-image.png (screenshotted at 1200x630 with playwright-cli). Not linked anywhere.
import { Logo } from "@/components/rw/logo";
import { EvidenceClipping, Radar, SignalStrength } from "@/components/rw/signals";

export const metadata = { robots: { index: false } };

export default function OgCard() {
  return (
    <main data-theme="dark" className="ground-grid relative h-[630px] w-[1200px] overflow-hidden bg-ground p-16 text-ink">
      <Logo className="h-9" />
      <h1 className="mt-14 max-w-[13ch] text-[76px] leading-[0.98] tracking-[-0.04em]">Competitor moves, with the evidence.</h1>
      <p className="mt-6 max-w-[46ch] text-xl text-ink-muted">What changed, why it matters, and what to do. Every claim is cited to a source excerpt.</p>
      <Radar size={420} className="absolute -right-16 -top-10 opacity-80" pings={[{ a: 210, r: 0.55, hot: true }, { a: 250, r: 0.8 }, { a: 300, r: 0.35 }]} />
      <div className="absolute bottom-16 right-16 w-[430px]">
        <div className="mb-2 flex items-center gap-3"><SignalStrength level="high" ping /><span className="label-code">Pricing move · high</span></div>
        <EvidenceClipping excerpt="Team — $10 per user / month, billed annually" url="shiftwell.example/pricing" fetchedAt="2026-11-26" />
      </div>
    </main>
  );
}
