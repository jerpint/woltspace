// A small markdown reader for chat messages: text in, a plain tree out (no HTML ever). Markdown.tsx draws the tree.
// Anything that is not clearly markdown stays text, and a message with no block syntax comes back as ONE text block,
// so it looks exactly as it did before. Tests: node --test web/tests/markdown.test.mjs

const URL_RE = /https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"]/y;
const LINK_RE = /\[([^\]\n]+)\]\((https?:\/\/[^\s<>()]+(?:\([^\s<>()]*\)[^\s<>()]*)*)\)/y;
const CODE_RE = /`[^`\n]+`/y;
const BOLD_RE = /\*\*([^*\n]+)\*\*/y;
const STAR_RE = /\*([^\s*](?:[^*\n]*[^\s*])?)\*/y;
const UNDER_RE = /_([^\s_](?:[^_\n]*[^\s_])?)_/y;
const STRIKE_RE = /~~([^\s~](?:[^~\n]*[^\s~])?)~~/y;
const AT_RE = /@([\w-]+)/y;
const word = (c) => !!c && /\w/.test(c);
const hit = (re, s, i) => {
  re.lastIndex = i;
  return re.exec(s);
};

/** Inline nodes: {t:"s",v} text, {t:"a",href,c}, {t:"b"|"i"|"d",c}, {t:"code",v}, {t:"at",name}. `prev` is the char before s. */
export function inline(s, prev = " ", nolink = false) {
  const out = [];
  let buf = "",
    i = 0;
  const put = (n, len) => {
    if (buf) out.push({ t: "s", v: buf });
    buf = "";
    out.push(n);
    i += len;
  };
  while (i < s.length) {
    const c = s[i],
      before = i ? s[i - 1] : prev;
    let m = null;
    if (c === "h" && !nolink && (m = hit(URL_RE, s, i))) {
      put({ t: "a", href: m[0], c: [{ t: "s", v: m[0] }] }, m[0].length);
      continue;
    }
    if (c === "[" && !nolink && (m = hit(LINK_RE, s, i))) {
      put({ t: "a", href: m[2], c: inline(m[1], "[", true) }, m[0].length);
      continue;
    }
    if (c === "`" && (m = hit(CODE_RE, s, i))) {
      put({ t: "code", v: m[0].slice(1, -1) }, m[0].length);
      continue;
    }
    if (c === "*") {
      if (s[i + 1] === "*") {
        if ((m = hit(BOLD_RE, s, i))) {
          put({ t: "b", c: inline(m[1], "*", nolink) }, m[0].length);
          continue;
        }
      } else if (!word(before) && (m = hit(STAR_RE, s, i)) && !word(s[i + m[0].length])) {
        put({ t: "i", c: inline(m[1], "*", nolink) }, m[0].length);
        continue;
      }
    }
    if (c === "_" && !word(before) && (m = hit(UNDER_RE, s, i)) && !word(s[i + m[0].length])) {
      put({ t: "i", c: inline(m[1], "_", nolink) }, m[0].length);
      continue;
    }
    if (c === "~" && s[i + 1] === "~" && (m = hit(STRIKE_RE, s, i))) {
      put({ t: "d", c: inline(m[1], "~", nolink) }, m[0].length);
      continue;
    }
    if (c === "@" && /\s/.test(before) && (m = hit(AT_RE, s, i))) {
      put({ t: "at", name: m[1] }, m[0].length);
      continue;
    }
    buf += c;
    i++;
  }
  if (buf) out.push({ t: "s", v: buf });
  return out;
}

