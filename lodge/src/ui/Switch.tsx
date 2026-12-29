// A segmented switch: two to four ways of seeing one thing (chat · terminal). One is always on. Arrow keys move it.
// See ui/README.md.
import { useRef, type KeyboardEvent, type ReactNode } from "react";

export type SwitchOption<T extends string> = { value: T; label: ReactNode; title?: string; disabled?: boolean };

export function Switch<T extends string>({
  value,
  options,
  onChange,
  label,
  size = "md",
  className = "",
}: {
  value: T;
  options: SwitchOption<T>[];
  onChange: (value: T) => void;
  label: string; // what the switch chooses, for screen readers ("View")
  size?: "sm" | "md";
  className?: string;
}) {
  const box = useRef<HTMLSpanElement>(null);
  const live = options.filter((o) => !o.disabled);
  const key = (e: KeyboardEvent) => {
    const step =
      e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!step || !live.length) return;
    e.preventDefault();
    const at = live.findIndex((o) => o.value === value),
      next = live[(at + step + live.length) % live.length];
    onChange(next.value);
    box.current?.querySelector<HTMLButtonElement>(`[data-value="${CSS.escape(next.value)}"]`)?.focus();
  };
  const pad = size === "sm" ? "px-2 py-0.5 text-caption" : "px-2.5 py-1 text-small";
  return (
    <span
      ref={box}
      role="radiogroup"
      aria-label={label}
      onKeyDown={key}
      className={`inline-flex p-0.5 rounded-full border border-line bg-surface ${className}`}
    >
      {options.map((o) => {
        const on = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={on}
            data-value={o.value}
            title={o.title}
            disabled={o.disabled}
            tabIndex={on ? 0 : -1}
            onClick={() => onChange(o.value)}
            className={`${pad} rounded-full border-0 font-mono cursor-pointer disabled:opacity-40 disabled:cursor-default ${on ? "bg-acc text-white" : "bg-transparent text-ink hover:bg-wash"}`}
          >
            {o.label}
          </button>
        );
      })}
    </span>
  );
}
