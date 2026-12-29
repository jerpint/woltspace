// The phone's small shared pieces. Build cards, sheets and lists from these instead of one-off classes, so a change
// of look happens here once. Colours come from the @theme tokens in index.css (paper, panel, line, ink, dim, acc, go),
// motion from motionStyle.ts (presses go through Press). See ui/README.md.
import type { ReactNode } from "react";
import { Press } from "./Press";

// a small caps heading over a part of a card, with an optional link or note on the right
export function Section({ title, aside, children }: { title: ReactNode; aside?: ReactNode; children?: ReactNode }) {
  return (
    <section>
      <div className="mt-4 mb-1 flex items-baseline gap-2 font-mono font-semibold text-label tracking-[.08em] uppercase text-dim">
        <span className="flex-1">{title}</span>
        {aside && <span className="normal-case tracking-normal">{aside}</span>}
      </div>
      {children}
    </section>
  );
}

// a pill with an optional icon: harness, model, hat, a tag
export function Chip({ icon, children, title }: { icon?: ReactNode; children: ReactNode; title?: string }) {
  return (
    <span
      title={title}
      className="inline-flex items-center gap-1.5 h-[26px] px-2.5 rounded-full border border-line bg-surface font-mono text-caption font-semibold text-ink whitespace-nowrap"
    >
      {icon}
      {children}
    </span>
  );
}

// a big square-ish button in a row of actions; `main` is the one most people want (filled)
export function Action({
  icon,
  label,
  onClick,
  main,
  disabled,
}: {
  icon: ReactNode;
  label: string;
  onClick: () => void;
  main?: boolean;
  disabled?: boolean;
}) {
  return (
    <Press
      onClick={onClick}
      disabled={disabled}
      className={`flex-1 min-w-0 flex flex-col items-center gap-0.5 py-2 px-1 rounded-card border font-mono text-caption font-semibold cursor-pointer disabled:opacity-50 ${main ? "bg-acc border-acc text-white" : "bg-surface border-line text-ink"}`}
    >
      {icon}
      <span className="truncate max-w-full">{label}</span>
    </Press>
  );
}
export function Actions({ children }: { children: ReactNode }) {
  return <div className="flex gap-2 pt-1">{children}</div>;
}

// a coloured dot for a state: working, waiting, resting, awake, off
export const DOT = {
  working: "var(--color-acc)",
  waiting: "var(--color-state-waiting)",
  resting: "var(--color-state-resting)",
  awake: "var(--color-go)",
  off: "var(--color-state-off)",
} as const;
export function Dot({ state, className = "" }: { state: keyof typeof DOT; className?: string }) {
  return (
    <i
      aria-hidden
      className={`inline-block flex-none w-[9px] h-[9px] rounded-full ${className}`}
      style={{ background: DOT[state] }}
    />
  );
}

// one line in a list: a lead (dot, face, icon), a title, a line under it, something on the right. Tappable if onClick.
export function Row({
  lead,
  title,
  line,
  aside,
  onClick,
}: {
  lead?: ReactNode;
  title: ReactNode;
  line?: ReactNode;
  aside?: ReactNode;
  onClick?: () => void;
}) {
  const body = (
    <>
      {lead}
      <span className="flex-1 min-w-0">
        <span className="block truncate font-mono text-ui-lg font-semibold">{title}</span>
        {line && <span className="block truncate text-small text-dim">{line}</span>}
      </span>
      {aside && <span className="flex-none font-mono text-meta text-dim">{aside}</span>}
    </>
  );
  const cls =
    "w-full flex items-center gap-2.5 py-2 border-0 border-t first:border-t-0 border-line bg-transparent text-left";
  return onClick ? (
    <button type="button" onClick={onClick} className={`${cls} cursor-pointer active:opacity-60`}>
      {body}
    </button>
  ) : (
    <div className={cls}>{body}</div>
  );
}

// one line in a menu or a pick-list: an icon or a face, words, something on the right. Flat: no rule between lines,
// it tints under the finger. A link when it has `href`, a button when it has `onClick`, a plain line otherwise.
export function MenuRow({
  lead,
  children,
  aside,
  href,
  onClick,
  on,
  disabled,
  title,
}: {
  lead?: ReactNode;
  children: ReactNode;
  aside?: ReactNode;
  href?: string;
  onClick?: () => void;
  on?: boolean; // the line the keyboard is on, or the one picked
  disabled?: boolean;
  title?: string;
}) {
  const cls = `flex items-center gap-3 w-full px-4 py-2.5 border-0 text-left text-reading text-ink no-underline ${on ? "bg-highlight" : "bg-transparent"}`;
  const body = (
    <>
      {lead}
      <span className="flex-1 min-w-0">{children}</span>
      {aside}
    </>
  );
  if (href)
    return (
      <a href={href} onClick={onClick} title={title} className={`${cls} cursor-pointer active:bg-panel`}>
        {body}
      </a>
    );
  if (onClick)
    return (
      <button
        type="button"
        onClick={onClick}
        disabled={disabled}
        title={title}
        className={`${cls} cursor-pointer active:bg-panel disabled:opacity-50 disabled:cursor-default`}
      >
        {body}
      </button>
    );
  return (
    <div title={title} className={cls}>
      {body}
    </div>
  );
}
