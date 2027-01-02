// The page sends an upload as one Blob: a line of JSON that says what it is and where it goes, then the bytes.
// A Blob is read asynchronously and the fake uploaders in these tests answer at once, so the line is kept here as
// the Blob is made. Import this file before the page code runs.
const heads = new WeakMap();
const Real = globalThis.Blob;
globalThis.Blob = class extends Real {
  constructor(parts = [], options) {
    super(parts, options);
    if (typeof parts[0] === "string" && parts[0].endsWith("\n")) heads.set(this, parts[0]);
  }
};

/** What an upload's first line says, or {} when the body has none. */
export const about = (body) => JSON.parse(heads.get(body) || "{}");

/** The same, in the shape the fakes read: one value per name, `wolt` once per wolt, `group` "1" for a new group. */
export function asParams(body) {
  const a = about(body),
    p = new URLSearchParams();
  for (const k of ["cid", "text", "thread", "session", "page", "quote", "continued_from", "seconds", "type"])
    if (a[k] !== undefined) p.set(k, String(a[k]));
  for (const w of a.group || (a.wolt ? [a.wolt] : [])) p.append("wolt", w);
  if (a.group) p.set("group", "1");
  for (const f of a.files || []) {
    p.append("name", f.name);
    p.append("size", String(f.size));
  }
  return p;
}
