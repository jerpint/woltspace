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
}: {
  on?: boolean;
  onClick: () => void;
  icon?: ReactNode;
  children: ReactNode;
  title?: string;
  disabled?: boolean;
}) {
  return (
    <Press
      aria-pressed={on}
      title={title}
      disabled={disabled}
      onClick={onClick}
      className={`inline-flex items-center gap-1.5 h-[26px] px-2.5 rounded-full border font-mono text-caption font-semibold whitespace-nowrap cursor-pointer disabled:opacity-50 ${on ? "bg-acc border-acc text-white" : "bg-white border-line text-ink hover:border-acc"}`}
    >
      {icon}
      {children}
    </Press>
  );
}
