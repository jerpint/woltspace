// A wolt's terminal in a small glass window over the chat: to look at, not to type in. "dive in" opens the real one,
// where opener.ts says. It is the terminal page itself, so it shows whatever engine the session runs.
import { X } from "lucide-react";
import { Button, IconButton } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Dot } from "./ui/parts";

export function PeekWindow({
  name,
  frame,
  onClose,
  onDive,
}: {
  name: string;
  frame: string; // the terminal page's address, framed
  onClose: () => void;
  onDive: () => void;
}) {
  return (
    <Dialog
      label={`${name}'s terminal, a peek`}
      kind="card"
      onClose={onClose}
      className="peek-glass flex flex-col w-full max-w-160 h-3/5 mx-3 mb-32 [@media(min-width:900px)]:mb-0 bg-paper/62 backdrop-blur-2xl backdrop-saturate-150 border border-panel/70 rounded-sheet shadow-dialog overflow-hidden animate-[pop_.2s_cubic-bezier(.2,.8,.2,1)] motion-reduce:animate-none"
    >
      <div className="flex items-center gap-2 pl-4 pr-1.5 py-1.5 font-mono text-ui font-semibold">
        <Dot state="awake" />
        <span className="flex-1 min-w-0 truncate">{name}</span>
        <Button tone="main" size="sm" className="flex-none" onClick={onDive}>
          {"dive in >_"}
        </Button>
        <IconButton label="Close" size="lg" icon={<X size={18} />} onClick={onClose} />
      </div>
      <iframe
        title={`${name}'s terminal, a peek`}
        src={frame}
        tabIndex={-1}
        className="flex-1 min-h-0 m-2 mt-0 border-0 rounded-action bg-terminal opacity-88 pointer-events-none"
      />
    </Dialog>
  );
}
