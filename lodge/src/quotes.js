// Quoting words from a chat into your next message: the parts with no screen in them.

export const MAX_QUOTE = 2048; // the same limit as a quote from a site page (container/lib/page_origin.py)

export function clipQuote(s) {
  const t = s.replace(/\r\n?/g, "\n").trim();
  return t.length > MAX_QUOTE ? `${t.slice(0, MAX_QUOTE)}…` : t;
}

/** Which time this is that the passage turns up in its message, or 0 when it only turns up once. */
export function occurrence(whole, before, passage) {
  if (whole.split(passage).length <= 2) return 0;
  return before.split(passage).length;
}

/** Quotes in the order their passages sit in the chat, not the order they were picked. */
export const inReadingOrder = (quotes) => [...quotes].sort((a, b) => a.n - b.n || a.at - b.at);

// The message that is sent is numbered and labelled, so the agent can't run one answer into the next:
//   [2 quote replies]
//
//   1. Quote from pip: "their words"
//      Reply: yours
//
//   Also: anything else
// The name is the wolt that wrote the words: in a group chat every wolt reads this, and only one of them is answered.
// One quote has no header and no number. A second line of a quote or an answer is indented past its label.

const block = (q, number) => {
  const inset = number ? "   " : "";
  const more = (s) => s.replace(/\n/g, `\n${inset}   `);
  const words = `Quote${q.by ? ` from ${q.by}` : ""}: "${more(q.text)}"${q.occurrence ? ` (occurrence ${q.occurrence})` : ""}`;
  const lines = [number ? `${number}. ${words}` : words];
  if (q.answer) lines.push(`${inset}Reply: ${more(q.answer)}`);
  return lines.join("\n");
};

const write = (quotes, also) => {
  const many = quotes.length > 1;
  const parts = quotes.map((q, i) => block(q, many ? i + 1 : 0));
  if (many) parts.unshift(`[${quotes.length} quote replies]`);
  if (also) parts.push(`Also: ${also.replace(/\n/g, "\n      ")}`);
  return parts.join("\n\n");
};

/** With one quote the message box is its answer; with more, the box is anything else you have to say, at the end. */
export function composeQuoted(quotes, text) {
  const list = inReadingOrder(quotes).map((q) => ({ ...q, answer: q.answer.trim() }));
  const rest = text.trim();
  if (list.length > 1) return write(list, rest);
  const only = list[0];
  return write([{ ...only, answer: [only.answer, rest].filter(Boolean).join("\n") }], "");
}

/** A sent message taken apart again, so the chat can draw it clean. Null for anything not written exactly as above. */
export function readQuoted(message) {
  if (!/^(\[\d+ quote replies\]\n|Quote(?: from \S+)?: ")/.test(message)) return null;
  const many = message.startsWith("[");
  const inset = many ? "   " : "";
  const quotes = [];
  let also = "",
    field = null,
    blanks = 0;
  for (const line of many ? message.split("\n").slice(1) : message.split("\n")) {
    const head = many
      ? line.match(/^\d+\. Quote(?: from (\S+))?: "(.*)$/)
      : line.match(/^Quote(?: from (\S+))?: "(.*)$/);
    if (head) {
      quotes.push({ text: head[2], answer: "", occurrence: 0, by: head[1] || "" });
      field = "text";
    } else if (quotes.length && line.startsWith(`${inset}Reply: `)) {
      quotes.at(-1).answer = line.slice(inset.length + 7);
      field = "answer";
    } else if (many && line.startsWith("Also: ")) {
      also = line.slice(6);
      field = "also";
    } else if (line.startsWith(`${inset}   `)) {
      const more = "\n".repeat(blanks + 1) + line.slice(inset.length + 3);
      if (field === "also") also += more;
      else if (field) quotes.at(-1)[field] += more;
      else return null;
    } else if (line) return null;
    else {
      blanks++;
      continue;
    }
    blanks = 0;
  }
  for (const q of quotes) {
    const end = q.text.match(/^([\s\S]*)"(?: \(occurrence (\d+)\))?$/);
    if (!end) return null;
    q.text = end[1];
    q.occurrence = Number(end[2] || 0);
  }
  // anything that would not be written back the same way is left as plain words
  return quotes.length && write(quotes, also) === message ? { quotes, also } : null;
}

/** For a one-line preview: what you said, without the quotes it answers. */
export function previewText(message) {
  const read = readQuoted(message);
  return read ? [...read.quotes.map((q) => q.answer), read.also].filter(Boolean).join(" · ") : message;
}

/** Something of yours to send with the quotes: a bare quote says nothing. */
export const hasAnswer = (quotes, text) => !!text.trim() || quotes.some((q) => q.answer.trim());
