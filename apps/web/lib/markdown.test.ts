import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { inline, parse, plain } from "./markdown.ts";

test("inline: bold, code, links and plain text", () => {
  assert.deepEqual(inline("a **b** `c` [d](https://e.f)"), [
    { t: "text", v: "a " },
    { t: "bold", c: [{ t: "text", v: "b" }] },
    { t: "text", v: " " },
    { t: "code", v: "c" },
    { t: "text", v: " " },
    { t: "link", href: "https://e.f", c: [{ t: "text", v: "d" }] },
  ]);
  assert.deepEqual(inline("no ** close"), [{ t: "text", v: "no ** close" }]);
});

test("parse: headings, table with alignment, lists, code, rule, paragraph breaks", () => {
  const md = [
    "# 标题 One",
    "",
    "line one  ",
    "line two",
    "",
    "| A | B |",
    "|---|---:|",
    "| x | **1** |",
    "",
    "- one",
    "- two",
    "  continued",
    "",
    "1. first",
    "2. second",
    "",
    "```mermaid",
    "flowchart TB",
    "```",
    "",
    "---",
  ].join("\n");
  const b = parse(md);
  assert.deepEqual(b.map((x) => x.t), ["h", "p", "table", "ul", "ol", "code", "hr"]);
  const h = b[0] as Extract<(typeof b)[number], { t: "h" }>;
  assert.equal(h.level, 1);
  assert.equal(h.id, "标题-one");
  const p = b[1] as Extract<(typeof b)[number], { t: "p" }>;
  assert.equal(p.c.some((x) => x.t === "br"), true);
  const t = b[2] as Extract<(typeof b)[number], { t: "table" }>;
  assert.deepEqual(t.align, [null, "right"]);
  assert.equal(plain(t.rows[0][1]), "1");
  const ul = b[3] as Extract<(typeof b)[number], { t: "ul" | "ol" }>;
  assert.equal(plain(ul.items[1]), "two continued");
  const code = b[5] as Extract<(typeof b)[number], { t: "code" }>;
  assert.equal(code.lang, "mermaid");
  assert.equal(code.v, "flowchart TB");
});

test("parse never turns document text into markup it cannot represent", () => {
  const b = parse("<script>alert(1)</script>");
  assert.equal(b.length, 1);
  assert.equal(plain((b[0] as { c: Parameters<typeof plain>[0] }).c), "<script>alert(1)</script>");
});

test("the published research documents parse: every table row has its header's column count", () => {
  for (const f of ["AI_Business_Outlook_2027_ZH.md", "PDCA.md"]) {
    const b = parse(readFileSync(new URL(`../../../docs/research/${f}`, import.meta.url), "utf8"));
    assert.ok(b.filter((x) => x.t === "h").length >= 5, f);
    for (const t of b.filter((x) => x.t === "table")) {
      const tb = t as Extract<(typeof b)[number], { t: "table" }>;
      for (const r of tb.rows) assert.equal(r.length, tb.head.length, `${f}: ${plain(tb.head[0])}`);
    }
  }
});
