// Top bar of /lodge-embed across draft, locked Slack thread, and single-pane session stream views.
import {
  ArrowLeft,
  ExternalLink,
  FileText,
  Lock,
  Maximize2,
  MessagesSquare,
  Minimize2,
  Plus,
  X,
  Zap,
} from "lucide-react";
import type { EmbedView } from "./embedSend";
import { woltFace } from "./Message";
import type { PageOrigin, Wolt } from "./room";
import { IconButton } from "./ui/Button";
import { Face } from "./ui/Face";
import { Chip } from "./ui/parts";
import { Pill } from "./ui/Pill";
import { shortPagePath } from "./ui/QuoteCard";

const SHRINK = "min-w-12 shrink flex [&>*]:min-w-0 [&>*]:max-w-full [&>*]:overflow-hidden";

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
  expanded,
  onToggleExpand,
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
  expanded?: boolean;
  onToggleExpand?: () => void;
  onBackToStream: () => void;
  onPickStreamSession: () => void;
  onPickDraftSession: () => void;
  onOpenThreads: () => void;
  onNewThread: () => void;
}) {
  return (
    <header
      data-embed-header={view}
      className="flex-none min-h-11 px-2 py-1.5 border-b border-line bg-pane-head flex items-center gap-1.5 min-w-0 overflow-hidden"
    >
      <div className="flex-1 min-w-0 flex items-center gap-1.5 overflow-hidden">
        {view === "thread" ? (
          <>
            <span className={SHRINK}>
              <Pill
                onClick={onBackToStream}
                title="Back to session stream"
                icon={<ArrowLeft size={12} className="flex-none" aria-hidden />}
              >
                <span className="min-w-0 truncate">{shortThread || wName || "session"}</span>
              </Pill>
            </span>
            {threadOrigin?.page && (
              <span className={SHRINK}>
                <Chip
                  title={threadOrigin.page}
                  icon={<FileText size={12} aria-hidden className="flex-none text-acc" />}
                >
                  <span className="min-w-0 truncate">{shortPagePath(threadOrigin.page)}</span>
                </Chip>
              </span>
            )}
          </>
        ) : (
          <>
            {view === "draft" && canBackToStream && (
              <span className="flex-none flex">
                <Pill
                  onClick={onBackToStream}
                  title="Back to stream"
                  icon={<ArrowLeft size={12} className="flex-none" aria-hidden />}
                >
                  <span className="hidden sm:inline">Stream</span>
                </Pill>
              </span>
            )}
            {wName && (
              <span
                title={wName}
                className={`inline-flex items-center gap-1.5 ${view === "stream" ? "flex-none" : "min-w-0 shrink"}`}
              >
                <Face src={woltFace(wName, wObj?.creature)} size="sm" />
                <b
                  className={`font-mono text-ui truncate ${view === "stream" ? "hidden sm:inline max-w-28" : "min-w-0"}`}
                >
                  {wName}
                </b>
              </span>
            )}
            {view === "stream" && wName && (
              <span className={SHRINK}>
                <Pill
                  onClick={onPickStreamSession}
                  title="Switch viewed session"
                  icon={<Zap size={12} aria-hidden className="flex-none text-acc" />}
                >
                  <span className="min-w-0 truncate">{shortStream || "+ new session"}</span>
                </Pill>
              </span>
            )}
            <span className="flex-1" />
            {view === "draft" && wName && (
              <span className={SHRINK}>
                <Pill
                  onClick={onPickDraftSession}
                  title="Choose session for this new thread"
                  icon={<Zap size={12} aria-hidden className="flex-none text-acc" />}
                >
                  <span className="min-w-0 truncate">{draftLabel}</span>
                </Pill>
              </span>
            )}
            {view === "stream" && threadCount > 0 && (
              <span className="flex-none flex">
                <Pill
                  on={threadsOpen || freshThreads > 0}
                  onClick={onOpenThreads}
                  title={freshThreads ? `Threads in this session (${freshThreads} new)` : "Threads in this session"}
                  icon={<MessagesSquare size={12} className="flex-none" aria-hidden />}
                >
                  {threadCount}
                </Pill>
              </span>
            )}
            {view === "stream" && (
              <IconButton
                press="none"
                size="sm"
                tone="outline"
                round
                label="Start a new page thread"
                icon={<Plus size={15} aria-hidden />}
                onClick={onNewThread}
              />
            )}
          </>
        )}
      </div>

      <div className="flex-none ml-auto flex items-center gap-0.5">
        {view === "thread" && shortThread && (
          <span
            title={`Locked to ${threadSes}`}
            className="flex-none inline-flex items-center gap-1 px-1.5 h-6 rounded-full font-mono text-caption text-dim"
          >
            <Lock size={12} aria-hidden />
            <span className="sr-only sm:not-sr-only">locked</span>
          </span>
        )}
        {framed && onToggleExpand && (
          <IconButton
            press="none"
            label={expanded ? "Compact chat" : "Expand chat"}
            size="sm"
            icon={expanded ? <Minimize2 size={14} aria-hidden /> : <Maximize2 size={14} aria-hidden />}
            onClick={onToggleExpand}
          />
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
            label="Close chat"
            size="sm"
            icon={<X size={16} aria-hidden />}
            onClick={() => window.parent.postMessage({ shellphone: 1, type: "embed-close" }, location.origin)}
          />
        )}
      </div>
    </header>
  );
}
