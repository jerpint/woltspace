// The note above the message box, and on the sent message, when the chat was opened by an app's wolt button.
import type { Screen } from "./room";
import { QuoteCard } from "./ui/QuoteCard";

/** What was on screen in an app when a message was written: the app's own words, so its name is always on it. */
export function ScreenCard({
  screen,
  onDismiss,
  compact,
  className,
}: {
  screen: Screen;
  onDismiss?: () => void;
  compact?: boolean;
  className?: string;
}) {
  const words = [screen.note, screen.quote && `“${screen.quote}”`].filter(Boolean).join("\n");
  return (
    <QuoteCard
      page={`${screen.app} · ${screen.title || screen.path?.replace(/\/+$/, "") || "this screen"}`}
      quote={words}
      compact={compact}
      dismissLabel="Don't send what's on screen"
      onDismiss={onDismiss}
      className={className}
    />
  );
}
