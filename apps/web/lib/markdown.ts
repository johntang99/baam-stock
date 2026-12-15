// A small Markdown reader for the research documents (docs/research/*.md) shown under /admin/research.
// Supports what those documents use: headings, paragraphs (trailing-two-space line breaks), bold, inline code, links,
// bullet and numbered lists, tables (with column alignment), fenced code blocks and horizontal rules. The output is a
// plain tree rendered by React, so no HTML from the document is ever injected.

export type Inline =
  | { t: "text"; v: string }
  | { t: "bold"; c: Inline[] }
  | { t: "code"; v: string }
  | { t: "link"; href: string; c: Inline[] }
  | { t: "br" };

export type Align = "left" | "right" | "center" | null;

export type Block =
  | { t: "h"; level: number; c: Inline[]; id: string }
  | { t: "p"; c: Inline[] }
  | { t: "ul" | "ol"; items: Inline[][] }
  | { t: "table"; head: Inline[][]; align: Align[]; rows: Inline[][][] }
  | { t: "code"; lang: string; v: string }
  | { t: "hr" };

const LINK = /^\[([^\]]+)\]\(([^)\s]+)\)/;

export function inline(src: string): Inline[] {
  const out: Inline[] = [];
  let buf = "";
  const flush = () => {
    if (buf) out.push({ t: "text", v: buf });
    buf = "";
  };
  let i = 0;
  while (i < src.length) {
    const rest = src.slice(i);
    if (rest.startsWith("**")) {
      const end = src.indexOf("**", i + 2);
      if (end > i + 2) {
        flush();
        out.push({ t: "bold", c: inline(src.slice(i + 2, end)) });
        i = end + 2;
        continue;
      }
    }
    if (rest[0] === "`") {
      const end = src.indexOf("`", i + 1);
      if (end > i) {
        flush();
        out.push({ t: "code", v: src.slice(i + 1, end) });
        i = end + 1;
        continue;
      }
    }
    if (rest[0] === "[") {
      const m = LINK.exec(rest);
      if (m) {
        flush();
        out.push({ t: "link", href: m[2], c: inline(m[1]) });
        i += m[0].length;
        continue;
      }
    }
    buf += rest[0];
    i += 1;
  }
  flush();
  return out;
}

function lineWithBreak(line: string): Inline[] {
  return /\s{2,}$/.test(line) ? [...inline(line.trimEnd()), { t: "br" }] : inline(line.trim());
}

const cells = (line: string) =>
  line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());

const isSep = (line: string) => /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/.test(line);

function alignOf(c: string): Align {
  const l = c.startsWith(":"), r = c.endsWith(":");
  return l && r ? "center" : r ? "right" : l ? "left" : null;
}

export function slug(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, "-")
    .replace(/^-+|-+$/g, "");
}

export function parse(md: string): Block[] {
  const lines = md.replace(/\r\n/g, "\n").split("\n");
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i += 1;
      continue;
    }
    const fence = /^```(\S*)/.exec(line);
    if (fence) {
      const body: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].startsWith("```")) body.push(lines[i++]);
      i += 1;
      blocks.push({ t: "code", lang: fence[1], v: body.join("\n") });
      continue;
    }
    const h = /^(#{1,6})\s+(.*)$/.exec(line);
    if (h) {
      blocks.push({ t: "h", level: h[1].length, c: inline(h[2]), id: slug(h[2]) });
      i += 1;
      continue;
    }
    if (/^(-{3,}|\*{3,})\s*$/.test(line)) {
      blocks.push({ t: "hr" });
      i += 1;
      continue;
    }
    if (line.trim().startsWith("|") && i + 1 < lines.length && isSep(lines[i + 1])) {
      const head = cells(line).map(inline);
      const align = cells(lines[i + 1]).map(alignOf);
      i += 2;
      const rows: Inline[][][] = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) rows.push(cells(lines[i++]).map(inline));
      blocks.push({ t: "table", head, align, rows });
      continue;
    }
    const bullet = /^\s*[-*]\s+/, num = /^\s*\d+\.\s+/;
    if (bullet.test(line) || num.test(line)) {
      const re = bullet.test(line) ? bullet : num;
      const items: Inline[][] = [];
      while (i < lines.length && re.test(lines[i])) {
        let text = lines[i].replace(re, "");
        i += 1;
        while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !bullet.test(lines[i]) && !num.test(lines[i])) {
          text += ` ${lines[i].trim()}`;
          i += 1;
        }
        items.push(inline(text));
      }
      blocks.push({ t: re === bullet ? "ul" : "ol", items });
      continue;
    }
    const para: Inline[] = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(#{1,6}\s|```|\s*[-*]\s|\s*\d+\.\s|\s*\|)/.test(lines[i]) &&
      !/^(-{3,}|\*{3,})\s*$/.test(lines[i])
    ) {
      if (para.length && para[para.length - 1].t !== "br") para.push({ t: "text", v: " " });
      para.push(...lineWithBreak(lines[i]));
      i += 1;
    }
    if (para.length) blocks.push({ t: "p", c: para });
    else i += 1;
  }
  return blocks;
}

export function plain(c: Inline[]): string {
  return c.map((x) => (x.t === "text" || x.t === "code" ? x.v : x.t === "br" ? " " : plain(x.c))).join("");
}
