// Whose words a quote is, in that wolt's own colour: above the message box and in the message once sent.
import { voiceInk, woltColor } from "./Message";
import { useLook } from "./look";
import { woltName, type Wolt } from "./room";

export function QuoteBy({ wolt, wolts }: { wolt: string; wolts: Wolt[] }) {
  useLook(); // the colour is made for the look
  return (
    <div
      data-quote-from
      className="text-small font-semibold truncate"
      style={{ color: voiceInk(woltColor(wolt, wolts)) }}
    >
      {woltName(wolt, wolts)}
    </div>
  );
}
