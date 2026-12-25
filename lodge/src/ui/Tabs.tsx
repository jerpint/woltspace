// A row of tabs inside a panel (Info · Pages · Files, a side's Site · pages). Not dockview: that is for tabs of the
// whole desk. Arrow keys move between tabs; the panel under it is the caller's (give it id `${id}-panel`). See ui/README.md.
import { useRef, type KeyboardEvent, type ReactNode } from "react";

export type TabItem = { key: string; label: ReactNode; count?: number; title?: string };

export function Tabs({
  items,
  at,
  onPick,
  label,
  id,
  className = "",
}: {
  items: TabItem[];
  at: string;
  onPick: (key: string) => void;
  label: string; // what the tabs switch between, for screen readers
  id?: string;
  className?: string;
}) {
  const row = useRef<HTMLDivElement>(null);
  const key = (e: KeyboardEvent) => {
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!step || !items.length) return;
    e.preventDefault();
    const i = items.findIndex((t) => t.key === at),
      next = items[(i + step + items.length) % items.length];
    onPick(next.key);
    row.current?.querySelector<HTMLButtonElement>(`[data-key="${CSS.escape(next.key)}"]`)?.focus();
  };
  return (
    <div ref={row} role="tablist" aria-label={label} onKeyDown={key} className={`flex gap-0.5 ${className}`}>
      {items.map((t) => {
        const on = t.key === at;
        return (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={on}
            data-key={t.key}
            title={t.title}
            aria-controls={id ? `${id}-panel` : undefined}
            tabIndex={on ? 0 : -1}
            onClick={() => onPick(t.key)}
            className={`px-2.5 py-1 rounded-control border-0 font-mono text-small cursor-pointer truncate ${on ? "bg-surface text-ink shadow-seg" : "bg-transparent text-dim hover:text-ink"}`}
          >
            {t.label}
            {t.count ? ` · ${t.count}` : ""}
          </button>
        );
      })}
    </div>
  );
}
