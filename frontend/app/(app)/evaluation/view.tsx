"use client";
import { AlertTriangle } from "lucide-react";
import { useApp } from "@/components/rw/app-context";
import { ChartFrame, DataTable, Legend, MetricBars } from "@/components/rw/charts";
import { Badge, Empty, Load, PageHeader, Panel, Stat } from "@/components/rw/ui";
import { api } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import type { Agg, EvalResults, EvalStatus } from "@/lib/types";
import { useResource } from "@/lib/use-resource";

const FIELDS: [string, string][] = [["value_proposition", "Value proposition"], ["target_market", "Target market"], ["features", "Features"], ["pricing_tiers", "Pricing tiers"], ["pricing_tiers.included", "Plan inclusions"], ["open_roles", "Open roles"]];
const f3 = (v: number) => v.toFixed(3);

function Body({ r }: { r: EvalResults }) {
  const a = (k: string): Agg | undefined => r.aggregate[k];
  const m = (k: string) => a(k)?.mean ?? NaN;
  const bar = (label: string, k: string, color?: string) => { const x = a(k); return x ? { label, value: x.mean, min: x.min, max: x.max, color } : null; };
  const t2 = r.tier2 as Record<string, Record<string, unknown>> | undefined;
  const mr = t2?.moves_rules as { precision: number; recall: number; f1: number; calibration?: { ece: number; brier: number } } | undefined;
  const ml = (t2?.moves_llm_gate as { aggregate?: Record<string, Agg> } | undefined)?.aggregate;
  const er = (t2?.connectors as { entity_resolution?: { accuracy: number; f1: number }; dedupe_pairwise?: { f1: number } } | undefined);
  const v = r.module_level.validator;
  const nn = <T,>(xs: (T | null)[]) => xs.filter(Boolean) as T[];
  const RULE = "var(--rw-viz-2)", HYB = "var(--rw-viz-1)";

  return (
    <div className="space-y-6">
      {r.not_for_paper ? (
        <div role="alert" className="flex items-start gap-3 rounded-lg border border-removed/50 bg-removed/10 p-4 text-sm">
          <AlertTriangle className="size-5 shrink-0 text-removed" /> <span>These results come from a non-Gemini provider (smoke test) and are <strong>not for the paper</strong>.</span>
        </div>
      ) : null}
      <div className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
        <Badge tone="signal">{r.split_label}</Badge><Badge>{r.provider} · {r.model_id}</Badge><Badge>embeddings {r.embed_model_id}</Badge>
        <Badge>prompt {r.prompt_version}</Badge><Badge>k = {r.draws} draws · mean (min–max)</Badge><span>generated {fmtDate(r.generated_at, true)}</span>
      </div>
      <p className="max-w-[90ch] text-sm text-ink-muted">{r.split_note}</p>

      <div className="grid grid-cols-2 gap-4 rounded-lg border border-line bg-surface p-4 md:grid-cols-4">
        <Stat label="Extraction F1 (micro)" value={f3(m("end_to_end.extraction.micro.f1"))} count={m("end_to_end.extraction.micro.f1")} decimals={3} tone="signal" note={`P ${f3(m("end_to_end.extraction.micro.precision"))} · R ${f3(m("end_to_end.extraction.micro.recall"))}`} />
        <Stat label="Change detection F1" value={f3(m("end_to_end.change_detection.hybrid.f1"))} count={m("end_to_end.change_detection.hybrid.f1")} decimals={3} note={`hybrid, end to end · rule-only ${f3(m("end_to_end.change_detection.rule.f1"))}`} />
        <Stat label="Model calls saved" value={`${m("end_to_end.hashing.saved_pct")}%`} count={m("end_to_end.hashing.saved_pct")} decimals={1} suffix="%" tone="evidence" note={`${m("end_to_end.hashing.total_saved")} of ${m("end_to_end.hashing.total_without_hashing")} by hashing`} />
        <Stat label="Validator" value={`${v.malformed_rejected}/${v.malformed_cases}`} note={`malformed rejected · ${v.valid_falsely_rejected}/${v.valid_cases} valid wrongly rejected`} />
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        <Panel code="E1" title="Extraction F1 per field">
          <ChartFrame title="End to end, blind pages" table={<DataTable head={["Field", "P", "R", "F1", "TP", "FP", "FN"]} rows={FIELDS.map(([k, l]) => [l, m(`end_to_end.extraction.per_field.${k}.precision`), m(`end_to_end.extraction.per_field.${k}.recall`), m(`end_to_end.extraction.per_field.${k}.f1`), m(`end_to_end.extraction.per_field.${k}.tp`), m(`end_to_end.extraction.per_field.${k}.fp`), m(`end_to_end.extraction.per_field.${k}.fn`)])} />}>
            <MetricBars items={nn(FIELDS.map(([k, l]) => bar(l, `end_to_end.extraction.per_field.${k}.f1`)))} format={f3} />
          </ChartFrame>
          <p className="mt-3 text-xs text-ink-muted">Value proposition precision is low ({f3(m("end_to_end.extraction.per_field.value_proposition.precision"))}): the model also states a value proposition on pages where the ground truth has none. This is reported, not tuned away.</p>
        </Panel>
        <Panel code="E2" title="Change detection: rule-only vs hybrid">
          <ChartFrame title="Precision / recall / F1" legend={<Legend items={[{ label: "Rule-only", color: RULE }, { label: "Hybrid", color: HYB }]} />}
            table={<DataTable head={["Setting", "Mode", "TP", "FP", "FN", "P", "R", "F1"]} rows={["change_detection_on_ground_truth_profiles", "end_to_end.change_detection"].flatMap((s) => ["rule", "hybrid"].map((md) => [s.startsWith("end") ? "end to end" : "on GT profiles", md, m(`${s}.${md}.tp`), m(`${s}.${md}.fp`), m(`${s}.${md}.fn`), m(`${s}.${md}.precision`), m(`${s}.${md}.recall`), m(`${s}.${md}.f1`)]))} />}>
            <p className="label-code mb-2">End to end (with the LLM)</p>
            <MetricBars format={f3} items={nn(["precision", "recall", "f1"].flatMap((x) => [bar(`Rule · ${x}`, `end_to_end.change_detection.rule.${x}`, RULE), bar(`Hybrid · ${x}`, `end_to_end.change_detection.hybrid.${x}`, HYB)]))} />
            <p className="label-code mb-2 mt-5">Detector only (ground-truth profiles)</p>
            <MetricBars format={f3} items={nn(["precision", "recall", "f1"].flatMap((x) => [bar(`Rule · ${x}`, `change_detection_on_ground_truth_profiles.rule.${x}`, RULE), bar(`Hybrid · ${x}`, `change_detection_on_ground_truth_profiles.hybrid.${x}`, HYB)]))} />
          </ChartFrame>
          <p className="mt-3 text-xs text-ink-muted">End to end, hybrid raises {m("end_to_end.change_detection.hybrid.fp")} false alarm(s) against {m("end_to_end.change_detection.rule.fp")} for rule-only, with recall {f3(m("end_to_end.change_detection.hybrid.recall"))} against {f3(m("end_to_end.change_detection.rule.recall"))}.</p>
        </Panel>
        <Panel code="E3" title="Collection & robustness">
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
            <Stat label="Rendered / attempted" value={`${m("end_to_end.collection.rendered")}/${m("end_to_end.collection.page_fetches_attempted")}`} note="failures are deliberate fixtures" />
            <Stat label="Status correct" value={`${m("end_to_end.collection.status_correct")}/${m("end_to_end.collection.page_fetches_attempted")}`} />
            <Stat label="JS pages" value={`${m("end_to_end.collection.js_pages_rendered_with_content")}/${m("end_to_end.collection.js_pages")}`} note="rendered with content" />
            <Stat label="Hash stability" value={`${r.module_level.hash_stability.correct}/${r.module_level.hash_stability.pages}`} note="see finding F10" />
            <Stat label="Discovery F1" value={f3(r.module_level.discovery.f1)} />
            <Stat label="Price accuracy" value={f3(m("end_to_end.extraction.tier_values.price_accuracy"))} note={`period ${f3(m("end_to_end.extraction.tier_values.period_accuracy"))}`} />
          </div>
        </Panel>
        <Panel code="E4" title="Confidence calibration">
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            <Stat label="Items" value={m("end_to_end.confidence_calibration.items")} />
            <Stat label="Accuracy" value={f3(m("end_to_end.confidence_calibration.accuracy"))} />
            <Stat label="ECE" value={f3(m("end_to_end.confidence_calibration.ece"))} note="lower is better" help="Expected calibration error: how far the stated confidence is from the actual accuracy, averaged over confidence bands." />
            <Stat label="Brier" value={f3(m("end_to_end.confidence_calibration.brier"))} note="lower is better" help="Mean squared error between each item’s confidence and whether it was right (1) or wrong (0)." />
          </div>
          <p className="mt-3 text-xs text-ink-muted">{m("end_to_end.confidence_calibration.flagged")} item(s) fell below the low-confidence threshold ({m("end_to_end.confidence_calibration.low_conf_threshold")}), while {m("end_to_end.confidence_calibration.wrong_total")} item(s) were wrong. The flag misses errors on this set, and that is reported as is.</p>
        </Panel>
        <Panel code="E5" title="Tier 2: moves, entities, visual, hiring" className="xl:col-span-2">
          <ChartFrame title="F1 / accuracy" table={<DataTable head={["Metric", "Value"]} rows={nn([mr ? ["Moves: rule engine F1", mr.f1] : null, ml?.f1 ? ["Moves: LLM + gate F1 (mean)", ml.f1.mean] : null, er?.entity_resolution ? ["Entity resolution accuracy", er.entity_resolution.accuracy] : null, er?.dedupe_pairwise ? ["Story dedupe F1", er.dedupe_pairwise.f1] : null, ["Visual change F1", m("end_to_end.visual_change.f1")], ["Hiring total accuracy", m("end_to_end.hiring.total_accuracy")]])} />}>
            <MetricBars format={f3} items={nn([
              mr ? { label: "Moves · rules F1", value: mr.f1 } : null,
              ml?.f1 ? { label: "Moves · LLM+gate F1", value: ml.f1.mean, min: ml.f1.min, max: ml.f1.max, color: "var(--rw-viz-3)" } : null,
              er?.entity_resolution ? { label: "Entity resolution acc.", value: er.entity_resolution.accuracy, note: "weak evidence: same author wrote rules and mocks (F7)" } : null,
              er?.dedupe_pairwise ? { label: "Story dedupe F1", value: er.dedupe_pairwise.f1 } : null,
              bar("Visual change F1", "end_to_end.visual_change.f1"),
              bar("Hiring totals acc.", "end_to_end.hiring.total_accuracy"),
            ])} />
          </ChartFrame>
          <p className="mt-3 text-xs text-ink-muted">{String(t2?.headline ?? "")}. On these fixtures the rule engine is the stronger move proposer: the LLM skips some hiring and removal moves (finding F8).</p>
        </Panel>
      </div>
      <p className="text-xs text-ink-muted">Module-level and end-to-end results are reported separately. Tests that were not executed are not counted. The full Discussion (F1–F10) is in <code className="font-mono">evaluation/RESULTS.md</code>. {r.model_note}</p>
    </div>
  );
}

