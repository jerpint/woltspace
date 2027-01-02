// Everyone in the room at a glance, at the top of the chats: the people, and every wolt: who is gnawing on something, who is idle,
// who is paused or out of reach, and which one is the room's main agent.
import { woltColor, voiceInk, plate, ring } from "./Message";
import { useLook } from "./look";
import { useTheme } from "./themes";
import { useEffect, useRef } from "react";
import type { State, Wolt } from "./room";
import { personAvatar, verbs, woltAvatar } from "./sprites";
import { Backdrop, GROUND, Mushroom, ROWS, UpperSky, useSky } from "./Sky";
import { worn } from "./hats";
import { stillOffscreen } from "./still";
import { useTick } from "./useTick";

type Person = (email: string) => { name: string; color: string };

export function mood(w: Wolt, state: State): { awake: boolean; busy: boolean; word: string } {
  if (w.paused) return { awake: false, busy: false, word: "paused" };
  if (state.unreachable?.[w.wolt]) return { awake: false, busy: false, word: "napping" };
  const busy = state.working_in ? (state.working_in[w.wolt] || []).length > 0 : !!state.working?.[w.wolt];
  return { awake: true, busy, word: busy ? "gnawing" : "idle" };
}

// Who's who in the strip: a person or a wolt, by the key a profile opens with ("p:email" or "w:name").
export type Who = string;

