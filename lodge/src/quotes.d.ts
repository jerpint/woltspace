export type Quote = {
  id: string;
  text: string;
  by?: string; // the wolt whose words they are
  answer: string;
  n: number; // the message's place in the chat
  at: number; // where in the message the passage starts
  occurrence: number;
  range?: Range; // the picked words, to keep them lit
};
export declare const MAX_QUOTE: number;
export declare function clipQuote(s: string): string;
export declare function occurrence(whole: string, before: string, passage: string): number;
export declare function inReadingOrder(quotes: Quote[]): Quote[];
export declare function composeQuoted(quotes: Quote[], text: string): string;
export declare function readQuoted(
  message: string,
): { quotes: { text: string; answer: string; occurrence: number; by: string }[]; also: string } | null;
export declare function previewText(message: string): string;
export declare function hasAnswer(quotes: Quote[], text: string): boolean;
