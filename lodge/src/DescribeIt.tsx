// The "describe it" part of the colours window: say what you want, pick which wolt to ask, and try what it wrote.
import { useEffect, useRef, useState } from "react";
import { ask, DESCRIPTION_MAX } from "./describe";
import { postChatMessage, type Wolt } from "./room";
import { fetchWoltTheme } from "./tend";
import { Button } from "./ui/Button";
import { Pill } from "./ui/Pill";

const EVERY = 3000;
const TRIES = 100; // five minutes, then we stop asking; what the wolt writes is still offered next time

export type Askable = { wolts: Wolt[]; main?: string | null };

export function DescribeIt({
  wolts,
  main,
  onColours,
}: Askable & { onColours: (vars: Record<string, string>) => void }) {
  const [wolt, setWolt] = useState(() => wolts.find((w) => w.wolt === main)?.wolt ?? wolts[0]?.wolt ?? "");
  const [text, setText] = useState("");
  const [asking, setAsking] = useState(false);
  const [note, setNote] = useState("");
  const [written, setWritten] = useState<Record<string, string>>({});
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  // goes up when the window closes or another wolt is picked: an ask from before then stops at its next answer
  const turn = useRef(0);
  const name = wolts.find((w) => w.wolt === wolt)?.display_name || wolt;

  useEffect(() => {
    let gone = false;
    setWritten({});
    setNote("");
    setAsking(false);
    fetchWoltTheme(wolt).then((t) => !gone && t && setWritten(t.vars));
    return () => {
      gone = true;
      turn.current++;
      clearTimeout(timer.current);
    };
  }, [wolt]);

  const wait = (mine: number, before: string, last: string, left: number) => {
    timer.current = setTimeout(async () => {
      const got = await fetchWoltTheme(wolt);
      if (mine !== turn.current) return;
      const now = got ? JSON.stringify(got) : before;
      // taken only once it reads the same twice, so a file half written is not worn
      if (got && now !== before && now === last) {
        setAsking(false);
        if (Object.keys(got.vars).length) {
          setWritten(got.vars);
          setNote("");
          onColours(got.vars);
        } else setNote(`${name}'s colours did not pass the check. Ask again, maybe for more contrast.`);
      } else if (left > 0) wait(mine, before, now, left - 1);
      else {
        setAsking(false);
        setNote(`No colours yet. They will be here when ${name} has written them.`);
      }
    }, EVERY);
  };

  const send = async () => {
    const mine = turn.current;
    setAsking(true);
    setNote("");
    const had = await fetchWoltTheme(wolt);
    // without knowing what is there now, an old file could pass for the answer
    if (!had) {
      if (mine !== turn.current) return;
      setAsking(false);
      setNote("The lodge isn't answering.");
      return;
    }
    const before = JSON.stringify(had);
    const r = await postChatMessage({
      text: ask(text),
      cid: Math.random().toString(36).slice(2, 12),
      who: { [wolt]: "in" },
    });
    if (mine !== turn.current) return;
    if (!r?.ok) {
      setAsking(false);
      setNote("That didn't send.");
      return;
    }
    wait(mine, before, before, TRIES);
  };

  if (!wolt) return null;
  return (
    <div className="flex flex-col gap-2">
      <label className="flex flex-col gap-1 text-meta text-dim">
        or describe it
        <textarea
          rows={2}
          maxLength={DESCRIPTION_MAX}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="a foggy morning by the pond"
          className="w-full resize-none rounded-field border border-line bg-surface px-3 py-2 font-mono text-base text-ink"
        />
      </label>
      {wolts.length > 1 && (
        <div className="flex flex-wrap gap-1.5">
          {wolts.map((w) => (
            <Pill key={w.wolt} on={w.wolt === wolt} onClick={() => setWolt(w.wolt)}>
              {w.display_name || w.wolt}
            </Pill>
          ))}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button tone="main" size="sm" disabled={asking || !text.trim()} onClick={send}>
          {asking ? `${name} is picking colours…` : `ask ${name} ›`}
        </Button>
        {Object.keys(written).length > 0 && !asking && (
          <Pill size="lg" onClick={() => onColours(written)}>
            {`try ${name}'s colours`}
          </Pill>
        )}
      </div>
      {note && <p className="m-0 text-note">{note}</p>}
    </div>
  );
}
