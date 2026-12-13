// A dialog: a box over the page that wants an answer. Radix does the behaviour, the same way every time: Tab stays
// inside, Escape and a tap outside close it, focus goes back to where it came from, and the page behind is out of
// reach for a keyboard and a screen reader. This file is only the look. Shaped after shadcn/ui's dialog.
import * as Base from "@radix-ui/react-dialog";
import type { ReactNode } from "react";

// prompt: a short question that rises from the bottom over a light veil. window: a small window in the middle, over a
// deeper, blurred veil; it brings its own padding.
const KIND = {
  prompt: {
    at: "items-end",
    veil: "bg-scrim-light animate-[fadein_.12s_ease-out]",
    box: "rounded-frame border border-line p-4 shadow-lift animate-[rise_.18s_cubic-bezier(.2,.8,.2,1)]",
  },
  window: {
    at: "items-center px-4",
    veil: "bg-scrim-deep backdrop-blur-[3px] animate-[fadein_.18s_ease-out]",
    box: "rounded-frame shadow-dialog overflow-hidden animate-[pop_.2s_cubic-bezier(.2,.8,.2,1)]",
  },
} as const;
// viewer: over an opened page or picture. modal: an invite over another dialog.
const LAYER = { dialog: "z-dialog", modal: "z-modal", viewer: "z-viewer" } as const;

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
  className?: string; // its width and margins
  children: ReactNode;
}) {
  const k = KIND[kind];
  return (
    <Base.Root open onOpenChange={(open) => !open && onClose()}>
      <Base.Portal>
        <Base.Overlay className={`fixed inset-0 ${LAYER[layer]} ${k.veil}`} />
        <div className={`fixed inset-0 ${LAYER[layer]} flex justify-center pointer-events-none ${k.at}`}>
          <Base.Content
            aria-describedby={undefined}
            className={`pointer-events-auto relative bg-paper outline-none ${k.box} ${className}`}
          >
            <Base.Title className="sr-only">{label}</Base.Title>
            {children}
          </Base.Content>
        </div>
      </Base.Portal>
    </Base.Root>
  );
}
