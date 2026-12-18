"use client";
import Link from "next/link";
import { Architecture } from "@/components/rw/architecture";
import { ChangeTag } from "@/components/rw/signals";
import { PageHeader, Panel } from "@/components/rw/ui";
import { STEPS } from "@/lib/run-model";

const FINDINGS: [string, string][] = [
  ["F1", "Hybrid vs rule-only is a precision/recall trade-off. Embeddings remove paraphrase false alarms but can mask a real repositioning, so strategic fields are never auto-hidden. A Reworded verdict on them is queued at low priority with the similarity shown."],
  ["F2", "Identity items (job titles) are never paired semantically: they are Added / Removed only."],
  ["F3", "The development set is not blind. Paper numbers come only from the blind set, frozen by SHA-256 manifest before tuning."],
  ["F4", "Calibration needs wrong answers. Hard tuning pages were added to make ECE / Brier measurable."],
  ["F5", "Run-to-run variance: validator rule R5, fixed seed, temperature 0, and k ≥ 3 draws reported as mean (min–max)."],
  ["F6", "With a fixed seed the draws were identical, so the ranges measure serving nondeterminism only, not robustness."],
  ["F7", "Entity-resolution evidence is weak: the same author wrote the rules and the blind mocks."],
  ["F8", "On these fixtures the rule engine beats the LLM proposer on moves (F1 1.0 vs 0.889). The gate produced no false positives."],
  ["F9", "Confidence weights were constrained (each ≥ 0.1) after unconstrained tuning collapsed onto one signal."],
  ["F10", "The cleaner keeps in-paragraph line breaks, so a re-wrap changes the hash and costs a model call. Left unfixed to keep the blind numbers valid."],
  ["F11", "Runs locally as one API process (start.cmd). SQLite by default; DATABASE_URL accepts Postgres, but no test runs on it yet. Schedules persist in the database and survive restarts; the write rate limit is in memory. Docker and schema migrations were left out on purpose."],
  ["F12", "Sites that block bots (403 or a challenge page) are marked “blocked by site” and never bypassed; use the browser capture extension. Search engines, LinkedIn, G2, Glassdoor and Crunchbase are not scraped."],
  ["F13", "Fields added in prompt p4 / schema s3 (integrations, customers, compliance, trial terms, custom watches) are tested on tuning fixtures only, and the PDF path on a public form, not a real price sheet."],
  ["F14", "Alert ranking: the immediate-alert threshold (ALERT_IMMEDIATE_MIN = 0.6) is an untuned prior, and impact severity is a fixed rule table, not calibrated. Both are to be tuned only on a labelled tuning split."],
  ["F15", "Move briefs: the intent gate is a regex heuristic (an intent verb unless a hedge is on the same line). The Gemini brief evaluation has not been run yet."],
  ["F16", "Pricing terms (s4 / p5): Gemini runs are pending. Validator R6 checks that cited numbers are present, not what they mean. The blind2 set and the p5 rules were written by the same author from the same spec, so blind2 is blind to tuning, not independent."],
  ["F17", "The moves prompt is now moves-p2 (untrusted-data rule). Published LLM move metrics were measured on moves-p1, and the demo replays p1 recordings for p2."],
];

