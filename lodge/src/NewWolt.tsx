// A new wolt, made from the wolts page: a name and a creature, as the lodge's own new-wolt page asks. The lodge checks both,
// makes the wolt and starts its first session; the page shows that session's terminal beside its site (App.tsx,
// "lodge:watch"), as the classic lodge did. It walks onto the map with the next update.
import { useEffect, useRef, useState, type RefObject } from "react";
import { useReducedMotion } from "motion/react";
import { HATS } from "./hats";
import { HatRow, putLook } from "./HatShop";
import { eggHalf, SPRITES, woltIcon, woltSprite } from "./sprites";
import { X } from "lucide-react";
import { Button, IconButton, LinkButton } from "./ui/Button";
import { Pill } from "./ui/Pill";
import { Dialog } from "./ui/Dialog";

type Kind = { id: string; emoji: string };

// An egg with a wolt in it. `open` parts the shell and the wolt stands up out of it; shut, it rocks now and then
// (index.css, "the egg").
function Egg({
  open,
  creature,
  hat,
  emoji,
  className,
}: {
  open: boolean;
  creature: string;
  hat: string;
  emoji?: string;
  className: string;
}) {
  return (
    <span aria-hidden="true" className={`egg ${open ? "egg-open" : "egg-shut"} ${className}`}>
      {SPRITES[creature] || !emoji ? (
        <img src={woltSprite(creature, hat)} alt="" className="egg-wolt pixel" />
      ) : (
        <span className="egg-wolt egg-emoji">{emoji}</span>
      )}
      <img src={eggHalf("bottom")} alt="" className="egg-bottom pixel" />
      <img src={eggHalf("top")} alt="" className="egg-top pixel" />
    </span>
  );
}

const any = <T,>(list: T[]) => list[Math.floor(Math.random() * list.length)];
// who is in the egg this time: the button shows them, and the form starts with their hat
const somebody = () => ({ creature: any(Object.keys(SPRITES)), hat: any(HATS).id });

// The way to make a wolt, at the top right of the wolts page: the egg hatches under your finger, then the form opens.
export function NewWoltButton({ onMade }: { onMade: (wolt: string) => void }) {
  const [who, setWho] = useState(somebody),
    [step, setStep] = useState<"egg" | "hatching" | "form">("egg");
  const reduced = useReducedMotion(),
    timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  const hatch = () => {
    if (step !== "egg") return;
    setStep("hatching");
    timer.current = setTimeout(() => setStep("form"), reduced ? 0 : 550);
  };
  return (
    <>
      <Button
        size="float"
        tone="plain"
        onClick={hatch}
        title="Make a new wolt"
        className="egg-button flex-none"
        icon={<Egg open={step !== "egg"} creature={who.creature} hat={who.hat} className="w-8 h-8 -ml-1" />}
      >
        New wolt
      </Button>
      {step === "form" && (
        <NewWoltWindow
          firstHat={who.hat}
          onMade={onMade}
          onClose={() => {
            setStep("egg");
            setWho(somebody());
          }}
        />
      )}
    </>
  );
}

