// Embedded Lodge chat drawer (/lodge-embed): New Thread Draft, locked Slack thread view, and single-pane session stream.
import { useEffect, useMemo, useRef, useState } from "react";
import { X } from "lucide-react";
import { ChatView } from "./App";
import { Composer } from "./Composer";
import { EmbedHeader } from "./EmbedHeader";
import { useEmbedController } from "./embedSend";
import { wear } from "./hats";
import { Listening } from "./Listening";
import { type Ctx, roomWolts, woltFace } from "./Message";
import { SessionSheet } from "./Profile";
import { send } from "./room";
import { roomPages } from "./roomPages";
import { ScreenCard } from "./ScreenCard";
import { replyCount, SessionThreadsSheet, shortSession } from "./SessionStream";
import { nameChats } from "./Threads";
import { IconButton } from "./ui/Button";
import { Press } from "./ui/Press";
import { QuoteCard } from "./ui/QuoteCard";

export function EmbedChat() {
  const c = useEmbedController();
  const [picker, setPicker] = useState<"" | "draft" | "stream">("");
  const [threadsOpen, setThreadsOpen] = useState(false);
  const [listening, setListening] = useState<AudioContext | null | false>(false);
  const openedAt = useRef(0); // the drawer's closings when the recording began
  const [myReacts, setMyReacts] = useState<Record<string, string>>({});
  const [expanded, setExpanded] = useState(false);

  wear(
    c.state.looks,
    c.state.faces,
    c.state.members.wolts.map((w) => w.wolt),
  );
  roomWolts.splice(0, roomWolts.length, ...c.state.members.wolts);
  useMemo(() => nameChats(c.state.names), [c.state.names]);

  const quoteText = c.draftOrigin.quote;
  useEffect(() => {
    if (c.view !== "draft" || !window.matchMedia?.("(min-width: 768px) and (pointer: fine)").matches) return;
    void quoteText;
    const t = window.setTimeout(
      () => document.querySelector<HTMLTextAreaElement>("[data-composer] textarea")?.focus(),
      40,
    );
    return () => clearTimeout(t);
  }, [c.view, quoteText]);

  const reactions = (id: string) => {
    const room = c.state.reactions?.[id] || [];
    const mine = `p:${c.state.me}`;
    if (!(id in myReacts)) return room;
    const rest = room.filter((r) => r.who !== mine);
    return myReacts[id] ? [...rest, { who: mine, emoji: myReacts[id] }] : rest;
  };
  const ctx: Ctx = {
    me: c.state.me,
    person: c.person,
    wolts: c.state.members.wolts,
    people: c.state.members.people,
    seen: c.state.seen || {},
    all: c.msgs,
    rows: true,
    compact: true,
    retry: c.onRetry,
    pages: roomPages,
    terminals: c.state.terminals,
    view: (urls) => {
      if (urls[0]) window.open(urls[0], "_blank", "noopener");
    },
    busy: (place) =>
      c.state.members.wolts.filter((w) =>
        c.state.working_in ? (c.state.working_in[w.wolt] || []).includes(place) : Boolean(c.state.working?.[w.wolt]),
      ),
    reactions,
    myReaction: (id) => reactions(id).find((r) => r.who === `p:${c.state.me}`)?.emoji,
    react: (id, emoji) => {
      setMyReacts((o) => ({ ...o, [id]: emoji }));
      send("/api/react", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id, emoji }),
      });
    },
  };

  const settledThreadId = c.isSettledThread ? c.threadId : "";
  const fullId =
    c.view === "thread" ? settledThreadId : c.streamData.primaryChatId || c.streamData.threads[0]?.id || "";
  const compId = c.view === "thread" ? c.composerSlot || c.threadId : c.view === "draft" ? "draft" : `s:${c.streamSes}`;
  const freshThreads = c.streamData.threads.filter((t) => t.fresh).length;
  const shortStream = shortSession(c.wName, c.streamSes);
  const shortThread = shortSession(c.wName, c.threadSes);
  const realReplyCount = useMemo(() => replyCount(c.activeReplies), [c.activeReplies]);

  if (c.onApp.refused)
    return (
      <div className="p-4 flex items-start gap-2 text-ink">
        <p className="m-0 flex-1 text-small">
          This app can’t open the chat. The wolt button works only in a private app that has it turned on.
        </p>
        {/* the app's own bar is gone once the chat has opened, so the way out is here */}
        {c.onApp.closable() && (
          <IconButton
            press="none"
            label="Close the chat"
            size="sm"
            icon={<X size={13} aria-hidden />}
            onClick={() => c.onApp.ask("embed-close")}
          />
        )}
      </div>
    );
  return (
    <div data-lodge-embed={c.view} className="h-full flex flex-col overflow-hidden bg-paper text-ink">
      <EmbedHeader
        view={c.view}
        wName={c.wName}
        wObj={c.wObj}
        canBackToStream={Boolean(c.streamSes || c.roots.length > 0)}
        shortStream={shortStream}
        shortThread={shortThread}
        threadSes={c.threadSes}
        threadOrigin={c.threadOrigin}
        draftLabel={c.draftLabel}
        threadCount={c.streamData.threads.length}
        freshThreads={freshThreads}
        threadsOpen={threadsOpen}
        fullId={fullId}
        framed={c.framed}
        expanded={c.inApp ? c.onApp.big : expanded}
        onClose={() => {
          if (c.inApp) c.onApp.ask("embed-close");
          else window.parent.postMessage({ shellphone: 1, type: "embed-close" }, location.origin);
        }}
        onToggleExpand={() => {
          if (c.inApp) return c.onApp.ask("embed-expand", { expanded: !c.onApp.big });
          const next = !expanded;
          setExpanded(next);
          if (c.framed) {
            window.parent.postMessage({ shellphone: 1, type: "embed-expand", expanded: next }, location.origin);
          }
        }}
        onBackToStream={() => {
          if (c.view === "thread" && c.threadSes) c.setActiveSession(c.threadSes);
          c.setNavd(true);
          c.setView("stream");
        }}
        onPickStreamSession={() => setPicker("stream")}
        onPickDraftSession={() => setPicker("draft")}
        onOpenThreads={() => setThreadsOpen(true)}
        onNewThread={() => {
          c.setNavd(true);
          c.setDraftOrigin((o) => ({ page: c.curPage || o.page, quote: "" }));
          c.setSessionTarget(c.streamSes || "recent");
          c.setView("draft");
        }}
      />

      {c.view === "thread" && c.siblingNotice && (
        <Press
          press="none"
          data-sibling-notice
          onClick={c.siblingNotice.onOpen}
          className="flex-none w-full min-h-8 px-3 py-1 border-0 border-b border-line bg-acc-wash flex items-center gap-1.5 font-mono text-caption font-semibold text-acc cursor-pointer text-left"
        >
          <span className="inline-block flex-none w-2 h-2 rounded-full bg-acc" aria-hidden />
          <span className="flex-1 min-w-0 truncate">{c.siblingNotice.label}</span>
          <span className="flex-none">View →</span>
        </Press>
      )}

      {c.view === "draft" ? (
        <div className="flex-1 min-h-0 overflow-y-auto px-3 py-2.5 flex flex-col gap-2">
          {c.draftOrigin.page ? (
            <QuoteCard
              page={c.draftOrigin.page}
              quote={c.draftOrigin.quote}
              onDismiss={
                c.draftOrigin.quote ? () => c.setDraftOrigin({ page: c.draftOrigin.page, quote: "" }) : undefined
              }
            />
          ) : null}
          <p className="m-0 text-small text-dim leading-snug">
            Starts a {c.inApp ? "chat" : "page-linked Slack thread"} on{" "}
            <b className="font-mono text-ink">{c.draftLabel}</b>. Text, voice notes, photos, and files all work as your
            first message; nothing spawns until you send.
          </p>
        </div>
      ) : c.view === "thread" ? (
        <ChatView
          list={c.activeRoot ? [c.activeRoot, ...c.activeReplies] : []}
          divider={realReplyCount || undefined}
          ctx={ctx}
          state={c.state}
          stick={c.stick}
          place={c.threadId}
        />
      ) : (
        <ChatView
          list={c.streamData.list}
          replies={c.streamData.branchReplies}
          branches={c.streamData.branchIds}
          seen={c.seen}
          open={c.openThread}
          ctx={ctx}
          state={c.state}
          stick={c.stick}
          place={c.streamData.primaryChatId || c.streamSes}
        />
      )}

      {c.error && (
        <div className="flex-none mx-3 mb-1.5 px-3 py-1.5 rounded-card border border-acc bg-panel flex items-center gap-2 font-mono text-caption text-acc">
          <span className="flex-1 truncate">{c.error}</span>
          <IconButton
            press="none"
            label="Dismiss error"
            size="sm"
            icon={<X size={13} aria-hidden />}
            onClick={() => c.setError("")}
          />
        </div>
      )}

      {c.screen && <ScreenCard screen={c.screen} onDismiss={c.onApp.drop} className="flex-none mx-3 mb-1.5" />}
      {/* Until the lodge has said whose app this is there is nobody to write to, and words typed then would be lost
          as the chat settles on that wolt's session: the box comes with the answer. */}
      <div className="flex-none relative" hidden={c.inApp && !c.wName}>
        <Composer
          key={`c:${compId}`}
          draft={`embed:${compId}`}
          wolts={c.wObj ? [c.wObj] : c.state.members.wolts}
          people={c.state.members.people}
          working={c.state.working || {}}
          host={c.state.host}
          me={c.state.me}
          canSend={Boolean(c.wName)}
          onText={c.onText}
          onFiles={c.onFiles}
          onMic={() => {
            if (!navigator.mediaDevices || !window.MediaRecorder) return c.setError("This browser can't record here.");
            openedAt.current = c.onApp.hidden;
            setListening(null);
          }}
          placeholder={
            c.view === "draft"
              ? `$ ask ${c.wName || "wolt"}…`
              : c.view === "thread"
                ? "$ reply in thread…"
                : `$ message ${(shortStream && shortStream.length <= 10 ? shortStream : c.wName) || "session"}…`
          }
        />
      </div>

      {listening !== false && (
        <Listening
          sprite={woltFace(c.wName, c.wObj?.creature)}
          audio={listening}
          cancel={c.onApp.hidden !== openedAt.current}
          onSend={(seconds) => {
            const cid = c.onVoiceStart(seconds);
            setListening(false);
            return cid;
          }}
          onDone={async (rec, cid) => {
            setListening(false);
            await c.onVoiceDone(rec, cid);
          }}
          onBlocked={() =>
            c.setError(
              c.inApp
                ? "The microphone is blocked. Allow it for this app in your browser, then try again."
                : "Microphone access is blocked for this frame.",
            )
          }
        />
      )}

      {picker && c.wName && (
        <SessionSheet
          wolt={c.wName}
          current={picker === "draft" ? c.previewSes : c.streamSes}
          onClose={() => setPicker("")}
          onNew={() => {
            const m = picker;
            setPicker("");
            c.setSessionTarget("new");
            if (m !== "draft") {
              c.setDraftOrigin((o) => ({ page: c.curPage || o.page, quote: "" }));
              c.setNavd(true);
              c.setView("draft");
            }
          }}
          onPick={(name) => {
            const m = picker;
            setPicker("");
            if (m === "draft") c.setSessionTarget(name);
            else c.setActiveSession(name);
          }}
        />
      )}

      {threadsOpen && (
        <SessionThreadsSheet
          label={shortStream || c.wName}
          threads={c.streamData.threads}
          onSelect={c.openThread}
          onClose={() => setThreadsOpen(false)}
        />
      )}
    </div>
  );
}
