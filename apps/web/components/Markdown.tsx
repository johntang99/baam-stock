import { Fragment } from "react";

import { type Block, type Inline, parse } from "@/lib/markdown";

function Inlines({ c }: { c: Inline[] }) {
  return (
    <>
      {c.map((x, i) => {
        if (x.t === "text") return <Fragment key={i}>{x.v}</Fragment>;
        if (x.t === "br") return <br key={i} />;
        if (x.t === "code") return <code key={i}>{x.v}</code>;
        if (x.t === "bold")
          return (
            <strong key={i}>
              <Inlines c={x.c} />
            </strong>
          );
        const external = /^https?:\/\//.test(x.href);
        return (
          <a key={i} href={x.href} {...(external ? { target: "_blank", rel: "noopener noreferrer" } : {})}>
            <Inlines c={x.c} />
          </a>
        );
      })}
    </>
  );
}

function BlockView({ b }: { b: Block }) {
  switch (b.t) {
    case "h": {
      const H = `h${Math.min(b.level + 1, 6)}` as "h2";
      return (
        <H id={b.id}>
          <Inlines c={b.c} />
        </H>
      );
    }
    case "p":
      return (
        <p>
          <Inlines c={b.c} />
        </p>
      );
    case "ul":
    case "ol": {
      const L = b.t;
      return (
        <L>
          {b.items.map((it, i) => (
            <li key={i}>
              <Inlines c={it} />
            </li>
          ))}
        </L>
      );
    }
    case "table":
      return (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {b.head.map((h, i) => (
                  <th key={i} style={b.align[i] ? { textAlign: b.align[i] ?? undefined } : undefined}>
                    <Inlines c={h} />
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {b.rows.map((r, j) => (
                <tr key={j}>
                  {r.map((c, i) => (
                    <td key={i} style={b.align[i] ? { textAlign: b.align[i] ?? undefined } : undefined}>
                      <Inlines c={c} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case "code":
      return (
        <pre data-lang={b.lang}>
          <code>{b.v}</code>
        </pre>
      );
    case "hr":
      return <hr />;
  }
}

// Renders a research document (lib/markdown.ts); document text is never injected as HTML.
export function Markdown({ source }: { source: string }) {
  return (
    <article className="markdown" data-testid="markdown">
      {parse(source).map((b, i) => (
        <BlockView key={i} b={b} />
      ))}
    </article>
  );
}
