// "Describe it": the words asked of a wolt, and what it wrote read back. The wolt is asked in an ordinary chat and
// writes wolt/lodge-theme.txt in its own folder; only what the connector's theme.py lets through reaches the page.
import { toLch } from "./colour";
import { type Custom, LAYERS, plain } from "./customTheme";

export const DESCRIPTION_MAX = 300;
const DARK_BELOW = 0.5; // OKLCH lightness of the page
// the last six have no layer of their own, but a dark set fails the connector's reading check without them
const NAMES = [
  ...LAYERS.flatMap((l) => l.names),
  "color-chrome-raised",
  "color-pane-head",
  "color-bubble-glass",
  "color-ink-mid",
  "color-ink-soft",
  "color-working-ink",
];

export function ask(description: string): string {
  const look = description.replace(/\s+/g, " ").trim().slice(0, DESCRIPTION_MAX);
  return [
    `Lodge colours, please. The look I want: "${look}".`,
    "Write wolt/lodge-theme.txt in your folder (replace it), one `name: #rrggbb` per line and nothing else,",
    `using only these names: ${NAMES.join(", ")}.`,
    "Make them as light or as dark as that look calls for (night or neon: dark backgrounds, light writing),",
    "bold where it is bold, and keep the writing easy to read on its background.",
    "Then tell me in one line what you picked.",
  ].join("\n");
}

// the checked values ({"--color-acc": "#..."}) as a theme: each set by hand in the look they were made for, which the
// wolt's page colour tells; the other look follows
export function fromColours(vars: Record<string, string>): Custom {
  const out = plain();
  const paper = vars["--color-paper"];
  const look = paper && toLch(paper).l < DARK_BELOW ? "dark" : "light";
  for (const [key, hex] of Object.entries(vars)) {
    const name = key.replace(/^--/, "");
    if (NAMES.includes(name)) out.hand[name] = { hex, in: look };
  }
  return out;
}
