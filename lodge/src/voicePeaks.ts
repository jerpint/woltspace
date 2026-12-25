// The bars of a voice note that came without them: a wolt's spoken reply, or an older note. The page listens to the
// sound itself, once, and keeps what it measured on this device. Never made-up bars: a note that cannot be read here
// keeps its flat line.
import { useEffect, useState } from "react";

// How loud each of n slices is: its average energy (RMS), 0-99. A recorded note's bars come from a microphone's peaks
// (Listening.tsx); a finished sound file is far more even, and its peaks would draw every bar at the top. Three times
// the RMS puts ordinary speech in the upper half and leaves a pause low.
export function peaksOf(samples: Float32Array, n = 32): number[] | undefined {
  if (!samples.length) return undefined;
  return Array.from({ length: n }, (_, i) => {
    const from = Math.floor((i * samples.length) / n),
      to = Math.max(from + 1, Math.floor(((i + 1) * samples.length) / n));
    let energy = 0;
    for (let k = from; k < to; k++) energy += samples[k] * samples[k];
    return Math.round(Math.min(1, Math.sqrt(energy / (to - from)) * 3) * 99);
  });
}

const KEY = "lodge.voice.peaks.";
const asked = new Map<string, Promise<number[] | undefined>>();

function kept(src: string): number[] | undefined {
  try {
    const v = JSON.parse(localStorage.getItem(KEY + src) || "null");
    return Array.isArray(v) && v.length && v.every((x) => Number.isFinite(x)) ? v : undefined;
  } catch {
    return undefined;
  }
}

async function listen(src: string): Promise<number[] | undefined> {
  type Decoder = typeof OfflineAudioContext;
  const w = window as unknown as { OfflineAudioContext?: Decoder; webkitOfflineAudioContext?: Decoder };
  const Ctx = w.OfflineAudioContext || w.webkitOfflineAudioContext;
  if (!Ctx) return undefined;
  const r = await fetch(src);
  if (!r.ok) return undefined;
  const sound = await new Ctx(1, 1, 44100).decodeAudioData(await r.arrayBuffer());
  const peaks = peaksOf(sound.getChannelData(0));
  try {
    if (peaks) localStorage.setItem(KEY + src, JSON.stringify(peaks));
  } catch {
    /* no room: measured again next time */
  }
  return peaks;
}

export function measurePeaks(src: string): Promise<number[] | undefined> {
  let p = asked.get(src);
  if (!p) {
    const had = kept(src);
    p = had ? Promise.resolve(had) : listen(src).catch(() => undefined);
    asked.set(src, p);
  }
  return p;
}

// The bars to draw: the note's own when it has them, else what this page measures from its sound.
export function useVoicePeaks(own: number[] | undefined, src: string | undefined): number[] | undefined {
  const [measured, setMeasured] = useState<number[] | undefined>(() => (own?.length || !src ? undefined : kept(src)));
  useEffect(() => {
    if (own?.length || !src || src.startsWith("blob:")) return;
    let on = true;
    void measurePeaks(src).then((p) => on && setMeasured(p));
    return () => {
      on = false;
    };
  }, [own, src]);
  return own?.length ? own : measured;
}
