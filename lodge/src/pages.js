// A page an agent posted, made ready for its sealed frame (see Page.tsx). Kept apart from the app so it can be tested.
//   sealed(html) → the frame's whole document: the policy that keeps it off the internet first, the lock, then the small helper a
//     page talks to the room through (window.shellphone), then the agent's own HTML
//   after(have, got) → the room's changes not seen yet, in order (a refetch can repeat some)

// Nothing from outside: no scripts, styles, pictures, fonts or forms from any address; only what's written in the page.
export const POLICY =
  "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:; font-src data:; form-action 'none'; base-uri 'none'; webrtc 'block'";

// Before anything of the page's runs: no address lookups ahead of time, and no WebRTC (Safari's engine ignores the
// policy's webrtc rule, so the browser's own calls are taken away). From softie's seal test, contract section 4.
const LOCK =
  `<meta http-equiv="x-dns-prefetch-control" content="off">` +
  `<script>(()=>{for(const k of ['RTCPeerConnection','webkitRTCPeerConnection','RTCDataChannel','RTCSessionDescription','RTCIceCandidate','mozRTCPeerConnection'])try{Object.defineProperty(window,k,{value:undefined,writable:false,configurable:false})}catch(e){}})()</script>`;

// What a page sees: shellphone.me, shellphone.changes, shellphone.change(op), shellphone.onChange(fn). It draws only
// what the room confirmed, in the room's order, so everyone ends with the same board.
const HELPER = `<script>
window.shellphone = (() => {
  let seen = 0, on = () => {}; const all = [];
  addEventListener("message", (e) => {
    const d = e.data; if (e.source !== parent || !d || d.shellphone !== 1) return;
    if (d.type === "init") api.me = d.me;
    if (d.type === "init" || d.type === "changes") for (const c of d.changes) if (c.n > seen) { seen = c.n; all.push(c); on(c, all); }
  });
  const api = { me: null, changes: all, change: (op) => parent.postMessage({ shellphone: 1, type: "change", op }, "*"),
                say: (text) => parent.postMessage({ shellphone: 1, type: "say", text: String(text) }, "*"),
                onChange: (fn) => { on = fn; all.forEach((c) => fn(c, all)); } };
  addEventListener("DOMContentLoaded", () => parent.postMessage({ shellphone: 1, type: "ready" }, "*"));
  return api;
})();
</script>`;

// A tapped web link can't leave the frame (it's sealed): it asks the app instead, and the app shows you the address and
// opens it only when you tap Open. Only https links, only on a tap; the page itself still reaches nothing.
const LINKS =
  `<script>addEventListener("click",(e)=>{const a=e.target&&e.target.closest&&e.target.closest("a[href]");if(!a)return;` +
  `let u;try{u=new URL(a.getAttribute("href"),"https://x.invalid/")}catch(_){return}if(u.protocol!=="https:"||u.hostname==="x.invalid")return;` +
  `e.preventDefault();parent.postMessage({shellphone:1,type:"link",url:u.href},"*")},true);</script>`;

// A wolt's site (and any sealed page) can offer an answer to tap: any element with data-say="the words". The app shows the words and sends
// them into the chat only when you tap Send. A page can never say anything for you by itself.
const SAYS =
  `<script>addEventListener("click",(e)=>{const b=e.target&&e.target.closest&&e.target.closest("[data-say]");if(!b)return;` +
  `e.preventDefault();parent.postMessage({shellphone:1,type:"say",text:String(b.getAttribute("data-say"))},"*")},true);</script>`;

// the words a board asks to send, or "" when they aren't sendable: plain text of a sane length
export function sayOf(d) {
  if (!d || d.type !== "say" || typeof d.text !== "string") return "";
  const text = d.text.replace(/[\u0000-\u0008\u000b-\u001f\u007f]/g, "").trim();
  return text && text.length <= 500 ? text : "";
}

// the address a page asks to open, or "" when it isn't one: https only, of a sane length
export function linkOf(d) {
  if (!d || d.type !== "link" || typeof d.url !== "string" || d.url.length > 2000) return "";
  try {
    const u = new URL(d.url);
    return u.protocol === "https:" ? u.href : "";
  } catch {
    return "";
  }
}

// In a chat bubble the frame can't run the board handshake yet: the first time the page reaches for window.shellphone
// (however it gets there: a name of its own for it, pulling out change, or shellphone["change"]), it says so once and the
// chat shows it as a tile that opens full screen, where its board works.
const TOLD =
  `<script>(()=>{const api=window.shellphone;let told=false;Object.defineProperty(window,"shellphone",{configurable:false,` +
  `get(){if(!told){told=true;parent.postMessage({shellphone:1,type:"board"},"*");}return api;}});})();</script>`;

