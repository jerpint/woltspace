// Replying to particular words: select them in an agent's message and a Reply button appears by the selection; what you
// picked waits above the message box. One quote is answered in the message box. With two or more, each has its own
// field, and all of them go as one message.
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Reply, X } from "lucide-react";
import { Button, IconButton } from "./ui/Button";
import { addQuote, answerQuote, dropQuote } from "./quoteStore";
import { QuoteBy } from "./QuoteBy";
import type { Quote } from "./quotes.js";
import type { Wolt } from "./room";

type Picked = {
  n: number;
  by?: string;
  words: string;
  whole: string;
  before: string;
  range: Range;
  left: number;
  top: number;
};

// the selection, when all of it is inside one message of this chat
function picked(chat: string): Picked | null {
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || !sel.rangeCount) return null;
  const range = sel.getRangeAt(0);
  const holder = (node: Node) =>
    (node instanceof Element ? node : node.parentElement)?.closest<HTMLElement>("[data-quotable]");
  const message = holder(range.startContainer);
  if (!message || message.dataset.quotable !== chat || holder(range.endContainer) !== message) return null;
  const words = sel.toString().trim();
  if (!words) return null;
  const lead = document.createRange();
  lead.selectNodeContents(message);
  lead.setEnd(range.startContainer, range.startOffset);
  const box = range.getBoundingClientRect();
  // on a phone its own handles and Copy menu surround the selection, so ours docks just above the message box
  const composer = window.matchMedia?.("(hover: none)").matches
    ? [...document.querySelectorAll<HTMLElement>("[data-composer]")].find((e) => e.offsetParent)
    : undefined;
  const dock = composer?.getBoundingClientRect();
  return {
    n: Number(message.dataset.quoteN) || 0,
    by: message.dataset.quoteBy,
    words,
    whole: message.textContent || "",
    before: lead.toString(),
    range: range.cloneRange(),
    left: dock ? dock.left + dock.width / 2 - 45 : Math.max(8, Math.min(box.left, window.innerWidth - 110)),
    top: dock ? dock.top - 48 : box.top > 52 ? box.top - 44 : box.bottom + 8,
  };
}

export function ReplyToSelection({ chat, onQuoted }: { chat: string; onQuoted: (id: string) => void }) {
  const [at, setAt] = useState<Picked | null>(null);
  useEffect(() => {
    let dragging = false,
      leaving = 0;
    const look = () => {
      clearTimeout(leaving);
      const next = dragging ? null : picked(chat);
      // a tap on Reply can drop a phone's selection before the tap lands, so the button stays a moment longer
      if (next || dragging) setAt(next);
      else leaving = window.setTimeout(() => setAt(null), 300);
    };
    const down = (e: PointerEvent) => {
      if ((e.target as Element).closest?.("[data-quote-reply]")) return;
      if (e.pointerType === "mouse") dragging = true; // the button waits for the drag to end, out of its way
      setAt(null);
    };
    const up = () => {
      dragging = false;
      setTimeout(look);
    };
    // a phone keeps its selection through a scroll, so the button follows it
    const away = () => (window.matchMedia?.("(hover: none)").matches ? look() : setAt(null));
    document.addEventListener("pointerdown", down, true);
    document.addEventListener("pointerup", up, true);
    document.addEventListener("pointercancel", up, true);
    document.addEventListener("selectionchange", look);
    document.addEventListener("scroll", away, true);
    return () => {
      clearTimeout(leaving);
      document.removeEventListener("pointerdown", down, true);
      document.removeEventListener("pointerup", up, true);
      document.removeEventListener("pointercancel", up, true);
      document.removeEventListener("selectionchange", look);
      document.removeEventListener("scroll", away, true);
    };
  }, [chat]);
  if (!at) return null;
  return createPortal(
    <div data-quote-reply className="fixed z-context" style={{ left: at.left, top: at.top }}>
      <Button
        tone="main"
        onPointerDown={(e) => e.preventDefault()}
        onMouseDown={(e) => e.preventDefault()}
        onClick={() => {
          const id = addQuote(chat, at.n, at.words, at.by, at);
          window.getSelection()?.removeAllRanges();
          setAt(null);
          if (id) onQuoted(id);
        }}
      >
        <Reply size={14} aria-hidden /> Reply
      </Button>
    </div>,
    document.body,
  );
}

// What you typed follows its quote: into its own field when a second quote joins it, back into the message box when it is
// the only one left.
export function useFoldedAnswer(chat: string, quotes: Quote[], text: string, setText: (t: string) => void) {
  const count = quotes.length;
  const now = useRef({ quotes, text, setText });
  now.current = { quotes, text, setText };
  const was = useRef(quotes);
  useEffect(() => {
    const before = was.current;
    const { quotes, text, setText } = now.current;
    was.current = quotes;
    if (before.length === 1 && count > 1 && text.trim()) {
      answerQuote(chat, before[0].id, text);
      setText("");
    } else if (count === 1 && before.length > 1 && quotes[0].answer) {
      setText([quotes[0].answer, text].filter((v) => v.trim()).join("\n"));
      answerQuote(chat, quotes[0].id, "");
    }
  }, [chat, count]);
}

export function QuoteBoxes({
  chat,
  quotes,
  wolts,
  onNext,
  onDone,
}: {
  chat: string;
  quotes: Quote[];
  wolts: Wolt[];
  onNext: (id: string) => void; // Enter: on to the next quote's field
  onDone: () => void; // Enter on the last one: to the message box
}) {
  if (!quotes.length) return null;
  const each = quotes.length > 1;
  return (
    <div className="flex flex-col gap-2 mb-2 max-h-72 overflow-y-auto overscroll-contain">
      {quotes.map((q, i) => (
        <div key={q.id} data-pending-quote className="rounded-field border border-line bg-paper px-3 py-2">
          <div className="flex items-start gap-2">
            <blockquote className="m-0 flex-1 min-w-0 pl-2.5 border-0 border-l-2 border-acc text-small leading-snug text-ink-soft break-words whitespace-pre-wrap">
              {q.by && <QuoteBy wolt={q.by} wolts={wolts} />}
              <div className="line-clamp-2">{q.text}</div>
            </blockquote>
            <IconButton
              press="none"
              size="xs"
              tone="plain"
              label="Remove quote"
              icon={<X size={14} aria-hidden />}
              onClick={() => dropQuote(chat, q.id)}
            />
          </div>
          {each && (
            <textarea
              data-answer={q.id}
              rows={1}
              value={q.answer}
              aria-label={`Reply to quote ${i + 1}`}
              placeholder="$ reply to this"
              onChange={(e) => answerQuote(chat, q.id, e.target.value)}
              onKeyDown={(e) => {
                if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing || "ontouchstart" in window) return;
                e.preventDefault();
                const next = quotes[i + 1];
                if (next) onNext(next.id);
                else onDone();
              }}
              className="block w-full mt-1.5 resize-none field-sizing-content max-h-28 bg-panel border border-line rounded-field px-2.5 py-1.5 text-base leading-snug text-ink outline-none focus:shadow-[0_0_0_1px_var(--color-acc)] placeholder:font-mono placeholder:text-dim"
            />
          )}
        </div>
      ))}
    </div>
  );
}
