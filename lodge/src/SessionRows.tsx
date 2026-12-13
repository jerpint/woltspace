// Presentational row pieces for SessionsList: live sessions, group rooms, sleeping 1:1 chats, and stopped earlier rows.
// Built strictly from src/ui/ (Press, Button, Face) and src/index.css tokens.
import { Play } from "lucide-react";
import { preview, type Chat } from "./Home";
import { woltColor, woltFace, type Ctx } from "./Message";
import { sessionAgo, type EnrichedSession, type GroupsMode } from "./sessionsListModel";
import { Button } from "./ui/Button";
import { Face } from "./ui/Face";
import type { DOT } from "./ui/parts";
import { Press } from "./ui/Press";

export function dotState(s: EnrichedSession["state"]): keyof typeof DOT {
  if (s === "waiting") return "waiting";
  if (s === "working") return "working";
  if (s === "resting") return "resting";
  return "off";
}

function GroupFaces({ members, creatureOf }: { members: string[]; creatureOf: (wolt: string) => string | undefined }) {
  return (
    <span className="relative flex-none w-8 h-8">
      {members.slice(0, 2).map((w, i) => (
        <img
          key={w}
          src={woltFace(w, creatureOf(w))}
          alt=""
          className={`pixel absolute top-1/2 -translate-y-1/2 w-5 h-5 rounded-full bg-paper ring-2 ring-paper ${i ? "left-3" : "left-0 z-10"}`}
        />
      ))}
    </span>
  );
}

export function GroupChatRow({
  chat,
  title,
  selected,
  groupsMode,
  creatureOf,
  onClick,
}: {
  chat: Chat;
  title: string;
  selected: boolean;
  groupsMode: GroupsMode;
  creatureOf: (wolt: string) => string | undefined;
  onClick: () => void;
}) {
  const members = chat.group || [];
  const waiting = chat.fresh && chat.last.kind === "wolt";
  return (
    <Press
      press="none"
      onClick={onClick}
      aria-current={selected ? "true" : undefined}
      className={`w-full flex items-center gap-2.5 px-2.5 py-2 rounded-field border-0 text-left cursor-pointer transition-colors ${selected ? "bg-acc-tab" : "bg-transparent hover:bg-wash"}`}
    >
      <GroupFaces members={members} creatureOf={creatureOf} />
      <span className="flex-1 min-w-0">
        <span className="flex items-center gap-1.5 min-w-0">
          <b className="min-w-0 truncate font-mono text-ui font-semibold text-ink">{title || members.join(", ")}</b>
          {groupsMode === "unified" && (
            <span className="flex-none px-1.5 py-0.5 rounded-chip bg-person-chip text-ink-soft font-mono text-micro uppercase">
              {`group · ${members.length}`}
            </span>
          )}
          {waiting && (
            <span className="flex-none px-1.5 py-0.5 rounded-chip bg-acc-soft text-acc font-mono text-micro uppercase">
              new
            </span>
          )}
          <small className="ml-auto flex-none font-mono text-label text-dim">{sessionAgo(chat.last.at)}</small>
        </span>
        <span className={`block truncate text-note ${chat.fresh ? "text-ink font-medium" : "text-dim"}`}>
          {chat.last.kind === "human" ? "You: " : chat.last.wolt ? `${chat.last.wolt}: ` : ""}
          {preview(chat.last)}
        </span>
      </span>
    </Press>
  );
}

export function DirectChatRow({
  chat,
  ctx,
  selected,
  creatureOf,
  onClick,
}: {
  chat: Chat;
  ctx: Ctx;
  selected: boolean;
  creatureOf: (wolt: string) => string | undefined;
  onClick: () => void;
}) {
  const waiting = chat.fresh && chat.last.kind === "wolt";
  return (
    <Press
      press="none"
      onClick={onClick}
      aria-current={selected ? "true" : undefined}
      className={`w-full flex items-center gap-2.5 px-2.5 py-2 rounded-field border-0 text-left cursor-pointer transition-colors ${selected ? "bg-acc-tab" : "bg-transparent hover:bg-wash"}`}
    >
      <Face src={woltFace(chat.wolt, creatureOf(chat.wolt))} size="sm" state={waiting ? "waiting" : "off"} />
      <span className="flex-1 min-w-0">
        <span className="flex items-center gap-1.5 min-w-0">
          <b
            className="flex-none font-mono text-ui font-semibold truncate"
            style={{ color: woltColor(chat.wolt, ctx.wolts) }}
          >
            {chat.wolt}
          </b>
          {chat.tag && <span className="min-w-0 truncate font-mono text-meta text-dim">{chat.tag}</span>}
          {waiting && (
            <span className="flex-none px-1.5 py-0.5 rounded-chip bg-acc-soft text-acc font-mono text-micro uppercase">
              reply
            </span>
          )}
          <small className="ml-auto flex-none font-mono text-label text-dim">{sessionAgo(chat.last.at)}</small>
        </span>
        <span className={`block truncate text-note ${chat.fresh ? "text-ink font-medium" : "text-dim"}`}>
          {chat.last.kind === "human" ? "You: " : ""}
          {preview(chat.last)}
        </span>
      </span>
    </Press>
  );
}