export function sealed(html, inline = false) {
  const body = String(html || "").replace(/^﻿?\s*<!doctype[^>]*>/i, ""); // ours goes first, or the page is drawn in quirks mode
  return (
    `<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${POLICY}">` +
    `${LOCK}<meta name="viewport" content="width=device-width,initial-scale=1">${HELPER}${LINKS}${SAYS}${inline ? TOLD : ""}${body}`
  );
}

// A page of a wolt's own site, sealed for the tray like any page. One thing more than a posted page has: a tap on a link
// to another page of the same site asks the app to show that page here ("go", with the path it works out from where
// this page is). The frame still goes nowhere by itself; the app checks the path and fetches the page as it did this one.
export function sealedSite(html, page) {
  // the page's name goes into a script: only a name the room itself would fetch is written there, and never a "<"
  const name = goOf({ type: "go", path: String(page || "") }) || "index.html";
  const at = JSON.stringify("https://x.invalid/" + name).replace(/</g, "\\u003c");
  const GO =
    `<script>addEventListener("click",(e)=>{const a=e.target&&e.target.closest&&e.target.closest("a[href]");if(!a)return;` +
    `const h=a.getAttribute("href")||"";if(h.charAt(0)==="#")return;let u;try{u=new URL(h,${at})}catch(_){return}if(u.hostname!=="x.invalid")return;` +
    `e.preventDefault();parent.postMessage({shellphone:1,type:"go",path:u.pathname.slice(1)},"*")},true);</script>`;
  const body = String(html || "").replace(/^\uFEFF?\s*<!doctype[^>]*>/i, "");
  return (
    `<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${POLICY}">` +
    `${LOCK}<meta name="viewport" content="width=device-width,initial-scale=1">${LINKS}${SAYS}${GO}${body}`
  );
}

// the page of the site a sealed site page asks to go to, or "": plain names a few folders deep, an .html page, as the room itself checks
export function goOf(d) {
  if (!d || d.type !== "go" || typeof d.path !== "string") return "";
  const p = d.path.endsWith("/") || d.path === "" ? d.path + "index.html" : d.path;
  return /^[A-Za-z0-9_][A-Za-z0-9_.-]{0,80}(\/[A-Za-z0-9_][A-Za-z0-9_.-]{0,80}){0,5}$/.test(p) && p.endsWith(".html")
    ? p
    : "";
}

// The origin of an address the room names, when it is truly another place than the page (`here`, the page's own
// origin), as the browser reads both; "" when it is the same place, isn't a plain https origin, or can't be read.
export function otherOrigin(base, here) {
  try {
    const u = new URL(String(base || ""));
    return u.protocol === "https:" && u.origin !== here && u.origin === base ? u.origin : "";
  } catch {
    return "";
  }
}

export function after(have, got) {
  const last = have.length ? have[have.length - 1].n : 0;
  return (got || [])
    .filter((c) => c && typeof c.n === "number" && c.n > last)
    .sort((a, b) => a.n - b.n)
    .filter((c, i, all) => i === 0 || c.n !== all[i - 1].n);
}

// One look at the room for an open page. cur: what the viewer has ({v, title, by, html, changes}, v 0 before the first
// load). get(after, v) asks GET /api/page and gives its answer, "missing" (the room has no such page), or null (couldn't
// reach the room). Gives back { page } (the new whole state: a new version comes with its whole board, swapped in only
// once both are in hand), { fresh } (new changes for the same version), or { error: "missing" | "unreachable" }, with
// cur left as it was so the next look starts from the same place.
export async function look(cur, get) {
  const last = cur.v && cur.changes.length ? cur.changes[cur.changes.length - 1].n : 0;
  const got = await get(last, cur.v);
  if (got === "missing") return { error: "missing" };
  if (!got || typeof got !== "object") return { error: "unreachable" };
  if (typeof got.html === "string" && got.v !== cur.v) {
    let all = got.changes;
    if (last) {
      // what came back starts after the old board; the new version needs all of it
      const whole = await get(0, got.v);
      if (whole === "missing") return { error: "missing" };
      if (!whole || typeof whole !== "object") return { error: "unreachable" };
      all = whole.changes;
    }
    return { page: { v: got.v, title: got.title, by: got.by, html: got.html, changes: after([], all) } };
  }
  return { fresh: after(cur.changes, got.changes) };
}

// Frame-originated changes are data, never evidence of a person's approval.
// Limit each viewer to five accepted changes in any rolling second.
export function changeGate(id, clock = () => performance.now()) {
  let accepted = [];
  return (op) => {
    const now = clock();
    accepted = accepted.filter((t) => now - t < 1000);
    if (accepted.length >= 5 || op === undefined) return null;
    let body;
    try {
      body = JSON.stringify({ id, op });
    } catch {
      return null;
    }
    if (body.length > 4200) return null;
    accepted.push(now);
    return body;
  };
}
