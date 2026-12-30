// Buttons a wolt offers under its words. It ends its message with one line:
//   buttons: merge deploy | show me first | wait
// or, to say under each choice what it does, with a list:
//   buttons:
//   - merge deploy: goes to main and onto your lodge
//   - wait: nothing changes
// The lines are taken off the words shown, and each choice becomes a button that says exactly its own words for you
// (never the note under it). A choice is short plain words only; a note can hold any text. Anything else (too many,
// too long, empty) and the lines stay ordinary text.
const LINE = /(?:^|\n)[ \t]*buttons:[ \t]*([^\n]+?)[ \t]*$/i;
const LIST = /(?:^|\n)[ \t]*buttons:[ \t]*((?:\n[ \t]*[-*][ \t]+[^\n]+)+)$/i;
const plain = (o) => !/[`*_<>\[\]]/.test(o);
const none = (text) => ({ text: text || "", options: [], notes: [] });

export function splitAsk(text) {
  const s = String(text || "").replace(/\s+$/, "");
  const list = LIST.exec(s),
    found = list || LINE.exec(s);
  if (!found) return none(text);
  const rows = list
    ? list[1]
        .split("\n")
        .filter((l) => l.trim())
        .map((l) => l.replace(/^[ \t]*[-*][ \t]+/, "").trim())
    : found[1].split("|").map((o) => o.trim());
  // in a list, the words before the first ": " are the choice and the rest is the note under it
  const cut = rows.map((r) => {
    const at = list ? r.indexOf(": ") : -1;
    return at < 0 ? [r, ""] : [r.slice(0, at).trim(), r.slice(at + 2).trim()];
  });
  const options = cut.map((c) => c[0]),
    notes = cut.map((c) => c[1]);
  const ok =
    options.length >= 1 &&
    options.length <= 4 &&
    options.every((o) => o && o.length <= 40 && plain(o)) &&
    notes.every((n) => n.length <= 120) && // a note is only shown (as plain text, no markdown), never sent: any characters
    new Set(options.map((o) => o.toLowerCase())).size === options.length;
  if (!ok) return none(text);
  return { text: s.slice(0, found.index).replace(/\s+$/, ""), options, notes };
}

// Allow and Deny on a terminal's permission request (mirror.py), each with its request's unseen code (32 characters)
export const isPermission = (options) =>
  options.some((o) => /^(allow|deny)(\u200b|\u200c|\u200d|\u2060){8,}$/i.test(o));

// What became of the ask: the first thing you said after it in that chat. One of its choices: that one is picked.
// Anything else: answered in your own words. Nothing yet: still open. A permission is answered by its buttons alone:
// your own words wait for it, and once it is over the lodge takes the buttons off.
export function askState(options, laterMine) {
  const words = laterMine.map((said) =>
    String(said || "")
      .trim()
      .toLowerCase(),
  );
  const first = isPermission(options) ? words.find((w) => options.some((o) => o.toLowerCase() === w)) : words[0];
  if (first === undefined) return { open: true, picked: "" };
  return { open: false, picked: options.find((o) => o.toLowerCase() === first) || "" };
}
