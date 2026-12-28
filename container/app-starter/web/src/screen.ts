// What the wolt button tells the wolt: the labels (data-wolt) of what is on screen right now. The button reads this
// twice a second while the chat is open, and the owner sees it before sending. README.md says how to label a part.
const MOST = 600;
const LABEL = "[data-wolt]";
const words = (el: Element | null | undefined) => el?.textContent?.trim().replace(/\s+/g, " ") ?? "";

// The field last used stays first while it is on screen: a tap on the wolt button is not a move away from it.
let used: Element | null = null;
for (const kind of ["focusin", "input"])
  addEventListener(kind, (e) => {
    const part = (e.target as Element).closest?.(LABEL);
    if (part) used = part;
  });

function onScreen(el: Element, bottom: number) {
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0 && r.bottom > 56 && r.top < bottom && !el.closest("[data-wolt-skip]");
}

export function screen() {
  // Pages left behind stay in the document; only the last one not hidden is in front.
  const page = [...document.querySelectorAll(".ion-page[data-page]")]
    .filter((p) => !p.closest(".ion-page-hidden") && !p.classList.contains("ion-page-invisible"))
    .pop();
  const here = { title: page?.getAttribute("data-page") || document.title, path: location.pathname, note: "" };
  if (!page) return here;
  const parts = [...page.querySelectorAll(LABEL)].filter((p) => onScreen(p, innerHeight));
  if (used && parts.includes(used)) parts.unshift(...parts.splice(parts.indexOf(used), 1));
  const lines = [...new Set(parts.map((p) => p.getAttribute("data-wolt") || words(p)).filter(Boolean))];
  for (const line of lines) {
    const room = MOST - here.note.length - 1;
    if (room < 20) break;
    here.note += (here.note ? "\n" : "") + (line.length > room ? `${line.slice(0, room - 1)}…` : line);
  }
  return here;
}
Object.assign(window, { woltScreen: screen });