// under the new-wolt form: the wolts that were archived, asked for only when opened. One tap brings one back, folder
// and all; it walks onto the map with the next update.
function Archived() {
  const [list, setList] = useState<{ wolt: string; creature: string }[] | null>(null),
    [open, setOpen] = useState(false),
    [busy, setBusy] = useState(""),
    [note, setNote] = useState("");
  const show = async () => {
    setOpen(true);
    setNote("");
    try {
      const r = await fetch("/api/wolts/archived");
      if (!r.ok) throw new Error();
      setList((await r.json()).wolts || []);
    } catch {
      setNote("The lodge isn't answering.");
    }
  };
  const back = async (wolt: string) => {
    setBusy(wolt);
    setNote("");
    try {
      const r = await fetch("/api/wolts/unarchive", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ wolt }),
      });
      if (r.ok) {
        setList((l) => (l || []).filter((x) => x.wolt !== wolt));
        window.dispatchEvent(new Event("room:refresh"));
      } else setNote((await r.json().catch(() => ({}))).error || "The lodge couldn't bring it back.");
    } catch {
      setNote("Couldn't reach the lodge. Try again.");
    }
    setBusy("");
  };
  if (!open)
    return (
      <LinkButton tone="quiet" underline onClick={show} className="mt-3">
        Archived wolts
      </LinkButton>
    );
  return (
    <div className="mt-4 pt-3 border-t border-line">
      <b className="block font-mono text-label text-dim tracking-wide mb-1">ARCHIVED</b>
      {!list ? (
        !note && <span className="text-small text-dim">…</span>
      ) : !list.length ? (
        <p className="m-0 text-small text-dim">No archived wolt.</p>
      ) : (
        list.map((x) => (
          <div key={x.wolt} className="flex items-center gap-2 py-1.5">
            <b className="flex-1 min-w-0 truncate font-mono text-ui">{x.wolt}</b>
            <button
              type="button"
              disabled={!!busy}
              onClick={() => back(x.wolt)}
              className="h-9 px-3 rounded-lg border border-line bg-surface text-small font-semibold text-ink cursor-pointer disabled:opacity-50"
            >
              {busy === x.wolt ? "Bringing back…" : "Bring back"}
            </button>
          </div>
        ))
      )}
      {note && <p className="mt-1 mb-0 text-small text-acc">{note}</p>}
    </div>
  );
}

// On a phone the window sits in the middle, where its name box is already above the keyboard, so the phone has no reason
// to shove the page. When the box is pressed the window glides up to the middle of what the keyboard leaves, along with
// it: the height is a guess the first time (a phone tells it only once the keyboard is up), then the one it told.
let keyboard = 0;
function useLift(box: RefObject<HTMLElement | null>, inside: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const el = box.current,
      win = inside.current?.closest<HTMLElement>("[role=dialog]"),
      seen = window.visualViewport;
    if (!el || !win || !seen || window.matchMedia("(hover: hover)").matches) return;
    let down: ReturnType<typeof setTimeout>;
    const place = () => {
      const all = win.parentElement!.clientHeight,
        left = all - (keyboard || all * 0.435);
      win.style.setProperty("--from", `${win.offsetTop}px`);
      win.style.setProperty("--to", `${Math.round((left - win.offsetHeight) / 2)}px`);
      win.dataset.up = "";
    };
    const up = () => {
      clearTimeout(down);
      place();
      // an iPhone shoves the whole page up to show the box it is about to type in, wherever the box is, and the page then
      // jumps back. It looks at the box as it takes the focus: for that moment the box says it is far above, so it leaves
      // the page alone.
      el.style.transform = "translateY(-2000px)";
      requestAnimationFrame(() => {
        el.style.transform = "";
      });
    };
    const drop = () => {
      down = setTimeout(() => delete win.dataset.up, 60);
    };
    const told = () => {
      const h = win.parentElement!.clientHeight - seen.height;
      if (document.activeElement !== el || h < 120 || Math.abs(h - (keyboard || 0)) < 8) return;
      keyboard = h;
      place();
    };
    el.addEventListener("focus", up);
    el.addEventListener("blur", drop);
    seen.addEventListener("resize", told);
    return () => {
      clearTimeout(down);
      el.removeEventListener("focus", up);
      el.removeEventListener("blur", drop);
      seen.removeEventListener("resize", told);
    };
  }, [box, inside]);
}

