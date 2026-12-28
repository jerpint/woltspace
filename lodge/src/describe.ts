// "Describe it": the words asked of a wolt, and what it wrote read back. The wolt is asked in an ordinary chat and
// writes wolt/lodge-theme.txt in its own folder; only what the connector's theme.py lets through reaches the page.
import { type Custom, LAYERS, plain } from "./customTheme";

export const DESCRIPTION_MAX = 300;
const NAMES = LAYERS.flatMap((l) => l.names);

export function ask(description: string): string {
  const look = description.replace(/\s+/g, " ").trim().slice(0, DESCRIPTION_MAX);
  return [
    `Lodge colours, please. The look I want: "${look}".`,
    "Write wolt/lodge-theme.txt in your folder (replace it), one `name: #rrggbb` per line and nothing else,",
    `using only these names: ${NAMES.join(", ")}.`,
    "They are for the light look, so keep the writing easy to read on its background.",
    "Then tell me in one line what you picked.",
  ].join("\n");
}

// the checked values ({"--color-acc": "#..."}) as a theme: each set by hand in the light look, the dark one follows
export function fromColours(vars: Record<string, string>): Custom {
  const out = plain();
  for (const [key, hex] of Object.entries(vars)) {
    const name = key.replace(/^--/, "");
    if (NAMES.includes(name)) out.hand[name] = { hex, in: "light" };
  }
  return out;
}