const blank = (l) => !l.trim();
const FENCE = /^ *(`{3,}|~{3,})[ \t]*([^\s`]*)[^`]*$/;
const HEAD = /^ {0,3}(#{1,6})[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$/;
const HR = /^ {0,3}([-*_])(?: *\1){2,} *$/;
const QUOTE = /^ {0,3}> ?/;
const ITEM = /^( *)([-*+]|\d{1,9}[.)])[ \t]+(\S.*)$/;
const DELIM = /^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$/;

const cells = (l) => {
  let s = l.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|") && !s.endsWith("\\|")) s = s.slice(0, -1);
  return s.split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));
};

function list(lines, at) {
  const first = ITEM.exec(lines[at]),
    base = first[1].length;
  const top = { ordered: /^\d/.test(first[2]), start: /^\d/.test(first[2]) ? parseInt(first[2], 10) : 1, items: [] };
  let last = null,
    j = at;
  const done = () => {
    for (const it of top.items) {
      it.i = inline(it.raw.join("\n"));
      delete it.raw;
      if (it.kids)
        for (const k of it.kids.items) {
          k.i = inline(k.raw.join("\n"));
          delete k.raw;
        }
    }
  };
  while (j < lines.length) {
    const l = lines[j];
    if (blank(l)) {
      // a blank line keeps the list going only if the next line is another item of it
      let k = j;
      while (k < lines.length && blank(lines[k])) k++;
      const n = k < lines.length ? ITEM.exec(lines[k]) : null;
      if (!n || n[1].length < base || (n[1].length < base + 2 && /^\d/.test(n[2]) !== top.ordered)) break;
      j = k;
      continue;
    }
    const m = ITEM.exec(l);
    if (m) {
      const ind = m[1].length;
      if (ind < base || (ind < base + 2 && /^\d/.test(m[2]) !== top.ordered)) break; // a different kind of list starts a new one
      if (ind >= base + 2 && top.items.length) {
        // one level of nesting: anything deeper joins it
        const p = top.items[top.items.length - 1];
        p.kids ||= { ordered: /^\d/.test(m[2]), start: /^\d/.test(m[2]) ? parseInt(m[2], 10) : 1, items: [] };
        last = { raw: [m[3]] };
        p.kids.items.push(last);
      } else {
        last = { raw: [m[3]] };
        top.items.push(last);
      }
    } else if (last && /^ {2,}\S/.test(l) && l.search(/\S/) >= base + 2) last.raw.push(l.trim());
    else break;
    j++;
  }
  done();
  return [{ k: "list", ordered: top.ordered, start: top.start, items: top.items }, j];
}

/** Text → blocks: {k:"text",i}, {k:"h",n,i}, {k:"code",lang,s}, {k:"quote",b}, {k:"hr"}, {k:"list",ordered,start,items:[{i,kids?}]}, {k:"table",align,head,rows}. */
export function parse(text, depth = 0) {
  const lines = text.split("\n");
  const blocks = [];
  let buf = [],
    n = 0,
    any = false;
  const flush = (more) => {
    let b = buf;
    buf = [];
    if (any) while (b.length && blank(b[0])) b.shift();
    if (more) while (b.length && blank(b[b.length - 1])) b.pop();
    if (b.length) blocks.push({ k: "text", i: inline(b.join("\n")) });
  };
  const add = (b) => {
    flush(true);
    blocks.push(b);
    any = true;
  };
  while (n < lines.length) {
    const l = lines[n];
    let m;
    if ((m = FENCE.exec(l))) {
      const re = new RegExp(`^ *${m[1][0] === "`" ? "`" : "~"}{${m[1].length},}[ \\t]*$`);
      let j = n + 1;
      while (j < lines.length && !re.test(lines[j])) j++;
      if (j < lines.length) {
        add({ k: "code", lang: m[2], s: lines.slice(n + 1, j).join("\n") });
        n = j + 1;
        continue;
      }
    }
    if ((m = HEAD.exec(l))) {
      add({ k: "h", n: m[1].length, i: inline(m[2]) });
      n++;
      continue;
    }
    if (HR.test(l)) {
      add({ k: "hr" });
      n++;
      continue;
    }
    if (QUOTE.test(l) && depth < 3) {
      const q = [];
      while (n < lines.length && QUOTE.test(lines[n])) q.push(lines[n++].replace(QUOTE, ""));
      add({ k: "quote", b: parse(q.join("\n"), depth + 1) });
      continue;
    }
    if (l.includes("|") && n + 1 < lines.length && lines[n + 1].includes("|") && DELIM.test(lines[n + 1])) {
      const head = cells(l),
        d = cells(lines[n + 1]);
      if (head.length === d.length) {
        const rows = [];
        let j = n + 2;
        while (j < lines.length && !blank(lines[j]) && lines[j].includes("|")) {
          const r = cells(lines[j++]);
          rows.push(head.map((_, c) => inline(r[c] || "")));
        }
        add({
          k: "table",
          align: d.map((c) =>
            c[0] === ":" ? (c.endsWith(":") ? "center" : "left") : c.endsWith(":") ? "right" : null,
          ),
          head: head.map((c) => inline(c)),
          rows,
        });
        n = j;
        continue;
      }
    }
    if (ITEM.test(l)) {
      const [b, j] = list(lines, n);
      add(b);
      n = j;
      continue;
    }
    buf.push(l);
    n++;
  }
  if (!any) return [{ k: "text", i: inline(text) }]; // not markdown: the message exactly as typed
  flush(false);
  return blocks;
}

const cache = new Map(); // messages re-render often: one parse per text
export function parseCached(text) {
  let b = cache.get(text);
  if (!b) {
    b = parse(text);
    if (cache.size >= 400) cache.delete(cache.keys().next().value);
    cache.set(text, b);
  }
  return b;
}
