export type Inline =
  | { t: "s"; v: string }
  | { t: "code"; v: string }
  | { t: "at"; name: string }
  | { t: "a"; href: string; c: Inline[] }
  | { t: "b" | "i" | "d"; c: Inline[] };
export type Item = { i: Inline[]; kids?: { ordered: boolean; start: number; items: { i: Inline[] }[] } };
export type Block =
  | { k: "text"; i: Inline[] }
  | { k: "h"; n: number; i: Inline[] }
  | { k: "code"; lang: string; s: string }
  | { k: "quote"; b: Block[] }
  | { k: "hr" }
  | { k: "list"; ordered: boolean; start: number; items: Item[] }
  | { k: "table"; align: (string | null)[]; head: Inline[][]; rows: Inline[][][] };
export function inline(s: string, prev?: string, nolink?: boolean): Inline[];
export function parse(text: string, depth?: number): Block[];
export function parseCached(text: string): Block[];
