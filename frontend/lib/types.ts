// Response shapes of the RivalWatch API (backend/rivalwatch). Kept to the fields the UI reads.

export type Workspace = { active: "real" | "demo"; demo_available: boolean; label: string };

export type Company = {
  id: number; name: string; base_url: string; is_baseline: boolean; schedule: "manual" | "daily" | "weekly";
  created_at: string; domain: string | null; aliases: string[] | null; watches?: string[] | null;
};
export type SourceType = "web_page" | "sitemap_page" | "rss_changelog" | "ats_jobs" | "user_snapshot";
export type CollectionStatus = "fetched" | "robots_disallowed" | "http_blocked" | "timeout" | "parse_error";
export type LatestSnapshot = {
  id: number; status: string; collection_status: CollectionStatus | null; source_type: SourceType; reason: string | null; fetched_at: string;
};
export type Page = {
  id: number; company_id: number; url: string; kind: string; tracked: boolean; custom: boolean;
  discovered_via: string | null; created_at: string; source_type: SourceType; latest?: LatestSnapshot | null;
};
export type CompanyDetail = Company & { pages: Page[] };
export type DiscoveredSource = { source_type: SourceType; url: string; kind: string; evidence: string };
export type SourceDiscovery = {
  ok: boolean; error: string | null; robots_status?: string; sitemaps_checked?: string[]; skipped: string[];
  sources: DiscoveredSource[]; added: Page[];
};
export type ManualSnapshotResult = {
  run_id: number; page_id: number; company_id: number; status: string; snapshot: Snapshot | null;
  changes: Change[]; meaningful_changes: number;
};
export type Verification = "verified" | "downgraded";
export type Severity = "low" | "medium" | "high" | "critical";

export type RunStats = {
  attempted: number; skipped?: number; ok: number; unchanged: number; collection_failure: number; robots_blocked: number; blocked_by_site?: number;
  extraction_failure: number; model_calls: number; model_calls_saved: number; changes: number;
  meaningful_changes: number; page_ms: number[];
};
export type Run = {
  id: number; company_id: number | null; trigger: string; status: "running" | "done" | "failed";
  started_at: string; finished_at: string | null; stats: RunStats | null; attempt: number;
};
export type RunEvent = {
  id?: number; run_id?: number; ts: string; level: "info" | "warn" | "error"; page_id: number | null; message: string;
  data: Record<string, unknown> & { step?: Step; status?: string };
};
export type Step = "run" | "collect" | "clean" | "hash" | "extract" | "validate" | "snapshot" | "compare" | "persist" | "intelligence";

export type Evidenced = { value: string; evidence: string; self_confidence: number | null };
export type Tier = {
  name: string; price: number | null; currency: string | null; period: string | null; included: string[];
  evidence: string; self_confidence: number | null;
};
export type Role = { title: string; department: string | null; location: string | null; evidence: string; self_confidence: number | null };
export type Profile = {
  value_proposition: Evidenced | null; target_market: Evidenced | null; features: Evidenced[];
  pricing_tiers: Tier[]; open_roles: Role[];
  integrations?: Evidenced[]; customers?: Evidenced[]; compliance?: Evidenced[]; trial?: Evidenced | null;
  watches?: (Evidenced & { question: string })[];
};
export type FieldConfidence = { field: string; key: string; score: number; low: boolean; components: Record<string, number> };
export type Snapshot = {
  id: number; page_id: number; run_id: number; url: string; fetched_at: string; status: string; reason: string | null;
  title: string | null; content_hash: string | null; profile: Profile | null; confidence: FieldConfidence[] | null;
  model_id: string | null; embed_model_id: string | null; prompt_version: string; schema_version: string;
  attempts: number; rejections: unknown[]; screenshot_path: string | null; elapsed_ms: number | null;
  previous_snapshot_id: number | null; text?: string; source_type?: SourceType; collection_status?: CollectionStatus | null;
};
export type EvidenceDoc = {
  snapshot_id: number; url: string; fetched_at: string; text: string;
  items: { field: string | null; key: string | null; excerpt: string; spans: number[][] }[];
};

