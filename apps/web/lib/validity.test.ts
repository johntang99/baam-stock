import assert from "node:assert/strict";
import { test } from "node:test";

import type { Predictions } from "contracts";

import { displayStates, snapshotExpired } from "./validity.ts";

const p = (id: string, published: string, valid: string, extra: Partial<Predictions> = {}): Predictions =>
  ({ prediction_id: id, status: "published", published_at: published, valid_until: valid, ...extra }) as Predictions;

test("display_state follows migration 0005: settled > superseded > expired > current", () => {
  const preds = [
    p("a", "2026-12-01T15:00:00Z", "2026-12-01T16:00:00Z"),
    p("a2", "2026-12-01T15:10:00Z", "2026-12-01T16:10:00Z", { supersedes_prediction_id: "a" }),
    p("b", "2026-12-01T14:00:00Z", "2026-12-01T15:00:00Z"),
    p("c", "2026-12-01T14:00:00Z", "2026-12-01T15:00:00Z", { status: "settled" }),
    p("d", "2026-12-01T16:00:00Z", "2026-12-01T17:00:00Z"),
  ];
  const at = Date.parse("2026-12-01T15:20:00Z");
  const s = displayStates(preds, at);
  assert.deepEqual(s.get("a"), { display_state: "superseded", superseded_by: "a2" });
  assert.equal(s.get("a2")?.display_state, "current");
  assert.equal(s.get("b")?.display_state, "expired");
  assert.equal(s.get("c")?.display_state, "settled");
  assert.equal(s.has("d"), false); // not yet published at `at`
  // before the revision is published the original is still current (no look-ahead)
  assert.equal(displayStates(preds, Date.parse("2026-12-01T15:05:00Z")).get("a")?.display_state, "current");
});

test("snapshot expiry", () => {
  const sn = { valid_until: "2026-12-01T15:30:00Z" };
  assert.equal(snapshotExpired(sn, Date.parse("2026-12-01T15:29:59Z")), false);
  assert.equal(snapshotExpired(sn, Date.parse("2026-12-01T15:30:01Z")), true);
  assert.equal(snapshotExpired(null, Date.now()), false);
});
