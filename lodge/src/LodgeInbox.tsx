// A lodge phone: the mail waiting for the lodge's wolts, in a sheet. Each wolt's counts, then the messages, newest
// first, for all wolts or the one you pick. Reading only: nothing here fetches, acknowledges or wakes anything.
import { useCallback, useEffect, useRef, useState } from "react";
import { RotateCw, X } from "lucide-react";
import { Section, Dot, Row } from "./ui/parts";
import { Button, IconButton } from "./ui/Button";
import { Pill } from "./ui/Pill";
import { Grabber, Sheet } from "./ui/Sheet";
import { fetchLodgeInbox, type InboxMessage, type InboxWolt, type LodgeInboxData } from "./tend";

const age = (s: number) =>
  s < 60
    ? `${Math.floor(s)}s`
    : s < 3600
      ? `${Math.floor(s / 60)}m`
      : s < 86400
        ? `${Math.floor(s / 3600)}h`
        : `${Math.floor(s / 86400)}d`;
const waiting = (w: InboxWolt) => w.from_you + w.from_agents;

export function LodgeInboxBody() {
  const [data, setData] = useState<LodgeInboxData | null | false>(null);
  const [messages, setMessages] = useState<InboxMessage[]>([]);
  const [wolt, setWolt] = useState("");
  const [busy, setBusy] = useState(false);
  const turn = useRef(0); // a later load wins: an older answer is dropped
  const load = useCallback(async (of: string, before = "") => {
    const mine = ++turn.current;
    setBusy(true);
    const d = await fetchLodgeInbox(of, before);
    if (mine !== turn.current) return;
    setBusy(false);
    setData(d ?? false);
    if (d) setMessages((had) => (before ? [...had, ...d.messages] : d.messages));
  }, []);
  useEffect(() => {
    load("");
  }, [load]);
  const pick = (of: string) => {
    setWolt(of);
    load(of);
  };
  if (data === null) return <p className="px-4 mt-4 text-small text-dim">…</p>;
  if (data === false) return <p className="px-4 mt-4 text-small text-dim">Can't reach the lodge's inbox right now.</p>;
  if (data.off) return <p className="px-4 mt-4 text-small text-dim">The inbox is off in this lodge.</p>;
  const withMail = data.wolts.filter((w) => waiting(w) + w.being_read + w.held > 0);
  return (
    <div className="px-4 pb-6">
      <Section
        title="Waiting"
        aside={
          <IconButton press="none" size="sm" label="Refresh" icon={<RotateCw size={15} />} onClick={() => load(wolt)} />
        }
      >
        {withMail.length === 0 && <p className="text-label text-dim">No mail is waiting.</p>}
        {withMail.map((w) => (
          <Row
            key={w.wolt}
            lead={<Dot state={w.held ? "waiting" : w.from_you ? "working" : "resting"} />}
            title={w.wolt}
            line={[
              `${w.from_you} from you`,
              `${w.from_agents} from agents`,
              `${w.being_read} being read`,
              ...(w.held ? [`${w.held} held: its reader is gone`] : []),
            ].join(" · ")}
            aside={waiting(w) && w.oldest && data.now ? `oldest ${age(Math.max(0, data.now - w.oldest))}` : undefined}
            onClick={() => pick(w.wolt)}
          />
        ))}
      </Section>
      <Section title="Messages" aside="newest first">
        <div className="flex flex-wrap gap-1.5 mb-2">
          <Pill on={!wolt} disabled={busy} onClick={() => pick("")}>
            All wolts
          </Pill>
          {withMail.map((w) => (
            <Pill key={w.wolt} on={wolt === w.wolt} disabled={busy} onClick={() => pick(w.wolt)}>
              {w.wolt}
            </Pill>
          ))}
        </div>
        {messages.length === 0 && <p className="text-label text-dim">{busy ? "…" : "Nothing waiting."}</p>}
        {messages.map((m) => (
          <article key={m.seq} className="py-2 border-t first:border-t-0 border-line">
            <div className="flex items-baseline gap-2">
              <b className="flex-1 min-w-0 truncate font-mono text-note">{m.sender}</b>
              <span className="flex-none font-mono text-label text-dim">
                {m.human ? "human" : "agent"} · {m.state === "claimed" ? "being read" : m.state}
              </span>
            </div>
            <time className="block font-mono text-label text-dim" dateTime={new Date(m.at * 1000).toISOString()}>
              {new Date(m.at * 1000).toLocaleString()}
            </time>
            <pre className="m-0 mt-1 font-mono text-label text-ink whitespace-pre-wrap [overflow-wrap:anywhere] max-h-40 overflow-y-auto">
              {m.text}
            </pre>
          </article>
        ))}
        {data.next && (
          <div className="pt-2">
            <Button size="sm" tone="plain" disabled={busy} onClick={() => load(wolt, data.next || "")}>
              Load more
            </Button>
          </div>
        )}
      </Section>
    </div>
  );
}

export function LodgeInbox({ onClose }: { onClose: () => void }) {
  return (
    <Sheet
      label="Inbox"
      onClose={onClose}
      z="var(--z-index-sheet)"
      size="tall"
      head={(bye) => (
        <div className="flex-none px-4 pt-2 pb-2 border-b border-line">
          <Grabber />
          <div className="flex items-center gap-2">
            <b className="flex-1 min-w-0 truncate font-mono text-ui text-dim tracking-wide">INBOX · MAIL FOR WOLTS</b>
            <IconButton press="none" label="Close" size="md" icon={<X size={18} />} onClick={bye} />
          </div>
        </div>
      )}
    >
      {() => <LodgeInboxBody />}
    </Sheet>
  );
}
