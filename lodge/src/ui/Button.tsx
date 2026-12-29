// Buttons with the kit's press (Press.tsx). IconButton: an icon alone, so it must say what it does (`label` becomes
// its aria-label and tooltip). Button: words, `tone="main"` filled for the one most people want. See ui/README.md.
import type { ReactNode } from "react";
import { Press, type PressProps } from "./Press";

// xs: a small ✕ inside a chip. sm / md / lg: tools and closes. xl: the round send button
const ICON = { xs: "w-6 h-6", sm: "w-8 h-8", md: "w-9 h-9", lg: "w-10 h-10", xl: "w-11.5 h-11.5" } as const;
const ICON_TONE = {
  plain: "bg-transparent text-dim border-transparent hover:text-ink", // quiet until hovered (a close ✕)
  outline: "bg-surface text-dim border-line", // a small boxed tool in a row
  accent: "bg-acc text-white border-acc", // the one action that matters here
} as const;
// text buttons: main is filled; plain, quiet and warm are outlined in ink, dim or accent text; on is a choice that is on
const TONE = {
  main: "bg-acc border-0 text-white",
  plain: "bg-surface border border-line text-ink hover:border-acc",
  quiet: "bg-surface border border-line text-dim hover:border-acc",
  warm: "bg-surface border border-line text-acc hover:border-acc",
  on: "bg-acc-selected border border-acc text-acc",
} as const;
// sm / md: the mono pill of a card's row of actions. tool: a box in a row of tools (Restart · Logs).
// float: the plain-type pill lifted off the page (+ Chat). lg: the big plain-type button of a decision (Cancel / Send)
const SIZE = {
  sm: "h-9 px-3 rounded-full font-mono text-note",
  md: "h-10 px-4 rounded-full font-mono text-ui",
  tool: "h-10 px-3 rounded-action text-ui",
  float: "h-10 pl-3 pr-4 rounded-full text-body shadow-raise hover:brightness-110", // the one button over a list
  lg: "h-11 px-4 rounded-action text-reading",
} as const;

export function IconButton({
  label,
  icon,
  size = "sm",
  tone = "plain",
  round,
  className = "",
  ...rest
}: Omit<PressProps, "children" | "aria-label"> & {
  label: string;
  icon: ReactNode;
  size?: keyof typeof ICON;
  tone?: keyof typeof ICON_TONE;
  round?: boolean;
}) {
  const look = ICON_TONE[tone];
  return (
    <Press
      aria-label={label}
      title={rest.title ?? label}
      {...rest}
      className={`${ICON[size]} grid place-items-center flex-none border ${round ? "rounded-full" : "rounded-control"} cursor-pointer disabled:opacity-40 disabled:cursor-default ${look} ${className}`}
    >
      {icon}
    </Press>
  );
}

export function Button({
  tone = "plain",
  size = "md",
  icon,
  children,
  className = "",
  ...rest
}: Omit<PressProps, "children"> & {
  tone?: keyof typeof TONE;
  size?: keyof typeof SIZE;
  icon?: ReactNode;
  children: ReactNode;
}) {
  return (
    <Press
      {...rest}
      className={`inline-flex items-center justify-center gap-1.5 ${SIZE[size]} font-semibold cursor-pointer disabled:opacity-50 disabled:cursor-default ${TONE[tone]} ${className}`}
    >
      {icon}
      {children}
    </Press>
  );
}

// Words you can press with no box around them: "Earlier sessions", "Archived wolts", a way back. `tone="warm"` in
// accent for the one that matters; `underline` when it sits in running text.
const LINK_TONE = { quiet: "text-dim hover:text-ink", warm: "text-acc" } as const;
export function LinkButton({
  tone = "quiet",
  underline,
  icon,
  children,
  className = "",
  ...rest
}: Omit<PressProps, "children"> & {
  tone?: keyof typeof LINK_TONE;
  underline?: boolean;
  icon?: ReactNode;
  children: ReactNode;
}) {
  return (
    <Press
      press="none"
      {...rest}
      className={`inline-flex items-center gap-1 p-0 border-0 bg-transparent text-ui cursor-pointer disabled:opacity-50 disabled:cursor-default ${underline ? "underline" : ""} ${LINK_TONE[tone]} ${className}`}
    >
      {icon}
      {children}
    </Press>
  );
}
