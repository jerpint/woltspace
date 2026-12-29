// A pill you can press: a filter, a hat, a choice in a row. Looks like Chip (parts.tsx) and lights up when `on`.
// Use Chip for a label that does nothing, Pill when it does something. See ui/README.md.
import type { ReactNode } from "react";
import { Press } from "./Press";

export function Pill({
  on,
  onClick,
  icon,
  children,
  title,
  disabled,
  size = "sm",
}: {
  on?: boolean;
  onClick: () => void;
  icon?: ReactNode;
  children: ReactNode;
  title?: string;
  disabled?: boolean;
  size?: "sm" | "lg"; // lg: a choice you make with a thumb in a form (a creature, a group)
}) {
  return (
    <Press
      aria-pressed={on}
      title={title}
      disabled={disabled}
      onClick={onClick}
      className={`inline-flex items-center gap-1.5 ${size === "lg" ? "h-9 px-3 text-note" : "h-[26px] px-2.5 text-caption"} rounded-full border font-mono font-semibold whitespace-nowrap cursor-pointer disabled:opacity-50 ${on ? "bg-acc border-acc text-white" : "bg-surface border-line text-ink hover:border-acc"}`}
    >
      {icon}
      {children}
    </Press>
  );
}
