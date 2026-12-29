// The palette beside the sun and moon: it opens a small glass window of preset themes. A tap on one shows it on the
// page at once; "wear it" keeps it, and closing any other way puts back what you had.
import { Palette, X } from "lucide-react";
import { useState } from "react";
import type { Custom, Look, Values } from "./customTheme";
import { fromColours } from "./describe";
import { type Askable, DescribeIt } from "./DescribeIt";
import { useLook } from "./look";
import { ThemeMaker } from "./ThemeMaker";
import { keepCustom, lodgeValues, made, setTheme, THEMES, type Theme, tryCustom, tryTheme, useTheme } from "./themes";
import { Button, IconButton } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Pill } from "./ui/Pill";

const DOT = "size-3 rounded-full border border-line";

export function ThemeButton({ className = "", describe }: { className?: string; describe?: Askable }) {
  const worn = useTheme();
  const [trying, setTrying] = useState<Theme | null>(null); // open while set
  const [mine, setMine] = useState<{ custom: Custom; base: Record<Look, Values> } | null>(null);
  const [faint, setFaint] = useState(false);
  const look = useLook();
  const open = () => {
    setMine({ custom: made().custom, base: lodgeValues() });
    setFaint(false);
    setTrying(worn);
  };
  const close = () => {
    tryTheme(worn);
    setTrying(null);
  };
  const change = (custom: Custom) => {
    if (!mine) return;
    setMine({ ...mine, custom });
    const out = tryCustom(custom, mine.base);
    setFaint(out.faint.light.length + out.faint.dark.length > 0);
    setTrying("custom");
  };
  const shown = (name: string) =>
    typeof getComputedStyle === "undefined"
      ? ""
      : getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
  return (
    <>
      <IconButton
        size="md"
        round
        tone="outline"
        label="Lodge colours"
        icon={<Palette size={18} className="text-acc" />}
        onClick={open}
        className={className}
      />
      {trying && (
        <Dialog
          label="Lodge colours"
          kind="card"
          onClose={close}
          className="flex flex-col w-full max-w-115 max-h-4/5 mx-3 mb-24 [@media(min-width:900px)]:mb-0 bg-paper/78 backdrop-blur-2xl backdrop-saturate-150 border border-panel/70 rounded-sheet shadow-dialog overflow-hidden animate-[pop_.2s_cubic-bezier(.2,.8,.2,1)] motion-reduce:animate-none"
        >
          <div className="flex items-center gap-2 pl-4 pr-1.5 py-1.5 font-mono text-ui font-semibold text-ink">
            <span className="flex-1 min-w-0 truncate">lodge colours</span>
            <Button
              tone="main"
              size="sm"
              className="flex-none"
              disabled={trying === "custom" && faint}
              onClick={() => {
                if (trying === "custom" && mine) keepCustom(mine.custom, mine.base);
                else setTheme(trying);
                setTrying(null);
              }}
            >
              {"wear it ›"}
            </Button>
            <IconButton label="Close" size="lg" icon={<X size={18} />} onClick={close} />
          </div>
          <div className="min-h-0 overflow-y-auto flex flex-col gap-3 p-3 pt-1 font-mono text-small font-semibold text-ink">
            <div className="grid grid-cols-2 gap-2">
              {THEMES.map((t) => (
                <Pill
                  key={t.id}
                  size="lg"
                  on={trying === t.id}
                  onClick={() => {
                    setTrying(t.id);
                    tryTheme(t.id);
                  }}
                  icon={
                    <span data-swatch={t.id} aria-hidden="true" className="flex gap-1">
                      <i className={`${DOT} bg-(--swatch-paper)`} />
                      <i className={`${DOT} bg-(--swatch-acc)`} />
                      <i className={`${DOT} bg-(--swatch-chrome)`} />
                    </span>
                  }
                >
                  {t.name}
                </Pill>
              ))}
              {made().vars.light["color-paper"] || made().vars.light["color-acc"] ? (
                <Pill
                  size="lg"
                  on={trying === "custom"}
                  onClick={() => {
                    if (mine) change(made().custom);
                  }}
                >
                  your own
                </Pill>
              ) : null}
            </div>
            {mine && <ThemeMaker custom={mine.custom} look={look} value={shown} onChange={change} />}
            {mine && describe && <DescribeIt {...describe} onColours={(vars) => change(fromColours(vars))} />}
            {trying === "custom" && faint && (
              <p className="m-0 text-note">Some writing is too faint to read. Change it to wear this.</p>
            )}
          </div>
        </Dialog>
      )}
    </>
  );
}
