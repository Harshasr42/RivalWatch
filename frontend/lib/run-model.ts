// Folds run events into per-page algorithm state. Pure: used by the live run view (SSE) and the replay.
import type { RunEvent, RunStats, Step } from "./types";

export const STEPS: { key: Exclude<Step, "run" | "intelligence">; label: string; desc: string }[] = [
  { key: "collect", label: "Collect", desc: "Playwright renders the public page (robots.txt, timeout, polite delay)" },
  { key: "clean", label: "Clean", desc: "BeautifulSoup strips scripts, nav and boilerplate to stable text" },
  { key: "hash", label: "Hash", desc: "SHA-256 of the cleaned text; same as last time → skip the model" },
  { key: "extract", label: "Extract", desc: "Gemini structured output: profile items, each with its evidence" },
  { key: "validate", label: "Validate", desc: "Pydantic + rules R1–R5; invalid → retry with feedback (n=2)" },
  { key: "snapshot", label: "Snapshot", desc: "url, time, text, hash, profile, model id, prompt/schema version" },
  { key: "compare", label: "Compare", desc: "Rule diff + semantic layer: Added / Removed / Modified / Reworded" },
  { key: "persist", label: "Persist", desc: "Changes stored with evidence from both snapshots → review queue" },
];

export type Cell = "idle" | "active" | "done" | "skipped" | "warn" | "failed";
export type PageLane = {
  pageId: number; url: string | null; kind: string | null; cells: Record<string, Cell>; status: string | null;
  note: string | null; meaningful: number | null; snapshotId: number | null;
};
export type RunModel = { order: number[]; lanes: Record<number, PageLane>; total: number | null; done: boolean; status: string | null; stats: RunStats | null; intelligence: unknown };

export const emptyRun = (): RunModel => ({ order: [], lanes: {}, total: null, done: false, status: null, stats: null, intelligence: null });

/** Runs recorded before Sprint 3 have no `step` field: infer it from the message. */
export function stepOf(e: RunEvent): Step | null {
  if (e.data?.step) return e.data.step;
  const m = e.message;
  if (m.startsWith("run ")) return "run";
  if (m.startsWith("collecting ")) return "collect";
  if (m.startsWith("unchanged (hash match)")) return "hash";
  if (m.startsWith("validator rejected")) return "validate";
  if (/^page \d+\/\d+:/.test(m)) return "persist";
  if (/meaningful change/.test(m) || m.startsWith("semantic layer")) return "compare";
  if (m.startsWith("post-run")) return "intelligence";
  if (e.page_id != null && e.level === "warn") return "collect";
  return null;
}

const blank = (pageId: number): PageLane => ({
  pageId, url: null, kind: null, status: null, note: null, meaningful: null, snapshotId: null,
  cells: Object.fromEntries(STEPS.map((s) => [s.key, "idle"])) as Record<string, Cell>,
});

const FAIL = new Set(["collection_failure", "robots_blocked", "blocked_by_site", "extraction_failure"]);

export function applyEvent(m: RunModel, e: RunEvent): RunModel {
  const step = stepOf(e);
  const d = e.data ?? {};
  if (step === "run") {
    if (Array.isArray(d.page_ids)) {
      const order = d.page_ids as number[];
      const lanes = { ...m.lanes };
      order.forEach((id) => { lanes[id] ??= blank(id); });
      return { ...m, order, lanes, total: (d.total as number) ?? order.length };
    }
    if (typeof d.total === "number") return { ...m, total: d.total };
    if (d.stats || e.message.startsWith("run done") || e.message.startsWith("run failed")) {
      return { ...m, done: true, status: (d.status as string) ?? (e.message.includes("failed") ? "failed" : "done"), stats: (d.stats as RunStats) ?? m.stats };
    }
    return m;
  }
  if (step === "intelligence") return { ...m, intelligence: d.result ?? null };
  if (e.page_id == null || !step) return m;

  const lane: PageLane = { ...(m.lanes[e.page_id] ?? blank(e.page_id)) };
  const cells = { ...lane.cells };
  const mark = (k: string, v: Cell) => { cells[k] = v; };
  const order = m.order.includes(e.page_id) ? m.order : [...m.order, e.page_id];

  switch (step) {
    case "collect":
      if (e.message.startsWith("collecting ")) { mark("collect", "active"); lane.url = e.message.slice(11); lane.kind = (d.kind as string) ?? lane.kind; }
      else if (d.status === "skipped") { for (const s of STEPS) mark(s.key, "skipped"); lane.status = "skipped"; lane.note = e.message; lane.url = (d.url as string) ?? lane.url; }
      else { mark("collect", "failed"); lane.status = (d.status as string) ?? "collection_failure"; lane.note = e.message; }
      break;
    case "clean": mark("collect", "done"); mark("clean", "done"); lane.note = e.message; break;
    case "hash":
      mark("collect", cells.collect === "failed" ? "failed" : "done"); mark("clean", "done"); mark("hash", "done");
      if (d.skip || e.message.startsWith("unchanged")) { mark("extract", "skipped"); mark("validate", "skipped"); mark("compare", "skipped"); lane.note = "hash match: model call skipped"; }
      else lane.note = e.message;
      break;
    case "extract": mark("extract", "active"); lane.note = e.message; break;
    case "validate":
      if (Array.isArray(d.rejections)) { mark("validate", "warn"); lane.note = e.message; }
      else if (d.ok === false) { mark("extract", "done"); mark("validate", "failed"); lane.note = e.message; }
      else { mark("extract", "done"); mark("validate", cells.validate === "warn" ? "warn" : "done"); lane.note = e.message; }
      break;
    case "snapshot":
      mark("snapshot", "done"); lane.snapshotId = (d.snapshot_id as number) ?? lane.snapshotId;
      if (FAIL.has(String(d.status))) {
        lane.status = String(d.status);
        for (const s of ["clean", "hash", "extract", "validate", "compare"]) if (cells[s] === "idle" || cells[s] === "active") mark(s, "skipped");
        if (d.status === "extraction_failure" && cells.extract !== "skipped") { mark("extract", "done"); mark("validate", "failed"); }
      }
      break;
    case "compare": mark("compare", "done"); lane.meaningful = typeof d.meaningful === "number" ? d.meaningful : lane.meaningful; lane.note = e.message; break;
    case "persist":
      mark("persist", d.status === "skipped" ? "skipped" : "done"); lane.status = (d.status as string) ?? lane.status; lane.snapshotId = (d.snapshot_id as number) ?? lane.snapshotId;
      for (const s of STEPS) if (cells[s.key] === "active") mark(s.key, "done");
      if (lane.status && FAIL.has(lane.status)) for (const s of STEPS) if (cells[s.key] === "idle") mark(s.key, "skipped");
      break;
  }
  return { ...m, order, lanes: { ...m.lanes, [e.page_id]: { ...lane, cells } } };
}

export type RunView = "live" | "replay" | "done";
/** A run that is still running streams live; a finished one shows its final state (not a replay from 0) unless a replay was asked for. */
export const viewFor = (status: string, replay: boolean): RunView => (replay ? "replay" : status === "running" ? "live" : "done");
