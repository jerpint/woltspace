// Top bar of /lodge-embed across draft, locked Slack thread, and single-pane session stream views.
import { ArrowLeft, ExternalLink, FileText, Lock, MessagesSquare, Minus, Plus, Zap } from "lucide-react";
import type { EmbedView } from "./embedSend";
import { woltFace } from "./Message";
import type { PageOrigin, Wolt } from "./room";
import { IconButton } from "./ui/Button";
import { Face } from "./ui/Face";
import { Chip } from "./ui/parts";
import { Pill } from "./ui/Pill";
import { shortPagePath } from "./ui/QuoteCard";

export function EmbedHeader({
  view,
  wName,
  wObj,
  canBackToStream,
  shortStream,
  shortThread,
  threadSes,
  threadOrigin,
  draftLabel,
  threadCount,
  freshThreads,
  threadsOpen,
  fullId,
  framed,
  onBackToStream,
  onPickStreamSession,
  onPickDraftSession,
  onOpenThreads,
  onNewThread,
}: {
  view: EmbedView;
  wName: string;
  wObj?: Wolt;
  canBackToStream: boolean;
  shortStream: string;
  shortThread: string;
  threadSes: string;
  threadOrigin?: PageOrigin;
  draftLabel: string;
  threadCount: number;
  freshThreads: number;
  threadsOpen: boolean;
  fullId: string;
  framed: boolean;
  onBackToStream: () => void;
  onPickStreamSession: () => void;
  onPickDraftSession: () => void;
  onOpenThreads: () => void;
  onNewThread: () => void;
}) {
  return (
    <header className="flex-none min-h-11 px-2.5 py-1.5 border-b border-line bg-pane-head flex items-center gap-1.5">
      {view === "thread" ? (
        <>
          <Pill onClick={onBackToStream} title="Back to session stream" icon={<ArrowLeft size={12} aria-hidden />}>
            {shortThread || wName || "session"}
          </Pill>
          {threadOrigin?.page && (
            <Chip title={threadOrigin.page} icon={<FileText size={12} aria-hidden className="text-acc" />}>
              {shortPagePath(threadOrigin.page)}
            </Chip>
          )}
          <span className="flex-1" />
          {shortThread && (
            <Chip title={`Locked to ${threadSes}`} icon={<Lock size={11} aria-hidden className="text-dim" />}>
              locked
            </Chip>
          )}
        </>
      ) : (
        <>
          {view === "draft" && canBackToStream && (
            <Pill onClick={onBackToStream} title="Back to stream" icon={<ArrowLeft size={12} aria-hidden />}>
              Stream
            </Pill>
          )}
          {wName && (
            <span className="inline-flex items-center gap-1.5 min-w-0">
              <Face src={woltFace(wName, wObj?.creature)} size="sm" />
              <b className="font-mono text-ui truncate">{wName}</b>
            </span>
          )}
          {view === "stream" && wName && (
            <Pill
              onClick={onPickStreamSession}
              title="Switch viewed session"
              icon={<Zap size={12} aria-hidden className="text-acc" />}
            >
              {shortStream || "+ new session"}
            </Pill>
          )}
          <span className="flex-1" />
          {view === "draft" && wName && (
            <Pill
              onClick={onPickDraftSession}
              title="Choose session for this new thread"
              icon={<Zap size={12} aria-hidden className="text-acc" />}
            >
              {draftLabel}
            </Pill>
          )}
          {view === "stream" && threadCount > 0 && (
            <Pill
              on={threadsOpen || freshThreads > 0}
              onClick={onOpenThreads}
              title="Threads in this session"
              icon={<MessagesSquare size={12} aria-hidden />}
            >
              {`${threadCount}${freshThreads ? ` · ${freshThreads} new` : ""}`}
            </Pill>
          )}
          {view === "stream" && (
            <Pill onClick={onNewThread} title="Start a new page thread" icon={<Plus size={12} aria-hidden />}>
              Thread
            </Pill>
          )}
        </>
      )}
      <IconButton
        press="none"
        label="Open in Lodge"
        size="sm"
        icon={<ExternalLink size={15} aria-hidden />}
        onClick={() => window.open(fullId ? `/#c=${encodeURIComponent(fullId)}` : "/", "_blank", "noopener")}
      />
      {framed && (
        <IconButton
          press="none"
          label="Minimize chat"
          size="sm"
          icon={<Minus size={16} aria-hidden />}
          onClick={() => window.parent.postMessage({ shellphone: 1, type: "embed-close" }, location.origin)}
        />
      )}
    </header>
  );
}
