// Swipe a message to the right to reply to it, the WhatsApp way (React.tsx puts it on each message). The chat's own
// swipe back is the same movement: a touch that starts on a message you can quote replies, and one that starts by the
// left edge of the screen, or anywhere that is no such message, still goes back.
import { useRef, type RefObject, type TouchEvent } from "react";
import { flushSync } from "react-dom";
import { addQuote, canQuote } from "./quoteStore";
import type { Msg } from "./room";

export const BACK_EDGE = 40; // px from the left of the screen that stay swipe back's
export const REPLY_AT = 56; // px of finger that make it a reply
const FAR = 72; // the message stops here, however far the finger goes

type Swipe = { x: number; y: number; dir?: "x"; armed: boolean };

// to where this quote is answered. Within the touch itself: later, an iPhone would not bring up its keyboard
function answer(chat: string, id: string) {
  const box = [...document.querySelectorAll<HTMLElement>("[data-quotes-for]")].find(
    (e) => e.dataset.quotesFor === chat,
  );
  const fields = [...(box?.querySelectorAll("textarea") || [])];
  (fields.find((f) => f.dataset.answer === id) || fields.find((f) => !f.dataset.answer))?.focus();
}

export function useSwipeReply(m: Msg, box: RefObject<HTMLElement | null>) {
  const s = useRef<Swipe | null>(null);
  const chat = m.thread || m.id;
  const settle = () => {
    const el = box.current;
    s.current = null;
    if (!el) return;
    el.style.transition = "transform .18s cubic-bezier(.2,.8,.2,1)";
    el.style.transform = "";
    el.style.removeProperty("--reply");
  };
  return {
    start: (e: TouchEvent) => {
      s.current = null;
      const t = e.touches[0];
      const own = (e.target as HTMLElement).closest?.("textarea, input, pre, .shp-code, [data-swipe-own]");
      if (m.kind !== "wolt" || !m.text || own || e.touches.length > 1) return;
      if (t.clientX < BACK_EDGE || !canQuote(chat)) return;
      e.stopPropagation(); // ours, not the chat's swipe back
      if (window.getSelection()?.isCollapsed === false) return; // words are being picked
      s.current = { x: t.clientX, y: t.clientY, armed: false };
    },
    move: (e: TouchEvent) => {
      const p = s.current,
        t = e.touches[0],
        el = box.current;
      if (!p || !el) return;
      const dx = t.clientX - p.x,
        dy = t.clientY - p.y;
      if (!p.dir) {
        if (Math.hypot(dx, dy) <= 8) return;
        // a scroll, a swipe the other way, or a hold that began to pick words
        if (dx <= Math.abs(dy) || window.getSelection()?.isCollapsed === false) {
          s.current = null;
          return;
        }
        p.dir = "x";
      }
      const armed = dx >= REPLY_AT;
      if (armed && !p.armed) navigator.vibrate?.(10);
      p.armed = armed;
      el.style.transition = "none";
      el.style.transform = `translateX(${Math.min(FAR, Math.max(0, dx))}px)`;
      el.style.setProperty("--reply", String(Math.min(1, Math.max(0, dx / REPLY_AT))));
    },
    end: () => {
      const p = s.current;
      if (!p?.dir) {
        s.current = null;
        return;
      }
      settle();
      if (!p.armed) return;
      let id = "";
      flushSync(() => {
        id = addQuote(chat, m.n, m.text || "", m.wolt);
      });
      if (id) answer(chat, id);
    },
    cancel: () => s.current && settle(),
  };
}
