// A wolt's terminal in a small glass window over the chat: to look at, not to type in. "dive in" opens the real one,
// where opener.ts says. It is the terminal page itself, so it shows whatever engine the session runs.
// The page inside is drawn at the size "dive in" would give it and only its picture is shrunk: a terminal page sizes
// the session to itself, so a small one would re-wrap the wolt's screen.
import { X } from "lucide-react";
import { Button, IconButton } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Dot } from "./ui/parts";

export function PeekWindow({
  name,
  frame,
  onClose,
  size,
  onDive,
}: {
  name: string;
  frame: string; // the terminal page's address, framed
  size: { w: number; h: number }; // the full terminal's, in px
  onClose: () => void;
  onDive: () => void;
}) {
  // shrunk to the card's width; what doesn't fit is cut off the top, the newest lines staying in sight
  const scale = Math.min(1, (Math.min(640, window.innerWidth - 24) - 18) / size.w);
  const height = Math.min(size.h * scale, window.innerHeight * 0.6 - 56);
  return (
    <Dialog
      label={`${name}'s terminal, a peek`}
      kind="card"
      onClose={onClose}
      className="peek-glass flex flex-col w-full max-w-160 mx-3 mb-32 [@media(min-width:900px)]:mb-0 bg-paper/62 backdrop-blur-2xl backdrop-saturate-150 border border-panel/70 rounded-sheet shadow-dialog overflow-hidden animate-[pop_.2s_cubic-bezier(.2,.8,.2,1)] motion-reduce:animate-none"
    >
      <div className="flex items-center gap-2 pl-4 pr-1.5 py-1.5 font-mono text-ui font-semibold">
        <Dot state="awake" />
        <span className="flex-1 min-w-0 truncate">{name}</span>
        <Button tone="main" size="sm" className="flex-none" onClick={onDive}>
          {"dive in >_"}
        </Button>
        <IconButton label="Close" size="lg" icon={<X size={18} />} onClick={onClose} />
      </div>
      <div
        className="relative self-center m-2 mt-0 overflow-hidden rounded-action bg-terminal opacity-88"
        style={{ width: size.w * scale, height }}
      >
        <iframe
          title={`${name}'s terminal, a peek`}
          src={frame}
          tabIndex={-1}
          className="absolute left-0 bottom-0 origin-bottom-left max-w-none border-0 pointer-events-none"
          style={{ width: size.w, height: size.h, transform: `scale(${scale})` }}
        />
      </div>
    </Dialog>
  );
}
