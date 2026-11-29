import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";

import { checkSubmission, continuable, finalCategories, KEYWORDS, suggestCategories, SUGGEST } from "./submissions.ts";

const root = path.resolve(import.meta.dirname, "../../..");

test("keywords and numbers mirror config/collection.yaml and config/submissions.yaml", () => {
  const yml = readFileSync(path.join(root, "config/collection.yaml"), "utf8");
  for (const [cat, kws] of Object.entries(KEYWORDS)) {
    const block = yml.slice(yml.indexOf("\ncategories:"));
    const line = block.split("\n").find((l) => l.trim().startsWith(`${cat}: [`));
    assert.ok(line, cat);
    const list = line!.slice(line!.indexOf("[") + 1, line!.indexOf("]")).split(",").map((s) => s.trim());
    assert.deepEqual(list, kws, cat);
  }
  const sub = readFileSync(path.join(root, "config/submissions.yaml"), "utf8");
  for (const [k, v] of Object.entries(SUGGEST)) assert.match(sub, new RegExp(`\\n\\s+${k}: ${v}\\b`), k);
});

test("AC-59: customer demand only -> supply chain added at >= 0.6", () => {
  const s = suggestCategories("Hyperscaler customer orders rise; foundry capacity and wafer supply stay tight.");
  assert.ok(s.find((x) => x.category === "supply_chain")!.confidence >= 0.6);
  assert.deepEqual(finalCategories(["customer_demand"], s).slice(0, 2), ["customer_demand", "supply_chain"]);
});

test("request checks and continue rules", () => {
  assert.equal(checkSubmission({ input_kind: "file" }).ok, false);
  assert.equal(checkSubmission({ input_kind: "link", url: "ftp://x", user_categories: [] }).ok, false);
  assert.equal(checkSubmission({ input_kind: "link", url: "https://www.sec.gov/x", user_categories: ["bogus"] }).ok, false);
  assert.equal(checkSubmission({ input_kind: "text", text: "  " }).ok, false);
  assert.equal(checkSubmission({ input_kind: "link", url: "https://www.sec.gov/x", user_categories: ["customer_demand"] }).ok, true);
  assert.equal(continuable({ status: "verifying" }).ok, false);
  assert.equal(continuable({ status: "rejected_restricted" }, true).ok, false);
  assert.equal(continuable({ status: "duplicate" }).ok, false);
  assert.equal(continuable({ status: "duplicate" }, true).ok, true);
  assert.equal(continuable({ status: "unverified" }).ok, true);
});