export type ChangeType = "Added" | "Removed" | "Modified" | "Reworded" | "No meaningful change";
export type Change = {
  id: number; page_id: number; old_snapshot_id: number; new_snapshot_id: number; field: string; change_type: ChangeType;
  item_key: string; old_value: string | null; new_value: string | null; old_evidence: string | null; new_evidence: string | null;
  similarity: number | null; price_old: number | null; price_new: number | null; price_pct: number | null; detail: string | null;
  detection_mode: string; confidence: number | null; low_confidence: boolean;
  review_status: "pending" | "confirmed" | "rejected" | "auto"; priority: "normal" | "low"; created_at: string;
  source_type?: SourceType; impact_severity?: Severity | null; confidence_score?: number | null;
  before_snippet?: string | null; after_snippet?: string | null;
  url?: string; page_kind?: string; company_id?: number;
};
export type Diff = { old: number; new: number; mode: string; text_diff: string[]; changes: Omit<Change, "id" | "page_id">[] };

export type Significance = "low" | "medium" | "high";
export type MoveEvidence = {
  id: number; move_id: number; kind: string; ref_id: number; excerpt: string; url: string | null; ts: string; reliability: number;
  // change evidence only: the change's page text before and after the capture (null when the page had none)
  change_type?: string | null; field?: string | null; before?: string | null; after?: string | null; snapshot_id?: number | null;
};
export type Move = {
  id: number; company_id: number; type: string; significance: Significance; so_what: string; confidence: number;
  source: string; model_id: string | null; gate_passed: boolean;
  gate: { passed: boolean; checks: Record<string, boolean>; supporting: string[]; evidence_gate?: Verification | "rejected"; evidence_gate_reasons?: string[] };
  review_status: "pending" | "confirmed" | "rejected"; occurred_at: string; created_at: string; evidence: MoveEvidence[];
  has_brief?: boolean;
};
// Decision brief (GET /moves/{id}/brief): observations/implications are cited evidence; interpretation is inference.
export type MoveBrief = {
  source: "llm+gate" | "rules"; version: string; generated_at: string;
  observations: CitedLine[];
  interpretation: { text: string; reasoning: string; confidence: number } | null;
  alternative_explanations: string[];
  implications: (CitedLine & { relates_to: string })[];
  options_to_consider: string[]; unknowns: string[]; who_is_affected: string[];
  evidence: Record<string, EvidenceRef>;
  gate: { dropped: { section: string; text: string; reason: string }[]; kept: number } | null;
  meta: Record<string, unknown>;
};

export type Alert = {
  id: number; rule_id: number | null; company_id: number | null; title: string; body: string; ref_type: string;
  ref_id: number | null; deliveries: Record<string, string>; read: boolean; created_at: string;
  score: number | null; delivery: "immediate" | "digest" | "inbox" | null; topic: string | null;
  score_parts: ScoreParts | null;
};
export type ScoreParts = {
  severity: number; relevance: number; trust: number; confidence: number; novelty: number; feedback: number;
  weights: Record<"severity" | "relevance" | "trust" | "confidence" | "novelty", number>;
  feedback_counts: { relevant: number; not_relevant: number }; topic: string; topic_weight: number;
  competitor_weight: number; keyword_hits: string[]; severity_label: string;
};
export const TOPICS = ["pricing", "product", "positioning", "hiring", "funding_leadership", "expansion"] as const;
export type Topic = (typeof TOPICS)[number];
export type FeedbackReason = "not_my_market" | "cosmetic" | "duplicate" | "inaccurate" | "already_known" | "other";
export type Priorities = {
  topics: Record<Topic, number>; keywords: string[]; competitors: Record<string, number>;
  delivery: { mode: "immediate" | "digest"; frequency: "daily" | "weekly" };
};
export type PrioritiesView = Priorities & { has_baseline: boolean; customized: boolean; immediate_min: number; reasons: FeedbackReason[] };
export type Channel = "in_app" | "telegram" | "email";
export type AlertRule = {
  id: number; name: string; kind: "pricing_change" | "high_move" | "competitor" | "external_event";
  company_id: number | null; channels: Channel[]; enabled: boolean; created_at: string;
};
export type FeatureFlag = { enabled: boolean; hint: string | null };
export type AlertRules = { rules: AlertRule[]; channels: Record<Channel, FeatureFlag> };

