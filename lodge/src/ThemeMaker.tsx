// "Make your own": the colour circle, lighter or darker, and every layer one by one. It changes a Custom and says so;
// the window around it decides what to do with that.
import { useState } from "react";
import { type Custom, type Group, LAYERS, type Look, type Turn } from "./customTheme";
import { Pill } from "./ui/Pill";
import { Press } from "./ui/Press";

const GROUPS: Group[] = ["buttons", "background", "writing"];
const SHOWS: Record<Group, string> = { buttons: "color-acc", background: "color-paper", writing: "color-ink" };
const START: Turn = { deg: 20, strength: 0.6 };

export function ThemeMaker({
  custom,
  look,
  value,
  onChange,
}: {
  custom: Custom;
  look: Look;
  value: (name: string) => string; // what a layer shows now
  onChange: (next: Custom) => void;
}) {
  const [group, setGroup] = useState<Group>("buttons");
  const [layers, setLayers] = useState(false);
  const turn = custom.turns[group] ?? START;
  const set = (next: Turn) => onChange({ ...custom, turns: { ...custom.turns, [group]: next } });
  const point = (e: React.PointerEvent<HTMLButtonElement>) => {
    const box = e.currentTarget.getBoundingClientRect(),
      x = e.clientX - box.left - box.width / 2,
      y = e.clientY - box.top - box.height / 2;
    set({
      deg: ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360,
      strength: Math.min(1, Math.hypot(x, y) / (box.width / 2)),
    });
  };
  const key = (e: React.KeyboardEvent) => {
    const by: Record<string, [number, number]> = {
      ArrowLeft: [-10, 0],
      ArrowRight: [10, 0],
      ArrowUp: [0, 0.1],
      ArrowDown: [0, -0.1],
    };
    const d = by[e.key];
    if (!d) return;
    e.preventDefault();
    set({ deg: (turn.deg + d[0] + 360) % 360, strength: Math.min(1, Math.max(0, turn.strength + d[1])) });
  };
  const at = (turn.deg * Math.PI) / 180;
  return (
    <>
      <div className="flex items-center gap-4">
        <Press
          press="none"
          aria-label={`Colour circle for ${group}: arrow keys move the point`}
          className="theme-wheel relative flex-none size-36 rounded-full border-0 p-0 cursor-crosshair touch-none shadow-card"
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture?.(e.pointerId);
            point(e);
          }}
          onPointerMove={(e) => e.buttons && point(e)}
          onKeyDown={key}
        >
          <span
            aria-hidden="true"
            className="absolute size-4 -m-2 rounded-full border-2 border-surface shadow-pop"
            style={{
              background: value(SHOWS[group]),
              left: `${50 + 50 * turn.strength * Math.cos(at)}%`,
              top: `${50 + 50 * turn.strength * Math.sin(at)}%`,
            }}
          />
        </Press>
        <div className="flex-1 min-w-0 flex flex-col gap-2">
          <span className="text-meta text-dim">you are colouring</span>
          <div className="flex flex-wrap gap-1.5">
            {GROUPS.map((g) => (
              <Pill key={g} on={g === group} onClick={() => setGroup(g)}>
                {g}
              </Pill>
            ))}
          </div>
          <label className="flex flex-col gap-1 text-meta text-dim">
            lighter or darker, in the {look} look
            <input
              type="range"
              min={-25}
              max={25}
              value={Math.round((custom.shift[look][group] ?? 0) * 100)}
              onChange={(e) =>
                onChange({
                  ...custom,
                  shift: { ...custom.shift, [look]: { ...custom.shift[look], [group]: Number(e.target.value) / 100 } },
                })
              }
              className="w-full accent-acc"
            />
          </label>
        </div>
      </div>
      <Pill size="lg" on={layers} onClick={() => setLayers(!layers)}>
        {`every layer, one by one ${layers ? "▴" : "▾"}`}
      </Pill>
      {layers && (
        <div className="flex flex-col rounded-field border border-line bg-surface">
          {LAYERS.map((layer) => (
            <label
              key={layer.label}
              className="flex items-center gap-2.5 px-3 py-1.5 border-b border-line last:border-b-0"
            >
              <input
                type="color"
                value={value(layer.names[0]).slice(0, 7)}
                onChange={(e) =>
                  onChange({
                    ...custom,
                    hand: {
                      ...custom.hand,
                      ...Object.fromEntries(layer.names.map((n) => [n, { hex: e.target.value, in: look }])),
                    },
                  })
                }
                className="flex-none size-8 p-0 border-0 bg-transparent cursor-pointer"
              />
              <span className="flex-1 min-w-0">{layer.label}</span>
              <span className="text-meta text-dim">{value(layer.names[0]).slice(0, 7)}</span>
            </label>
          ))}
        </div>
      )}
    </>
  );
}
