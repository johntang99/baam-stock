import assert from "node:assert/strict";
import { test } from "node:test";

import { countsFromItems, decodeCursor, encodeCursor, matrixOf, page, PAGE_SIZE, RESTRICTED_PLACEHOLDER } from "./collection.ts";
import { collectionFixture, POLICY_ITEM } from "./data/fixture-collection.ts";

const { run, items } = collectionFixture("NVDA", 540); // SYNTHETIC

test("fixture counts are aggregated from the items, never hand-filled (DC collection_runs.counts)", () => {
  assert.deepEqual(run.counts, countsFromItems(items));
  const c = run.counts as Record<string, number>;
  assert.equal(c.fetched, 540);
  assert.equal(c.kept + c.duplicate + c.excluded + c.pending_review + c.failed, c.fetched);
  assert.ok(c.excluded_restricted > 0);
});

test("filtered totals equal the matrix cell, row and column totals (AC-58)", () => {
  const m = matrixOf(run.counts as Record<string, unknown>);
  for (const [ch, row] of Object.entries(m))
    for (const [cat, n] of Object.entries(row)) assert.equal(page(items, { channel: ch, category: cat }).total, n, `${ch}/${cat}`);
  const byChannel = (run.counts as { by_channel: Record<string, number> }).by_channel;
  for (const [ch, n] of Object.entries(byChannel)) assert.equal(page(items, { channel: ch }).total, n);
  const c = run.counts as Record<string, number>;
  assert.equal(page(items, { disposition: "excluded" }).total, c.excluded);
  assert.equal(page(items, { disposition: "fetch_failed" }).total, c.failed);
  assert.equal(page(items, { disposition: "kept" }).total, c.kept);
});

test("paging walks every item once in item_id order", () => {
  const seen: string[] = [];
  let cursor: string | undefined;
  for (let i = 0; i < 20; i++) {
    const p = page(items, { cursor });
    seen.push(...p.items.map((x) => x.item_id));
    if (!p.next_cursor) break;
    cursor = p.next_cursor;
  }
  assert.equal(seen.length, 540);
  assert.deepEqual(seen, [...seen].sort());
  assert.equal(decodeCursor(encodeCursor(250)), 250);
  assert.equal(decodeCursor("bogus"), 0);
});

test("focus returns the page holding the cited item, filters cleared", () => {
  const p = page(items, { channel: "macro", focus: POLICY_ITEM });
  assert.ok(p.focus_found);
  assert.equal(p.offset, Math.floor(312 / PAGE_SIZE) * PAGE_SIZE);
  assert.ok(p.items.some((x) => x.item_id === POLICY_ITEM));
  assert.equal(page(items, { focus: "ci_missing" }).focus_found, false);
});

test("restricted items are a placeholder only and never match a search", () => {
  const r = page(items, { disposition: "excluded_restricted" }).items;
  assert.ok(r.length > 0);
  for (const x of r) {
    assert.equal(x.title, RESTRICTED_PLACEHOLDER);
    assert.equal(x.snippet, null);
    assert.deepEqual(x.mentions, []);
  }
  assert.ok(page(items, { q: "Restricted" }).items.every((x) => x.disposition !== "excluded_restricted"));
});
