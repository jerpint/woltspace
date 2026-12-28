// Draws the tree mdparse.js reads out of a message. Never raw HTML: every piece is a React element or plain text.
import { memo, type ReactNode } from "react";
import { parseCached, type Block, type Inline } from "./mdparse.js";

function Inl({ nodes, names }: { nodes: Inline[]; names: Set<string> }): ReactNode {
  return (
    <>
      {nodes.map((n, i) => {
        switch (n.t) {
          case "s":
            return n.v;
          case "a":
            return (
              <a
                key={i}
                href={n.href}
                target="_blank"
                rel="noopener noreferrer"
                onClick={(e) => e.stopPropagation()}
                className="text-acc underline break-all"
              >
                <Inl nodes={n.c} names={names} />
              </a>
            );
          case "b":
            return (
              <b key={i}>
                <Inl nodes={n.c} names={names} />
              </b>
            );
          case "i":
            return (
              <i key={i}>
                <Inl nodes={n.c} names={names} />
              </i>
            );
          case "d":
            return (
              <s key={i}>
                <Inl nodes={n.c} names={names} />
              </s>
            );
          case "code":
            return (
              <code key={i} className="font-mono text-ui bg-paper border border-line rounded px-1">
                {n.v}
              </code>
            );
          case "at":
            return names.has(n.name.toLowerCase()) ? (
              <b key={i} className="text-acc font-semibold">
                @{n.name}
              </b>
            ) : (
              "@" + n.name
            );
        }
      })}
    </>
  );
}

const HEAD = ["", "text-lead font-bold", "text-reading font-bold", "text-chat font-semibold"];
const CELL = "px-2 py-1 border border-line align-top min-w-[4.5rem] break-normal [overflow-wrap:normal]";

function Blocks({ blocks, names, wrap }: { blocks: Block[]; names: Set<string>; wrap?: boolean }) {
  return (
    <>
      {blocks.map((b, i) => {
        switch (b.k) {
          case "text":
            return (
              <div key={i}>
                <Inl nodes={b.i} names={names} />
              </div>
            );
          case "h":
            return (
              <div key={i} role="heading" aria-level={b.n} className={`leading-snug ${HEAD[Math.min(b.n, 3)]}`}>
                <Inl nodes={b.i} names={names} />
              </div>
            );
          case "hr":
            return <hr key={i} className="border-0 border-t border-line my-1" />;
          case "quote":
            return (
              <blockquote key={i} className="m-0 pl-2.5 border-l-[3px] border-line text-dim flex flex-col gap-1.5">
                <Blocks blocks={b.b} names={names} wrap={wrap} />
              </blockquote>
            );
          case "code":
            return (
              <pre
                key={i}
                className={`m-0 bg-paper border border-line rounded-lg px-2.5 py-2 font-mono text-note leading-snug ${
                  wrap
                    ? "whitespace-pre-wrap [overflow-wrap:anywhere]" // all of it in view: nothing to scroll to
                    : "overflow-x-auto whitespace-pre [overflow-wrap:normal]"
                }`}
              >
                <code>{b.s}</code>
              </pre>
            );
          case "list":
            return <List key={i} l={b} names={names} top />;
          case "table":
            return (
              <div key={i} className="max-w-full overflow-x-auto">
                <table className="border-collapse text-ui leading-snug">
                  <thead>
                    <tr>
                      {b.head.map((h, c) => (
                        <th
                          key={c}
                          style={{ textAlign: (b.align[c] || "left") as "left" }}
                          className={`${CELL} bg-paper font-semibold`}
                        >
                          <Inl nodes={h} names={names} />
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {b.rows.map((r, y) => (
                      <tr key={y}>
                        {r.map((x, c) => (
                          <td
                            key={c}
                            style={b.align[c] ? { textAlign: b.align[c] as "left" } : undefined}
                            className={CELL}
                          >
                            <Inl nodes={x} names={names} />
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
        }
      })}
    </>
  );
}

type L = { ordered: boolean; start: number; items: { i: Inline[]; kids?: L }[] };
function List({ l, names, top }: { l: L; names: Set<string>; top?: boolean }) {
  const Tag = l.ordered ? "ol" : "ul";
  return (
    <Tag
      start={l.ordered && l.start !== 1 ? l.start : undefined}
      className={`m-0 ${l.ordered ? "list-decimal" : top ? "list-disc" : "list-[circle]"} ${top ? "pl-5" : "pl-4 mt-0.5"} flex flex-col gap-0.5`}
    >
      {l.items.map((it, i) => (
        <li key={i}>
          <Inl nodes={it.i} names={names} />
          {it.kids && <List l={it.kids} names={names} />}
        </li>
      ))}
    </Tag>
  );
}

// A message with no markdown is one text block: drawn bare, exactly like plain text. Otherwise the blocks stack with a small gap.
// `wrap`: long lines of a code block fold inside it. For a message you decide on (it offers choices, or a terminal
// waits for your answer): the whole command is read without scrolling sideways.
export const Markdown = memo(function Markdown({
  text,
  names,
  wrap,
}: {
  text: string;
  names: Set<string>;
  wrap?: boolean;
}) {
  const blocks = parseCached(text);
  if (blocks.length === 1 && blocks[0].k === "text") return <Inl nodes={blocks[0].i} names={names} />;
  return (
    <div className="flex flex-col gap-1.5 min-w-0">
      <Blocks blocks={blocks} names={names} wrap={wrap} />
    </div>
  );
});