// the top of the chats list itself, so scrolling the chats carries it away under your finger, nothing animating against you
export function WoltStrip({
  state,
  person,
  open,
  onPick,
  left,
  only,
}: {
  state: State;
  person: Person;
  open: boolean;
  onPick?: (who: Who) => void;
  left?: boolean;
  only?: string[];
}) {
  // only: just these wolts, and no people (a lodge phone: the wolts with a live session)  // left: opens at its start (the main and busy wolts) instead of its middle
  const wolts = [...state.members.wolts]
    .filter((w) => !only || only.includes(w.wolt))
    .sort(
      (a, b) =>
        Number(b.wolt === state.main) - Number(a.wolt === state.main) ||
        Number(mood(b, state).busy) - Number(mood(a, state).busy),
    );
  const people = only ? [] : state.members.people;
  const [sky, flip] = useSky();
  useLook(); // the discs behind the faces are drawn for the look
  useTheme(); // and for the theme
  // a busy wolt chews through its lines of lore, a new one every few seconds, like it does in the chats
  const anyBusy = wolts.some((w) => mood(w, state).busy);
  const tick = useTick(open && anyBusy);
  // when everyone doesn't fit, the row opens scrolled to its middle, so it still sits centered on the screen
  const row = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const r = row.current;
    if (open && r) r.scrollLeft = left ? 0 : (r.scrollWidth - r.clientWidth) / 2;
  }, [open, people.length, wolts.length]);
  const chew = (name: string, creature?: string) => {
    const v = verbs(creature);
    return v[(tick + name.length) % v.length];
  };
  // everyone in their own circle: people first, then the wolts, each one alive in its own way; tap one to see what it's up to
  const tile = (
    key: string,
    face: string,
    name: string,
    color: string,
    m: { awake: boolean; busy: boolean; word: string },
    star: boolean,
    i: number,
    lore?: string,
    extra?: React.ReactNode,
  ) => (
    <button
      type="button"
      key={key}
      onClick={(e) => {
        e.stopPropagation();
        onPick?.(key);
      }}
      aria-label={`${name}: ${m.word}`}
      className={`flex-none w-[100px] flex flex-col items-center gap-1 p-0 border-0 bg-transparent cursor-pointer active:scale-95 transition-transform ${m.awake ? "" : "opacity-60"}`}
    >
      <span
        className="max-w-full truncate font-mono font-bold text-ui px-2 py-px rounded-full bg-map-label shadow-[0_1px_2px_#0003]"
        style={{ color: voiceInk(color) }}
      >
        {name}
        {star && (
          <span className="ml-0.5 text-acc" title="main agent">
            ★
          </span>
        )}
      </span>
      <span className="relative">
        {extra}
        <span
          className={`block ${m.busy ? "" : m.awake ? "idle-bob" : ""}`}
          style={{ animationDelay: `${(i % 5) * -0.6}s` }}
        >
          <span className="flex items-end justify-center w-[84px] h-[84px]">
            <img
              src={face}
              alt=""
              className={`pixel block object-contain object-bottom ${key.startsWith("p:") ? "w-[72px] h-[72px] mb-1" : "w-[84px] h-[84px]"} ${m.busy ? "gnaw-img" : ""}`}
            />
          </span>
        </span>
        <i
          className={`absolute right-2 bottom-1 w-3.5 h-3.5 rounded-full border-2 border-[#4A8838] ${m.busy ? "bg-acc" : m.awake ? "bg-go" : "bg-resting"}`}
        />
        {!m.awake && m.word === "napping" && (
          <span className="absolute -top-1 -right-1 font-mono text-meta text-dim snooze">z</span>
        )}
      </span>
      {m.busy ? (
        <span className="mt-1 gnaw-row max-w-full truncate px-1.5 rounded-md bg-panel-glass border border-line font-mono font-semibold text-label">
          <span key={tick} className="lore new">
            {chew(name, lore)}
          </span>
        </span>
      ) : (
        <span className="mt-1 max-w-full truncate font-mono font-semibold text-label px-1.5 rounded-md bg-[#1a3a18aa] text-[#e8f1dc]">
          {m.word}
        </span>
      )}
    </button>
  );
  return (
    <>
      <UpperSky sky={sky} />
      <div
        ref={stillOffscreen}
        aria-hidden={!open}
        className={`relative flex-none overflow-hidden ${open ? "border-b border-line" : ""}`}
        style={{ height: STRIP, background: "var(--color-strip)", ["--p" as string]: 1 }}
      >
        {/* Lauren's sky, by day or night, drifting a little slower than everyone standing in it */}
        <div
          aria-hidden
          className="absolute inset-x-0 bottom-0 pointer-events-none"
          style={{ height: STRIP, transform: "translateY(calc((1 - var(--p)) * -40px))" }}
        >
          <Backdrop sky={sky} height={STRIP} />
        </div>
        <button
          type="button"
          aria-label={sky === "night" ? "Switch to day" : "Switch to night"}
          onClick={(e) => {
            e.stopPropagation();
            flip();
          }}
          className="absolute top-0 right-0 z-10 w-14 h-14 p-0 border-0 bg-transparent cursor-pointer"
        />
        <div
          ref={row}
          className="relative overflow-x-auto overscroll-contain [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
          style={{
            height: STRIP,
            paddingTop: STAND,
            transform: "translateY(calc((1 - var(--p)) * -24px)) scale(calc(.8 + var(--p) * .2))",
            opacity: "var(--p)",
            transformOrigin: "50% 100%",
          }}
        >
          <div className="flex items-start justify-center gap-1 w-max min-w-full px-3">
            {/* centered when everyone fits, scrolls when they don't */}
            {people.map((p, i) =>
              tile(
                "p:" + p.email,
                personAvatar(p.name, person(p.email).color, worn.people[p.email]),
                p.name,
                person(p.email).color,
                { awake: true, busy: false, word: p.email === state.me ? "you" : "human" },
                false,
                i,
              ),
            )}
            {people.length > 0 && wolts.length > 0 && <i className="flex-none w-2" />}
            {wolts.map((w, i) =>
              tile(
                "w:" + w.wolt,
                woltAvatar(
                  w.creature,
                  ring(woltColor(w.wolt, state.members.wolts)),
                  worn.wolts[w.wolt],
                  plate(woltColor(w.wolt, state.members.wolts)),
                ),
                w.display_name || w.wolt,
                woltColor(w.wolt, state.members.wolts),
                mood(w, state),
                state.main === w.wolt,
                i + people.length,
                w.creature,
                i === Math.floor((wolts.length - 1) / 2) ? (
                  <span className="absolute -left-5 bottom-0 z-10">
                    <Mushroom size={30} />
                  </span>
                ) : undefined,
              ),
            )}
            {wolts.length === 0 && people.length === 0 && (
              <div className="py-6 w-full text-center text-sm text-dim">
                {only ? "No wolt has a live session" : "Nobody here yet"}
              </div>
            )}
          </div>
        </div>
      </div>
    </>
  );
}

// the strip's height, and where everyone's top goes in it
export const STRIP = 196;
const STAND = Math.round((GROUND / ROWS) * STRIP) + 4 - 84 - 26; // so each face rests on the meadow, with its name above  // where everyone's top goes, so their feet land just inside the grass
