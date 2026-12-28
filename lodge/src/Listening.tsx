// Listening: Shell's sheet. Tap the mic, talk, tap send: it goes to the room as a voice note and gets written down.
import { useEffect, useRef, useState } from "react";

// peaks: the note's real loudness in 32 steps, 0-99, for the bubble's bars (none when the phone gives no levels)
export type Recording = { blob: Blob; type: string; seconds: number; peaks?: number[] };

// every level the meter saw, squeezed into n bars: the loudest moment in each slice
export function squeeze(levels: number[], n = 32): number[] | undefined {
  if (!levels.length) return undefined;
  return Array.from({ length: n }, (_, i) => {
    const from = Math.floor((i * levels.length) / n),
      to = Math.max(from + 1, Math.floor(((i + 1) * levels.length) / n));
    return Math.round(Math.max(...levels.slice(from, to)) * 99);
  });
}

// Tapping send shows the note in the chat at once (onSend); the recording itself follows a moment later (onDone with
// the same id), when the phone has finished handing it over.
export function Listening({
  sprite,
  audio,
  onSend,
  onDone,
  onBlocked,
  cancel,
}: {
  sprite: string;
  audio: AudioContext | null;
  onSend: (seconds: number) => string;
  onDone: (r: Recording | null, cid?: string) => void;
  onBlocked?: () => void;
  cancel?: boolean; // turned true: the same as tapping cancel
}) {
  const [secs, setSecs] = useState(0);
  const [quiet, setQuiet] = useState(false); // the mic gives nothing: likely muted
  const [sure, setSure] = useState(false); // send tapped once on a note with no sound at all
  const bars = useRef<HTMLDivElement>(null);
  const heard = useRef<boolean | null>(null); // null: the phone gives no levels, so we can't tell
  const rec = useRef<{
    recorder: MediaRecorder;
    stream: MediaStream;
    parts: Blob[];
    start: number;
    keep: boolean;
    cid?: string;
    seconds?: number;
    levels: number[];
  } | null>(null);

  useEffect(() => {
    let frame = 0,
      clock = 0,
      ctx: AudioContext | null = null,
      lock: any = null,
      gone = false;
    (async () => {
      let stream: MediaStream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      } catch {
        onBlocked?.();
        onDone(null);
        return;
      } // no mic: say so, instead of the sheet just closing
      if (gone) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      const recorder = new MediaRecorder(stream),
        parts: Blob[] = [];
      const r: NonNullable<typeof rec.current> = (rec.current = {
        recorder,
        stream,
        parts,
        start: Date.now(),
        keep: true,
        levels: [],
      });
      recorder.ondataavailable = (e) => {
        if (e.data.size) parts.push(e.data);
      };
      recorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        if (!r.keep || !parts.length || (r.seconds ?? 0) < 0.7) return onDone(null, r.cid);
        const type = (parts[0].type || recorder.mimeType || "audio/mp4").split(";")[0];
        onDone({ blob: new Blob(parts, { type }), type, seconds: r.seconds!, peaks: squeeze(r.levels) }, r.cid);
      };
      recorder.start(1000);
      clock = window.setInterval(() => setSecs(Math.floor((Date.now() - r.start) / 1000)), 250);
      try {
        if ("wakeLock" in navigator) lock = await (navigator as any).wakeLock.request("screen");
      } catch {
        /* fine without */
      }
      // the level meter shows only real levels: never a made-up pulse, so a muted mic looks muted
      try {
        // like the Becky app: the meter's audio starts after the mic is open, so the phone hands it the mic's full level
        audio?.close().catch(() => {});
        ctx = new AudioContext();
        const an = ctx.createAnalyser();
        an.fftSize = 512;
        ctx.createMediaStreamSource(stream).connect(an);
        ctx.resume().catch(() => {});
        const buf = new Uint8Array(an.fftSize),
          lv = new Array(40).fill(0.06),
          t0 = performance.now();
        let last = 0,
          loud = t0;
        heard.current = false;
        const step = (now: number) => {
          frame = requestAnimationFrame(step);
          if (now - last < 70) return;
          last = now;
          an.getByteTimeDomainData(buf);
          const peak = buf.reduce((a, v) => Math.max(a, Math.abs(v - 128)), 0) / 128;
          lv.push(Math.max(0.06, Math.min(1, peak * 2.4)));
          r.levels.push(Math.min(1, peak * 2.4));
          lv.shift();
          if (peak > 0.01) {
            loud = now;
            heard.current = true;
          }
          setQuiet(now - loud > 3000); // silent for 3 s, at the start or later on
          [...(bars.current?.children || [])].forEach((b, i) => {
            (b as HTMLElement).style.transform = `scaleY(${lv[i]})`;
          });
        };
        frame = requestAnimationFrame(step);
      } catch {
        /* no levels on this phone: the bars stay still, and we don't guess */
      }
    })();
    return () => {
      gone = true;
      cancelAnimationFrame(frame);
      clearInterval(clock);
      ctx?.close().catch(() => {});
      lock?.release().catch(() => {});
    };
  }, []);

  const stop = (keep: boolean) => {
    const r = rec.current;
    if (!r || r.recorder.state === "inactive") return onDone(null);
    if (keep && heard.current === false && !sure) return setSure(true); // nothing came through: ask once
    r.keep = keep;
    r.seconds = Math.round((Date.now() - r.start) / 100) / 10;
    if (keep && r.seconds >= 0.7) r.cid = onSend(r.seconds); // in the chat now, not when the phone is done
    r.recorder.stop();
  };
  const stopNow = useRef(stop);
  stopNow.current = stop;
  useEffect(() => {
    if (cancel) stopNow.current(false);
  }, [cancel]);
  const warn =
    sure && heard.current === false
      ? "No sound was heard. Tap send again to send it anyway."
      : quiet
        ? "Can't hear you. Is your mic muted?"
        : "";
  const round = "w-[72px] h-[72px] rounded-full grid place-items-center cursor-pointer border-0";
  return (
    <div className="fixed inset-0 z-popover bg-scrim" data-busy>
      <div
        role="dialog"
        aria-label="Listening"
        className="absolute inset-x-0 bottom-0 top-[calc(env(safe-area-inset-top)+48px)] max-w-[640px] mx-auto flex flex-col px-[18px] pt-2 pb-[calc(24px+env(safe-area-inset-bottom))] bg-paper rounded-t-card animate-[rise_.22s_ease-out]"
      >
        <div className="w-9 h-[5px] mx-auto mb-4 rounded bg-line" />
        <div className="flex items-center gap-2.5">
          <img src={sprite} alt="" className="pixel w-[42px] h-[42px] animate-[bob_2.8s_ease-in-out_infinite]" />
          <div>
            <h2 className="m-0 font-mono font-semibold text-title text-acc">Listening</h2>
            <p className="m-0 text-dim text-ui">Talk, then tap send. It goes to the room as a voice note.</p>
          </div>
        </div>
        <div
          ref={bars}
          aria-hidden
          className={`flex items-center justify-center gap-[3px] h-[72px] mt-7 ${quiet ? "text-dim" : "text-acc"}`}
        >
          {Array.from({ length: 40 }, (_, i) => (
            <i
              key={i}
              className="block w-[3px] h-[72px] rounded-sm bg-current transition-transform duration-[90ms]"
              style={{ transform: "scaleY(.06)" }}
            />
          ))}
        </div>
        <div className="text-center font-light text-[40px] tabular-nums mt-1.5">
          {Math.floor(secs / 60)}:{String(secs % 60).padStart(2, "0")}
        </div>
        {warn && (
          <p role="alert" className="m-0 mt-3 text-center text-acc text-ui font-semibold">
            {warn}
          </p>
        )}
        <div className="flex-1" />
        <div className="flex justify-center gap-14">
          <div>
            <button type="button" aria-label="Cancel" className={`${round} bg-line`} onClick={() => stop(false)}>
              <svg
                viewBox="0 0 24 24"
                className="w-[30px] h-[30px] fill-none stroke-ink-soft stroke-[2.6] [stroke-linecap:round]"
              >
                <path d="M6 6l12 12M18 6L6 18" />
              </svg>
            </button>
            <span className="block mt-2 text-center text-dim font-mono text-xs">cancel</span>
          </div>
          <div>
            <button
              type="button"
              aria-label="Send"
              className={`${round} bg-go shadow-[0_4px_14px_#2e9d5755]`}
              onClick={() => stop(true)}
            >
              <svg
                viewBox="0 0 24 24"
                className="w-[30px] h-[30px] fill-none stroke-white stroke-[2.6] [stroke-linecap:round] [stroke-linejoin:round]"
              >
                <path d="M12 19V5M5 12l7-7 7 7" />
              </svg>
            </button>
            <span className="block mt-2 text-center text-dim font-mono text-xs">send</span>
          </div>
        </div>
      </div>
    </div>
  );
}