export function LiveSessionRow({
  item,
  ctx,
  selected,
  creatureOf,
  onClick,
}: {
  item: EnrichedSession;
  ctx: Ctx;
  selected: boolean;
  creatureOf: (wolt: string) => string | undefined;
  onClick: () => void;
}) {
  const color = woltColor(item.session.wolt, ctx.wolts);
  const subline = item.chat ? preview(item.chat.last) : "";
  return (
    <Press
      press="none"
      onClick={onClick}
      aria-current={selected ? "true" : undefined}
      className={`w-full flex items-center gap-2.5 px-2.5 py-2 rounded-field border-0 text-left cursor-pointer transition-colors ${selected ? "bg-acc-tab" : "bg-transparent hover:bg-wash"}`}
    >
      <Face
        src={woltFace(item.session.wolt, creatureOf(item.session.wolt))}
        size="sm"
        state={dotState(item.state)}
        busy={item.state === "working"}
      />
      <span className="flex-1 min-w-0">
        <span className="flex items-center gap-1.5 min-w-0">
          <b className="flex-none font-mono text-ui font-semibold truncate" style={{ color }}>
            {item.session.wolt}
          </b>
          <span className="min-w-0 truncate font-mono text-meta text-dim">{item.tag}</span>
          {item.shadow && (
            <span className="flex-none px-1.5 py-0.5 rounded-chip bg-well text-ink-soft font-mono text-micro uppercase">
              no chat
            </span>
          )}
          {item.state === "waiting" && (
            <span className="flex-none px-1.5 py-0.5 rounded-chip bg-acc-soft text-acc font-mono text-micro uppercase">
              reply
            </span>
          )}
          <small className="ml-auto flex-none font-mono text-label text-dim">{sessionAgo(item.lastAt)}</small>
        </span>
        <span className={`block truncate text-note ${item.unread ? "text-ink font-medium" : "text-dim"}`}>
          {item.headline}
        </span>
        {subline && subline !== item.headline && <span className="block truncate text-small text-dim">{subline}</span>}
        {item.engineLine && <span className="block truncate font-mono text-tag text-dim">{item.engineLine}</span>}
      </span>
    </Press>
  );
}

export function EarlierSessionRow({
  item,
  ctx,
  resuming,
  creatureOf,
  onResume,
}: {
  item: EnrichedSession;
  ctx: Ctx;
  resuming: boolean;
  creatureOf: (wolt: string) => string | undefined;
  onResume: () => void;
}) {
  return (
    <div className="flex items-center gap-2 px-2.5 py-2 rounded-field opacity-80 hover:opacity-100">
      <Face src={woltFace(item.session.wolt, creatureOf(item.session.wolt))} size="sm" state="off" />
      <div className="flex-1 min-w-0">
        <div className="flex items-baseline gap-1.5">
          <b
            className="font-mono text-ui font-semibold truncate"
            style={{ color: woltColor(item.session.wolt, ctx.wolts) }}
          >
            {item.session.wolt}
          </b>
          <span className="font-mono text-meta text-dim truncate">{item.tag}</span>
          <small className="ml-auto flex-none font-mono text-label text-dim">{sessionAgo(item.lastAt)}</small>
        </div>
        <span className="block truncate text-note text-dim">{item.headline}</span>
      </div>
      <Button size="sm" tone="plain" icon={<Play size={13} />} disabled={resuming} onClick={onResume}>
        Resume
      </Button>
    </div>
  );
}
