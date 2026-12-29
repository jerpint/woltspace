// The quotes waiting above each chat's message box. Kept outside the box, like drafts, so they are still there when you
// come back to the chat. A chat takes quotes only while a message box for it is on screen.
import { useCallback, useSyncExternalStore } from "react";
import { clipQuote, inReadingOrder, occurrence, type Quote } from "./quotes.js";

const waiting = new Map<string, Quote[]>();
const boxes = new Map<string, Set<() => void>>();
const NONE: Quote[] = [];
let last = 0;

// the picked words stay lit where the browser can do that without changing the message
function paint() {
  if (typeof Highlight === "undefined" || !CSS.highlights) return;
  const ranges = [...waiting.values()].flat().flatMap((q) => (q.range ? [q.range] : []));
  CSS.highlights.set("lodge-quoted", new Highlight(...ranges));
}

function put(chat: string, list: Quote[]) {
  if (list.length) waiting.set(chat, list);
  else waiting.delete(chat);
  paint();
  for (const tell of boxes.get(chat) || []) tell();
}

export const canQuote = (chat: string) => !!boxes.get(chat)?.size;
export const quotesFor = (chat: string) => waiting.get(chat) || NONE;

/** Quote a passage of a message: `range` when it was selected, otherwise the whole message. */
export function addQuote(
  chat: string,
  n: number,
  words: string,
  by?: string, // the wolt that wrote them
  from?: { whole: string; before: string; range: Range },
) {
  const text = clipQuote(words);
  if (!text) return "";
  const q: Quote = {
    id: `q${++last}`,
    text,
    by,
    answer: "",
    n,
    at: from?.before.length || 0,
    occurrence: from ? occurrence(from.whole, from.before, text) : 0,
    range: from?.range,
  };
  put(chat, inReadingOrder([...quotesFor(chat), q]));
  return q.id;
}

export const answerQuote = (chat: string, id: string, answer: string) =>
  put(
    chat,
    quotesFor(chat).map((q) => (q.id === id ? { ...q, answer } : q)),
  );
export const dropQuote = (chat: string, id: string) =>
  put(
    chat,
    quotesFor(chat).filter((q) => q.id !== id),
  );
export const clearQuotes = (chat: string) => put(chat, []);

export function useQuotes(chat: string): Quote[] {
  const listen = useCallback(
    (tell: () => void) => {
      if (!chat) return () => {};
      const set = boxes.get(chat) || new Set<() => void>();
      boxes.set(chat, set.add(tell));
      return () => {
        set.delete(tell);
      };
    },
    [chat],
  );
  return useSyncExternalStore(listen, () => quotesFor(chat));
}
