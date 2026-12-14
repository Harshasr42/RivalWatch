// Run with: node --experimental-strip-types --test lib/run-model.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { applyEvent, emptyRun, viewFor } from "./run-model.ts";

let n = 0;
const ev = (message: string, data: Record<string, unknown> = {}, page_id: number | null = null, level = "info") =>
  ({ id: ++n, ts: "", level, page_id, message, data }) as never;
const fold = (events: unknown[]) => (events as never[]).reduce(applyEvent, emptyRun());

const stats = { attempted: 2, ok: 1, unchanged: 1, meaningful_changes: 0 };

test("unchanged page + extracted page: both pages persisted, run done with stats", () => {
  const m = fold([
    ev("run start", { step: "run", total: 2, page_ids: [1, 2] }),
    ev("collecting https://a/jobs", { step: "collect", kind: "careers" }, 1),
    ev("unchanged (hash match) - model call skipped", { step: "hash", skip: true, status: "unchanged" }, 1),
    ev("page 1/2: unchanged", { step: "persist", status: "unchanged" }, 1),
    ev("collecting https://a/pricing", { step: "collect", kind: "pricing" }, 2),
    ev("page 2/2: ok", { step: "persist", status: "ok", snapshot_id: 140 }, 2),
    ev("run done", { step: "run", status: "done", stats }),
  ]);
  assert.equal(m.done, true);
  assert.equal(m.total, 2);
  assert.deepEqual(m.order.map((p) => m.lanes[p].cells.persist), ["done", "done"]);
  assert.equal(m.lanes[1].status, "unchanged");
  assert.equal(m.lanes[2].snapshotId, 140);
});

test("partial run: one page fails, the other completes, the run still finishes", () => {
  const m = fold([
    ev("run start", { step: "run", total: 2, page_ids: [1, 2] }),
    ev("collecting https://a/x", { step: "collect" }, 1),
    ev("timeout", { step: "collect", status: "collection_failure" }, 1, "warn"),
    ev("page 1/2: collection_failure", { step: "persist", status: "collection_failure" }, 1),
    ev("page 2/2: ok", { step: "persist", status: "ok" }, 2),
    ev("run done", { step: "run", status: "done", stats }),
  ]);
  assert.equal(m.done, true);
  assert.equal(m.lanes[1].status, "collection_failure");
  assert.equal(m.lanes[1].cells.collect, "failed");
  assert.equal(m.lanes[2].cells.persist, "done");
});

test("a failed run is terminal", () => {
  assert.equal(fold([ev("run failed: boom", { step: "run" }, null, "error")]).status, "failed");
});

test("a finished run opens at its final state; replay only when asked; running streams", () => {
  assert.equal(viewFor("done", false), "done");
  assert.equal(viewFor("failed", false), "done");
  assert.equal(viewFor("done", true), "replay");
  assert.equal(viewFor("running", false), "live");
});
