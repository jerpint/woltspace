// The lodge map, under the lodge's home on a wide screen: the lodge as a place (map/world.ts), with your wolts walking in
// its hall. A tap on a wolt opens its card (or its chat, without onCard). ⤢ makes it fill the window; Esc or ⤡ brings it back. Pixi only loads
// when the map is first scrolled near, so the home opens as fast as before.
import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, Maximize2, Minimize2, Home as HomeIcon, Plus, Scan } from "lucide-react";
import { NewWoltSheet } from "./NewWolt";
import { useLook } from "./look";
import { voiceInk, woltColor } from "./Message";
import { worn } from "./hats";
import { woltSprite } from "./sprites";
import { HARNESS, MODEL } from "./Profile";
import { iosApp } from "./iosApp";
import type { State } from "./room";
import type { Chat } from "./Home";
import type { MapWolt, World } from "./map/world";

export const openLodgeMap = () => dispatchEvent(new Event("lodge-map:open"));
// leave the full-screen map from elsewhere (the wolt card opened over it took you to a chat)
export const closeLodgeMap = () => dispatchEvent(new Event("lodge-map:close"));

// overlay: nothing on the page until openLodgeMap() (the phone's ☰ menu), then the whole screen, with a way back
// tab: the map fills a tab of the desktop dock (the rail's map button), with no heading and no full-screen button
export function LodgeMap({
  state,
  chats,
  onWolt,
  onCard,
  onGone,
  compact,
  overlay,
  tab,
}: {
  state: State;
  chats: Chat[];
  onWolt: (wolt: string) => void;
  onCard?: (wolt: string) => void;
  onGone?: () => void;
  compact?: boolean;
  overlay?: boolean;
  tab?: boolean;
}) {
  const box = useRef<HTMLDivElement>(null),
    world = useRef<World | null>(null),
    pick = useRef(onWolt);
  const [full, setFull] = useState(false),
    [near, setNear] = useState(!!tab),
    [ready, setReady] = useState(false),
    [failed, setFailed] = useState(false);
  const [making, setMaking] = useState(false); // a lodge phone: the new-wolt form, over the map

  // leaving the map: the button, Esc, the phone's own back (a history step), or a tap on a wolt (its chat opens)
  const leave = () => {
    if (history.state?.lodgeMap) history.back();
    else {
      setFull(false);
      if (overlay) setNear(false);
    }
  };
  // a wolt picked: its chat opens over where the map was (the map's history step is kept as a plain one, so the chat's own back still works)
  const away = () => {
    if (overlay) {
      if (history.state?.lodgeMap) history.replaceState({ ...history.state, lodgeMap: 0 }, "");
      setFull(false);
      setNear(false);
    }
  };
  // with onCard, a tap opens the wolt's card over the map and the map stays; the card's way out calls closeLodgeMap()
  pick.current = (name: string) => {
    if (onCard) {
      onCard(name);
      return;
    }
    away();
    onWolt(name);
  };
  const wolts: MapWolt[] = useMemo(
    () =>
      state.members.wolts
        .filter((w) => !w.paused)
        .map((w) => {
          const mine = chats.filter((c) => c.wolt === w.wolt),
            waiting = mine.some((c) => c.fresh && c.last.kind === "wolt");
          const drive = [w.harness ? HARNESS[w.harness] || w.harness : "", w.model ? MODEL[w.model] || w.model : ""]
            .filter(Boolean)
            .join(" · ");
          return {
            name: w.wolt,
            sprite: woltSprite(w.creature || "raccoon", worn.wolts[w.wolt]),
            color: woltColor(w.wolt),
            ink: voiceInk(woltColor(w.wolt)),
            kind: w.creature || "raccoon",
            drive: drive || undefined,
            st: (state.working?.[w.wolt] ? "working" : waiting ? "waiting" : "idle") as MapWolt["st"],
            line: state.status?.[w.wolt]?.now?.slice(0, 120),
            unread: mine.filter((c) => c.fresh).length || undefined,
          };
        })
        .map((w, _i, all) => ({
          ...w,
          inside: w.st !== "idle" || !!state.active?.includes(w.name) || all.length <= 12,
        })),
    [state, chats],
  );
  const key = JSON.stringify(wolts);
  // night on the map: in the dark look always, else by the clock, as before
  const dark = useLook() === "dark",
    hour = new Date().getHours(),
    night = dark || hour >= 19 || hour < 6,
    air = night ? "bg-[#080720]" : "bg-[#cfe3ee]";
  useEffect(() => {
    if (ready) world.current?.night(night);
  }, [night, ready]);

  // load Pixi only once the map comes near the screen
  useEffect(() => {
    const el = box.current;
    if (!el || near) return;
    const io = new IntersectionObserver(
      ([e]) => {
        if (e.isIntersecting) setNear(true);
      },
      { rootMargin: "300px" },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [near]);
  useEffect(() => {
    if (!near || !box.current) return;
    let gone = false,
      w: World | null = null;
    import("./map/world")
      .then((m) => m.mountWorld(box.current!, (name) => pick.current(name), night))
      .then((made) => {
        if (gone) {
          made.destroy();
          return;
        }
        w = world.current = made;
        made.update(wolts);
        setReady(true);
      })
      .catch(() => setFailed(true));
    return () => {
      gone = true;
      w?.destroy();
      world.current = null;
      setReady(false);
    };
  }, [near]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    world.current?.update(wolts);
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  // anywhere on the page can open the map full screen: openLodgeMap()
  useEffect(() => {
    if (!overlay) return;
    const go = () => {
      setNear(true);
      setFull(true);
      if (!iosApp) history.pushState({ ...(history.state || {}), lodgeMap: 1 }, "");
    };
    const pop = () => {
      if (!history.state?.lodgeMap) {
        setFull(false);
        setNear(false);
      }
    };
    addEventListener("popstate", pop);
    addEventListener("lodge-map:open", go);
    addEventListener("lodge-map:close", away);
    return () => {
      removeEventListener("lodge-map:open", go);
      removeEventListener("lodge-map:close", away);
      removeEventListener("popstate", pop);
    };
  }, [overlay]);
  useEffect(() => {
    if (overlay && !full) onGone?.();
  }, [full]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!full) return;
    const k = (e: KeyboardEvent) => {
      if (e.key === "Escape") leave();
    };
    addEventListener("keydown", k);
    return () => removeEventListener("keydown", k);
  }, [full]);

  if (overlay && !full) return null;
  const btn =
    "h-8 px-2.5 inline-flex items-center gap-1.5 rounded-full border border-line bg-map-chip font-mono text-caption text-ink cursor-pointer hover:border-acc";
  return (
    <section
      className={
        tab
          ? `relative h-full w-full ${air}`
          : full
            ? `fixed inset-0 ${overlay ? "z-overlay" : "z-50"} ${air}`
            : compact
              ? "relative w-full px-3 pb-4"
              : "relative w-full max-w-[1100px] mx-auto px-6 pb-10"
      }
    >
      {!tab && !full && compact && (
        <div className="px-1 pb-1.5 font-mono font-semibold text-meta tracking-[.08em] uppercase text-dim">
          The lodge map
        </div>
      )}
      {!tab && !full && !compact && (
        <div className="flex items-baseline gap-3 pt-2 pb-2.5">
          <h2 className="lodge-title m-0 text-[26px] leading-tight text-ink">the lodge map</h2>
          <span className="text-ui text-ink-soft">your wolts at home · drag to look around · tap a wolt to talk</span>
        </div>
      )}
      <div
        className={
          full || tab
            ? "absolute inset-0"
            : compact
              ? "relative h-[58vh] min-h-[320px] rounded-card overflow-hidden border border-line"
              : "relative h-[62vh] min-h-[380px] rounded-frame overflow-hidden border border-line shadow-[0_1px_2px_#3025180d,0_8px_24px_#3025181a]"
        }
      >
        <div ref={box} className="absolute inset-0" />
        {!ready && (
          <div
            className={`absolute inset-0 grid place-items-center font-mono text-ui ${night ? "text-[#a9a6cf]" : "text-[#5c6f7d]"} ${air}`}
          >
            {failed ? "the map didn't load" : "walking to the lodge…"}
          </div>
        )}
        {overlay && (
          <button
            type="button"
            onClick={leave}
            className="absolute left-3 z-10 h-10 pl-2 pr-3.5 inline-flex items-center gap-1 rounded-full border border-line bg-map-button font-mono text-ui text-acc font-semibold cursor-pointer shadow-[0_2px_10px_#30251826]"
            style={{ top: "max(12px, env(safe-area-inset-top))" }}
          >
            <ChevronLeft size={18} />
            Messages
          </button>
        )}
        <div
          className="absolute top-3 right-3 z-10 flex gap-1.5"
          style={full ? { top: "max(12px, env(safe-area-inset-top))" } : undefined}
        >
          <button type="button" className={btn} title="The lodge" onClick={() => world.current?.lodge()}>
            <HomeIcon size={14} />
            lodge
          </button>
          <button type="button" className={btn} title="See everything" onClick={() => world.current?.fit()}>
            <Scan size={14} />
            all
          </button>
          {state.lodge && !compact && (
            <button type="button" className={btn} title="Make a new wolt" onClick={() => setMaking(true)}>
              <Plus size={14} />
              new wolt
            </button>
          )}
          {!overlay && !tab && (
            <button
              type="button"
              className={btn}
              aria-label={full ? "Leave full screen" : "Full screen"}
              title={full ? "Leave full screen (Esc)" : "Full screen"}
              onClick={() => (full ? leave() : setFull(true))}
            >
              {full ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
              {full ? "back" : "full screen"}
            </button>
          )}
        </div>
        {making && <NewWoltSheet onClose={() => setMaking(false)} onMade={(w) => onWolt(w)} />}
      </div>
    </section>
  );
}