/** Says out loud when the numbers below cannot be quoted yet: unsigned ground truth, or a run older than the shipped prompt/schema. */
function TrustBanner({ s }: { s: EvalStatus }) {
  if (s.signoff.complete && !s.stale) return null;
  const g = s.generated_on, c = s.current;
  return (
    <div role="status" className="mb-6 flex items-start gap-3 rounded-lg border border-evidence/50 bg-evidence/10 p-4 text-sm">
      <AlertTriangle className="mt-0.5 size-5 shrink-0 text-evidence" aria-hidden />
      <div className="space-y-2">
        {!s.signoff.complete ? (
          <p><strong>Not yet quotable in the paper.</strong> {s.signoff.readable
            ? `Ground-truth sign-off: ${s.signoff.reviewers} of ${s.signoff.reviewers_total} reviewers, ${s.signoff.rows} of ${s.signoff.rows_total} per-page rows reviewed (${s.signoff.doc}).`
            : `${s.signoff.doc} could not be read, so ground truth is treated as not signed off.`}</p>
        ) : null}
        {s.stale ? (
          <p><strong>Stale results.</strong> These numbers were generated on prompt/schema {g.prompt_version}/{g.schema_version}, but the code is now {c.prompt_version}/{c.schema_version}, so they do not describe the shipped code. Re-run <code className="font-mono text-xs">python -m evaluation.evaluate</code> (needs GEMINI_API_KEY).</p>
        ) : null}
      </div>
    </div>
  );
}

export default function EvaluationView() {
  const { epoch } = useApp();
  const r = useResource(() => api.evaluation(), [epoch]);
  return (
    <div>
      <PageHeader code="System · evaluation" title="Evaluation" lead="Measured results of the pipeline on hand-labelled fixture sites. Only real-model runs count. Paper numbers come from the blind held-out set, frozen before tuning." />
      <Load r={r} rows={6} empty={(d) => d.available ? null : <Empty title="No evaluation results yet"><code className="font-mono text-xs">{d.hint}</code></Empty>}>
        {(d) => (d.available ? <><TrustBanner s={d.status} /><Body r={d.results} /></> : null)}
      </Load>
    </div>
  );
}
