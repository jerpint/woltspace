// A page path and an optional passage selected on it: shown above the message box while starting a page thread
// (with an ✕ to clear), and at the top of the message bubble once sent (in both message layouts: see LOOK.md).
import { FileText, X } from "lucide-react";
import { useState } from "react";
import { IconButton } from "./Button";
import { Press } from "./Press";

const LONG_CHARS = 180;
const LONG_LINES = 3;

export function shortPagePath(page: string): string {
  const clean = page
    .trim()
    .replace(/^\/wolt\/[^/]+\/site\/?/, "")
    .replace(/^\/+/, "");
  if (!clean || clean.endsWith("/")) return `${clean}index.html`;
  return clean;
}

function isLongQuote(text: string): boolean {
  return text.length > LONG_CHARS || text.split("\n").length > LONG_LINES;
}

export type QuoteCardProps = {
  page: string;
  quote?: string;
  compact?: boolean;
  dismissLabel?: string;
  onDismiss?: () => void;
  onOpenPage?: () => void;
  className?: string;
};

export function QuoteCard({
  page,
  quote,
  compact = false,
  dismissLabel = "Remove quote",
  onDismiss,
  onOpenPage,
  className = "",
}: QuoteCardProps) {
  const trimmed = (quote ?? "").trim();
  const [expanded, setExpanded] = useState(false);
  const label = shortPagePath(page);
  const canExpand = !compact && trimmed.length > 0 && isLongQuote(trimmed);

  return (
    <div
      data-quote-card
      className={`rounded-field border border-line bg-paper ${compact ? "px-2.5 py-1.5" : "px-3 py-2"} ${className}`.trim()}
    >
      <div className="flex items-center gap-1.5 min-w-0">
        <FileText size={13} className="flex-none text-acc" aria-hidden />
        {onOpenPage ? (
          <Press
            press="none"
            onClick={(e) => {
              e.stopPropagation();
              onOpenPage();
            }}
            title={page}
            className="min-w-0 flex-1 truncate border-0 bg-transparent p-0 text-left font-mono text-caption font-semibold text-acc hover:underline cursor-pointer"
          >
            {label}
          </Press>
        ) : (
          <span title={page} className="min-w-0 flex-1 truncate font-mono text-caption font-semibold text-ink-soft">
            {label}
          </span>
        )}
        {onDismiss && (
          <IconButton
            press="none"
            size="sm"
            tone="plain"
            label={dismissLabel}
            icon={<X size={14} aria-hidden />}
            onClick={(e) => {
              e.stopPropagation();
              onDismiss();
            }}
            className="-mr-1.5 -my-1"
          />
        )}
      </div>
      {trimmed.length > 0 && (
        <>
          <blockquote
            className={`m-0 ${compact ? "mt-1 pl-2" : "mt-1.5 pl-2.5"} border-0 border-l-2 border-acc text-small leading-snug text-ink-soft break-words ${
              expanded ? "whitespace-pre-wrap" : compact ? "line-clamp-2" : "line-clamp-3"
            }`}
          >
            {trimmed}
          </blockquote>
          {canExpand && (
            <Press
              press="none"
              aria-expanded={expanded}
              onClick={(e) => {
                e.stopPropagation();
                setExpanded((v) => !v);
              }}
              className="mt-1 border-0 bg-transparent p-0 font-mono text-meta font-semibold text-acc hover:underline cursor-pointer"
            >
              {expanded ? "Show less" : "Show more"}
            </Press>
          )}
        </>
      )}
    </div>
  );
}