export type CitedLine = { text: string; citations: string[]; verification?: Verification };
export type EvidenceRef = {
  ref: string; kind: string; ref_id: number; text: string; excerpt: string; url: string | null; ts: string;
  reliability: number; source: string; field: string | null; change_type: string | null; meta: Record<string, unknown>;
};
export type BriefingSection = "summary" | "moves" | "website_changes" | "news" | "hiring" | "actions";
export type Briefing = {
  id: number; period_start: string; period_end: string; source: string; model_id: string | null; created_at: string;
  content?: { sections: Record<BriefingSection, CitedLine[]>; evidence: Record<string, EvidenceRef>; baseline?: string; meta?: Record<string, unknown> };
};
export type BattleSection = "targets" | "strengths" | "weaknesses" | "pricing" | "recent_moves" | "how_to_win";
export type Battlecard = {
  id: number; company_id: number; created_at: string; updated_at: string | null; source: string; model_id: string | null; edited: boolean;
  content: { company: string; baseline: string; sections: Record<BattleSection, CitedLine[]>; evidence: Record<string, EvidenceRef> };
  staleness?: { stale: boolean; refs: string[]; reasons: Record<string, string>; newer_evidence?: { snapshot_id: number; url: string; kind: string }[] };
};

export type Citation = {
  id: string; score: number; source_type: string; source_id: number; company_id: number | null; text: string; url: string | null; date: string;
  label?: string; verification?: Verification; third_party?: boolean;
};
export type AskAnswer = {
  question: string; answer: string | null; grounded: boolean; retrieval: string; retrieval_note?: string | null;
  model_id: string | null; model_error?: string | null; citations: Citation[]; insufficient_evidence?: boolean;
  evidence_level?: "verified" | "third_party_only"; caveat?: string | null;
};

export type MatrixCell = { has: boolean; value?: string; evidence?: string | null; url?: string | null; verification?: Verification };
export type Positioning = {
  available: boolean; hint?: string; baseline_id?: number; companies: Record<string, string>;
  feature_matrix: { feature: string; cells: Record<string, MatrixCell> }[];
  they_have_you_dont: Record<string, { feature: string; evidence: string; url: string }[]>;
  only_you: { feature: string; evidence: string; url: string }[];
  pricing_ladder: { company: number | "baseline"; company_name: string; tier: string; price: number | null; currency: string | null; period: string | null; monthly_price: number | null; custom: boolean; terms: string | null; evidence: string; url: string }[];
  target_market_overlap: Record<string, { score: number | null; method: string | null; level: string; yours: { value: string; evidence: string; url: string } | null; theirs: { value: string; evidence: string; url: string } | null }>;
};

/** GET /analytics: counts and copies of stored values; null / empty list means "no data". */
export type PricePlan = {
  company_id: number; page_id: number; url: string; plan: string; currency: string | null; period: string | null;
  points: { date: string; price: number }[]; first: number; latest: number; delta: number; pct: number | null; moved: boolean;
};
export type AgeSummary = { total: number; oldest_days: number | null; buckets: { label: string; count: number }[] };
export type Analytics = {
  generated_at: string;
  changes_over_time: { weeks: { week: string; total: number; by_company: Record<string, number> }[]; companies: { id: number; name: string; is_baseline: boolean }[] };
  change_mix: { total: number; by_field: { field: string; count: number }[]; by_type: Record<string, number> };
  pricing_history: { plans: PricePlan[] };
  run_reliability: {
    runs: { total: number; done: number; failed: number; running: number };
    pages: { attempted: number; ok: number; unchanged: number; collection_failure: number; robots_blocked: number; blocked_by_site?: number; extraction_failure: number };
    page_success_rate: number | null;
  };
  pending_reviews: { moves: AgeSummary; changes: AgeSummary };
};

export type HiringSummary = {
  company_id: number; name: string; is_baseline: boolean; open_roles: number;
  trend: { delta: number; delta_pct: number; label: string; department_deltas: Record<string, number>; new_departments: string[]; vanished_departments: string[]; new_locations: string[] };
  by_department: Record<string, number>;
};
export type HiringDetail = {
  company_id: number; careers_pages: string[]; sources?: { url: string; source_type: SourceType; tracked: boolean }[];
  series: { date: string; total: number; by_department: Record<string, number>; by_location: Record<string, number>; by_seniority?: Record<string, number>; snapshots: number[] }[];
  current_roles: (Role & { snapshot_id: number; department_resolved: string | null; department_inferred: boolean; seniority?: string; source_type?: SourceType })[];
  trend: HiringSummary["trend"];
};

