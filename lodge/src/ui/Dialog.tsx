// A dialog: a box over the page that wants an answer. Radix does the behaviour, the same way every time: Tab stays
// inside, Escape and a tap outside close it, focus goes back to where it came from, and the page behind is out of
// reach for a keyboard and a screen reader. This file is only the look. Shaped after shadcn/ui's dialog.
import * as Base from "@radix-ui/react-dialog";
import type { ReactNode } from "react";

const AT = { center: "items-center", bottom: "items-end" } as const;
const LAYER = { dialog: "z-dialog", viewer: "z-viewer" } as const; // viewer: over an opened page or picture

export function Dialog({
  label,
  onClose,
  at = "center",
  layer = "dialog",
  className = "",
  children,
}: {
  label: string; // what the dialog asks, for a screen reader; not drawn
  onClose: () => void;
  at?: keyof typeof AT;
  layer?: keyof typeof LAYER;
  className?: string; // its width and margins
  children: ReactNode;
}) {
  return (
    <Base.Root open onOpenChange={(open) => !open && onClose()}>
      <Base.Portal>
        <Base.Overlay className={`fixed inset-0 ${LAYER[layer]} bg-scrim-light animate-[fadein_.12s_ease-out]`} />
        <div className={`fixed inset-0 ${LAYER[layer]} flex justify-center pointer-events-none ${AT[at]}`}>
          <Base.Content
            aria-describedby={undefined}
            className={`pointer-events-auto relative rounded-2xl bg-paper border border-line p-4 shadow-lift outline-none animate-[rise_.18s_cubic-bezier(.2,.8,.2,1)] ${className}`}
          >
            <Base.Title className="sr-only">{label}</Base.Title>
            {children}
          </Base.Content>
        </div>
      </Base.Portal>
    </Base.Root>
  );
}
