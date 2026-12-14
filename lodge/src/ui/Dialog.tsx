// A dialog: a box over the page that wants an answer. Radix does the behaviour, the same way every time: Tab stays
// inside, Escape and a tap outside close it, focus goes back to where it came from, and the page behind is out of
// reach for a keyboard and a screen reader. This file is only the look. Shaped after shadcn/ui's dialog.
import * as Base from "@radix-ui/react-dialog";
import type { ReactNode, SyntheticEvent } from "react";

// prompt: a short question that rises from the bottom over a light veil. window: a small window in the middle, over a
// deeper, blurred veil; it brings its own padding. card: a card from the bottom on a phone, in the middle on a wide
// screen, over a deep veil; the caller draws the whole box (background, corners, padding, grabber). full: the whole
// screen, no veil, nothing outside it to tap; the caller draws it (a file opened to read).
const KIND = {
  prompt: {
    at: "items-end",
    veil: "bg-scrim-light animate-[fadein_.12s_ease-out]",
    box: "bg-paper rounded-frame border border-line p-4 shadow-lift animate-[rise_.18s_cubic-bezier(.2,.8,.2,1)]",
  },
  window: {
    at: "items-center px-4",
    veil: "bg-scrim-deep backdrop-blur-[3px] animate-[fadein_.18s_ease-out]",
    box: "bg-paper rounded-frame shadow-dialog overflow-hidden animate-[pop_.2s_cubic-bezier(.2,.8,.2,1)]",
  },
  card: {
    at: "items-end [@media(min-width:900px)]:items-center",
    veil: "bg-scrim-deep animate-[fadein_.15s_ease-out]",
    box: "",
  },
  full: {
    at: "items-stretch",
    veil: "",
    box: "w-full",
  },
} as const;
// viewer: over an opened page or picture. modal: an invite over another dialog. context: about one message, over all.
const LAYER = { dialog: "z-dialog", modal: "z-modal", viewer: "z-viewer", context: "z-context" } as const;
// a dialog is drawn in a portal, but React still bubbles its events to the parent that opened it: a card opened from a
// message keeps its taps and touches from reaching the message (a touch there would start a hold). Stopping the click
// also hides it from Radix, which closes on a touch only at its click: so a tap on the card's veil closes it here.
// A full screen keeps its touches, as the file viewer always did, and lets its clicks go.
const stop = (e: SyntheticEvent) => e.stopPropagation();
const OWN = {
  card: { onClick: stop, onTouchStart: stop, onTouchEnd: stop },
  full: { onTouchStart: stop, onTouchMove: stop, onTouchEnd: stop },
} as const;

export function Dialog({
  label,
  onClose,
  kind = "prompt",
  layer = "dialog",
  className = "",
  children,
}: {
  label: string; // what the dialog asks, for a screen reader; not drawn
  onClose: () => void;
  kind?: keyof typeof KIND;
  layer?: keyof typeof LAYER;
  className?: string; // its width and margins (a card: the whole box)
  children: ReactNode;
}) {
  const k = KIND[kind],
    keep = kind === "card" || kind === "full" ? OWN[kind] : {},
    veil =
      kind === "card"
        ? {
            ...keep,
            onClick: (e: SyntheticEvent) => {
              e.stopPropagation();
              onClose();
            },
          }
        : keep;
  return (
    <Base.Root open onOpenChange={(open) => !open && onClose()}>
      <Base.Portal>
        <Base.Overlay {...veil} className={`fixed inset-0 ${LAYER[layer]} ${k.veil}`} />
        <div {...keep} className={`fixed inset-0 ${LAYER[layer]} flex justify-center pointer-events-none ${k.at}`}>
          <Base.Content
            aria-describedby={undefined}
            className={`pointer-events-auto relative outline-none ${k.box} ${className}`}
          >
            <Base.Title className="sr-only">{label}</Base.Title>
            {children}
          </Base.Content>
        </div>
      </Base.Portal>
    </Base.Root>
  );
}