export type ExternalItem = {
  id: number; company_id: number; source: string; kind: string; url: string; canonical_url: string; title: string;
  summary: string | null; publisher: string | null; published_at: string | null; event_type: string | null;
  sentiment: number | null; reliability: number; reliability_tier: string; resolution: "matched" | "possible" | "rejected";
  resolution_score: number; resolution_reasons?: string[]; cluster_id: string | null; is_primary: boolean;
  also_reported_by: string[]; review_status: string; fetched_at: string;
};
export type Company360 = {
  company: Company; facts: Record<string, { value: string; source: string; url: string | null; fetched_at: string }[]>;
  news_timeline: ExternalItem[]; events: ExternalItem[]; tech_activity: ExternalItem[];
  sentiment: { items: number; mean: number | null; positive: number; negative: number; method: string };
  possible_matches: ExternalItem[];
  coverage: { sources: CoverageSource[]; checked: number; total: number; last_checked: string | null };
};
export type CoverageSource = { id: number; source: string; status: "ok" | "offline" | "needs_key" | "error" | "disabled" | string; detail: string | null; items: number; checked_at: string | null };
export type TimelineEntry = { type: string; id: number; ts: string; title: string; detail: string | null; evidence: string | null; url: string | null; source: string; review_status: string | null };
export type Connector = { name: string; enabled: boolean; requires?: string; hint: string | null; mode?: string };
export type Connectors = { connectors: Connector[]; grounding_usage: { month: string; calls: number; cap: number } };

export type VisualChange = {
  id: number; page_id: number; old_snapshot_id: number; new_snapshot_id: number; changed_pct: number;
  regions: { x: number; y: number; w: number; h: number }[]; significant: boolean; created_at: string; url?: string; company_id?: number;
};
export type Suggestion = { id: number; name: string; url: string; reason: string; similarity: number | null; verification: Record<string, unknown>; status: "suggested" | "approved" | "dismissed"; company_id: number | null; model_id: string | null; created_at: string };

export type Settings = {
  effective: { retry_limit: number; mode: "rule" | "hybrid"; reworded_threshold: number; pair_threshold: number; low_confidence_threshold: number; confidence_weights: Record<string, number> | null; screenshots: boolean };
  model_id: string; embed_model_id: string; max_rpm: number; timeout: number; request_delay: number;
  features: Record<string, FeatureFlag>; workspace: string;
  tuned_params: string | { reworded_threshold: number; pair_threshold: number; weights: Record<string, number>; source: string; tuned_at: string; provider: string };
  schedules: { id: string; next_run: string | null }[];
};

export type Agg = { mean: number; min: number; max: number; values: number[]; n: number };
/** Whether the numbers can be quoted: ground-truth sign-off (from GROUND_TRUTH_REVIEW.md) and prompt/schema match with the code. */
export type EvalStatus = {
  signoff: { readable: boolean; error: string | null; reviewers: number; reviewers_total: number; rows: number; rows_total: number; complete: boolean; doc: string };
  generated_on: { prompt_version: string | null; schema_version: string | null };
  current: { prompt_version: string; schema_version: string };
  stale: boolean;
};
export type Evaluation = { available: false; hint: string } | { available: true; results: EvalResults; status: EvalStatus };
export type EvalResults = {
  generated_at: string; provider: string; model_id: string; embed_model_id: string; prompt_version: string; draws: number;
  not_for_paper: boolean; split: string; split_label: string; split_note: string; model_note?: string;
  aggregate: Record<string, Agg>;
  module_level: { validator: { malformed_cases: number; malformed_rejected: number; valid_cases: number; valid_falsely_rejected: number; detail: Record<string, string> }; hash_stability: { pages: number; correct: number }; discovery: { precision: number; recall: number; f1: number } };
  tier2?: Record<string, unknown> & { headline?: string };
};

export type Preview =
  | { available: false; hint: string }
  | {
      available: true; moves: (Move & { company: string | null })[];
      price_moves: { company: string | null; item_key: string; price_old: number; price_new: number; price_pct: number | null }[];
      briefing: { period_end: string; summary: CitedLine[]; actions: CitedLine[] } | null;
      counts: { companies: number; moves: number };
    };