export default function MethodologyView() {
  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader code="Setup · methodology" title="How RivalWatch works" lead="The architecture and algorithm from the paper, the change types, how confidence is scored, the ethics of collection, and what we know does not work yet." />
      <div className="space-y-6">
        <Panel code="01" title="Architecture: four layers, each talks only to the next">
          <Architecture />
        </Panel>

        <Panel code="02" title="The algorithm, per page">
          <ol className="grid gap-3 sm:grid-cols-2">
            {STEPS.map((s, i) => (
              <li key={s.key} className="flex gap-3 rounded-md border border-line bg-ground p-3">
                <span className="font-mono text-sm text-signal">{String(i + 1).padStart(2, "0")}</span>
                <span><span className="font-medium">{s.label}</span><span className="block text-sm text-ink-muted">{s.desc}</span></span>
              </li>
            ))}
          </ol>
          <ul className="mt-4 space-y-1.5 text-sm text-ink-muted">
            <li><span className="font-medium text-ink">Collection failure</span> is persisted with its reason and is never treated as an empty page. <span className="font-medium text-ink">robots_blocked</span> is its own status, and so is <span className="font-medium text-ink">blocked_by_site</span> (a 403 or bot challenge): RivalWatch never tries to get around it and points you to the browser-capture extension instead. When robots.txt cannot be reached it is retried once, then reported as a collection failure, not as a block.</li>
            <li><span className="font-medium text-ink">Same hash as last time</span> means the snapshot is stored as unchanged and the model is not called.</li>
            <li><span className="font-medium text-ink">Still invalid after n retries</span> means extraction_failure. A run never crashes on one page. Live progress streams over SSE (see any run).</li>
          </ul>
        </Panel>

        <Panel code="03" title="Change types">
          <ul className="grid gap-3 md:grid-cols-2">
            {[
              ["Added", "An item present now that was absent before, e.g. a new tier or a new role."],
              ["Removed", "An item that was there and no longer is, e.g. a removed claim or feature."],
              ["Modified", "The same item with a different value. Numeric prices show old → new and %."],
              ["Reworded", "Different words, same meaning (semantic layer). The similarity is shown."],
              ["No meaningful change", "Formatting or ordering only. Never alerted."],
            ].map(([t, d]) => <li key={t} className="flex items-start gap-3"><ChangeTag type={t} /><span className="text-sm text-ink-muted">{d}</span></li>)}
          </ul>
          <p className="mt-4 text-sm text-ink-muted">Every change links to its evidence in both snapshots. The LLM is the only non-deterministic step. Its output is schema-validated, and absent fields stay empty instead of being inferred.</p>
        </Panel>

        <Panel code="04" title="Confidence (0–1 per field)">
          <p className="text-sm text-ink-muted">A weighted score of four signals: <strong className="text-ink">evidence present</strong>, <strong className="text-ink">exact excerpt match</strong> in the page text, <strong className="text-ink">validator retries</strong> needed, and the <strong className="text-ink">model’s self-rating</strong>. Weights were tuned on the tuning split only (evidence 0.1, match 0.1, retry 0.3, self 0.5). Fields below the threshold are flagged.</p>
        </Panel>

        <Panel code="05" title="Ethics of collection">
          <ul className="grid gap-2 text-sm text-ink-muted md:grid-cols-2">
            <li>• Public pages only. No logins and no personal data.</li>
            <li>• robots.txt is respected, with polite per-host delays and a clear user-agent.</li>
            <li>• No scraping of sites whose terms forbid it (Google SERPs, LinkedIn, G2, Glassdoor, Crunchbase).</li>
            <li>• Google is reached only through official Gemini grounding, capped monthly.</li>
            <li>• Assistive, not autonomous: a human confirms or rejects every change and move.</li>
            <li>• Every claim is traceable to a source excerpt with its URL and date.</li>
          </ul>
        </Panel>

        <Panel code="06" title="Limitations: findings for the Discussion">
          <dl className="space-y-3">
            {FINDINGS.map(([k, v]) => <div key={k} className="grid grid-cols-[3rem_1fr] gap-2"><dt className="font-mono text-sm text-evidence">{k}</dt><dd className="text-sm text-ink-muted">{v}</dd></div>)}
          </dl>
          <p className="mt-4 text-xs text-ink-muted">Measured numbers: <Link href="/evaluation" className="text-signal hover:underline">Evaluation</Link> · full text in <code className="font-mono">evaluation/RESULTS.md</code>.</p>
        </Panel>

        <Panel code="07" title="Future work">
          <ul className="grid gap-2 text-sm text-ink-muted md:grid-cols-2">
            <li>• Normalise whitespace inside paragraphs (F10), validated on a new blind set.</li>
            <li>• An independent entity-resolution test on real feeds (F7).</li>
            <li>• Re-run on the full Gemini flash models when they are available.</li>
            <li>• Hosted multi-user deployment (containers, migrations, login). Postgres already works via DATABASE_URL.</li>
            <li>• Learn significance from confirm/reject history.</li>
            <li>• More sources through the pluggable connector interface.</li>
          </ul>
        </Panel>
      </div>
    </div>
  );
}