type Making = { firstHat: string; onClose: () => void; onMade?: (wolt: string) => void };
function NewWoltWindow(p: Making) {
  return (
    <Dialog label="New wolt" onClose={p.onClose} kind="window" className="egg-window">
      <NewWoltForm {...p} />
    </Dialog>
  );
}
// a part of its own, so what it sets up runs once the window is on the page
function NewWoltForm({ firstHat, onClose, onMade }: Making) {
  const [kinds, setKinds] = useState<Kind[] | null>(null),
    [kind, setKind] = useState(""),
    [name, setName] = useState(""),
    [hat, setHat] = useState(firstHat); // it stays on while you type; only a tap on a hat changes it
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [cracked, setCracked] = useState(false),
    [hatched, setHatched] = useState(false);
  const box = useRef<HTMLInputElement>(null),
    card = useRef<HTMLFormElement>(null);
  useLift(box, card);
  // the egg cracks once the window is there; a computer's keyboard can start at once, a phone's waits to be asked for
  useEffect(() => {
    const t = setTimeout(() => {
      setCracked(true);
      if (window.matchMedia("(hover: hover)").matches) box.current?.focus();
    }, 350);
    return () => clearTimeout(t);
  }, []);
  useEffect(() => {
    fetch("/api/creatures")
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((d: { creatures: Kind[] }) => {
        setKinds(d.creatures);
        setKind((k) => k || d.creatures[0]?.id || "");
      })
      .catch(() => {
        setKinds([]);
        setError("The lodge isn't answering. Try again in a moment.");
      });
  }, []);
  const ready = !!name.trim() && !!kind && !busy;
  async function make() {
    if (!ready) return;
    setBusy(true);
    setError("");
    try {
      const r = await fetch("/api/wolts/new", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name.trim(), creature: kind }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) {
        setError(d.error || "The lodge couldn't make it.");
        setBusy(false);
        return;
      }
      const made = d.wolt || name.trim();
      const bare = await putLook(made, undefined, hat);
      if (bare) setError("It's made, but its hat fell off. You can pick one on its card.");
      // it is made: it jumps for joy and says hello, then its first session opens
      (document.activeElement as HTMLElement | null)?.blur();
      setHatched(true);
      setTimeout(
        () => {
          onClose();
          if (d.session)
            window.dispatchEvent(
              new CustomEvent("lodge:watch", { detail: { wolt: made, session: d.session, thread: d.thread || "" } }),
            );
          else onMade?.(made);
        },
        bare ? 4000 : 1500,
      );
    } catch {
      setError("Couldn't reach the lodge. Try again.");
      setBusy(false);
    }
  }
  return (
    <form
      ref={card}
      className="px-5 pb-5 pt-4"
      onSubmit={(e) => {
        e.preventDefault();
        make();
      }}
    >
      {/* first in the window, so it takes the focus when the window opens, and no keyboard jumps up */}
      <IconButton label="Close" icon={<X size={16} />} onClick={onClose} className="absolute top-2.5 right-2.5" />
      <b className="block font-mono text-ui text-dim tracking-wide" aria-live="polite">
        {hatched ? `HELLO, ${name.trim().toUpperCase()}!` : "NEW WOLT"}
      </b>
      <Egg
        open={cracked}
        creature={kind}
        emoji={kinds?.find((k) => k.id === kind)?.emoji}
        hat={hat}
        className={`left-1/2 -translate-x-1/2 w-20 h-20 mt-2 ${hatched ? "egg-hello" : ""}`}
      />
      <label className="block text-small text-dim mb-1" htmlFor="new-wolt">
        What will you call it?
      </label>
      <input
        id="new-wolt"
        ref={box}
        autoComplete="off" // an iPhone offers your own contact card otherwise
        value={name}
        maxLength={20}
        onChange={(e) => setName(e.target.value)}
        placeholder="maple"
        className="w-full h-11 px-3 rounded-field border border-line bg-surface text-chat text-ink outline-none focus:border-acc"
      />
      <span className="block text-small text-dim mt-2 mb-1">Creature</span>
      <div className="flex flex-wrap gap-2">
        {kinds === null ? (
          <span className="text-small text-dim">…</span>
        ) : (
          kinds.map((k) => (
            <Pill
              key={k.id}
              size="lg"
              on={kind === k.id}
              onClick={() => setKind(k.id)}
              icon={
                woltIcon(k.id) ? (
                  <img src={woltIcon(k.id)} alt="" className="pixel w-5 h-5 object-contain" />
                ) : (
                  <span aria-hidden="true">{k.emoji}</span>
                )
              }
            >
              {k.id}
            </Pill>
          ))
        )}
      </div>
      <span className="block text-small text-dim mt-2 mb-1">Hat</span>
      <HatRow hat={hat} pick={setHat} />
      {error && (
        <p role="alert" className="mt-3 mb-0 text-small text-[color:var(--color-danger,#b4442c)]">
          {error}
        </p>
      )}
      <Button type="submit" tone="main" size="lg" press="none" disabled={!ready} className="mt-4 w-full">
        {hatched ? "It hatched!" : busy ? "It's hatching…" : "Make the wolt"}
      </Button>
      <Archived />
    </form>
  );
}
