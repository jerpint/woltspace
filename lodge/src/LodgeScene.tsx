// The lodge's landscape, behind a lodge phone's home on a wide screen: mountains, pines and the river, drawn the way
// the lodge's own home page draws them, with its critters walking the bank. Nothing here can be tapped or read aloud.
import { useEffect, useMemo, useRef, useState } from "react";
import { CLOUD_PAL, CLOUDS, MAPS, PAL } from "./lodgeArt";
import { stillOffscreen } from "./still";

const uri = (w: number, h: number, rects: string) =>
  `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" shape-rendering="crispEdges">${rects}</svg>`)}`;

// rows of letters, a colour per letter, px to a side
function sprite(map: string[], pal: Record<string, string>, px: number) {
  const cols = Math.max(...map.map((r) => r.length));
  let rects = "";
  map.forEach((row, r) => {
    for (let c = 0; c < row.length; c++) {
      const fill = pal[row[c]];
      if (fill) rects += `<rect x="${c * px}" y="${r * px}" width="${px}" height="${px}" fill="${fill}"/>`;
    }
  });
  return { src: uri(cols * px, map.length * px, rects), w: cols * px, h: map.length * px };
}

// far snowy mountains, near hills with pines, the bank and the river: one column of colours at a time, as the lodge does
function land(cells: number) {
  const S = 5,
    H = 48,
    BANK = 34,
    RIVER = 40;
  const C = {
    fa: "#8AA6BA",
    fb: "#6A8698",
    sn: "#F0F4F8",
    sb: "#C8D8E8",
    na: "#3E5A32",
    nb: "#293E20",
    ta: "#3A7030",
    tb: "#2A5225",
    tc: "#1A3A18",
    tt: "#4A2810",
    ga: "#72B855",
    gb: "#4A8838",
    gc: "#2A5A1A",
    ea: "#5A4020",
    eb: "#3A2810",
    ra: "#90D4E8",
    rb: "#4AAAC8",
    rc: "#2A7AAA",
    rd: "#1A5888",
    ba: "#3A7030",
  };
  const grid: (string | undefined)[][] = Array.from({ length: cells }, () => new Array(H).fill(undefined));
  const dot = (x: number, y: number, c: string) => {
    if (x >= 0 && x < cells && y >= 0 && y < H) grid[x][y] = c;
  };
  const fp: number[] = [],
    np: number[] = [];
  for (let x = 0; x < cells; x++) {
    fp[x] = Math.round(
      7 + 5 * Math.sin(x * 0.05 + 0.3) + 3 * Math.sin(x * 0.12 + 1.7) + 1.5 * Math.sin(x * 0.04 + 0.9),
    );
    np[x] = Math.round(
      6 + 6 * Math.sin(x * 0.08 + 1.0) + 3.5 * Math.sin(x * 0.16 + 0.5) + 1.5 * Math.sin(x * 0.22 + 2.4),
    );
  }
  for (let x = 0; x < cells; x++) {
    const ft = BANK - 16 - fp[x],
      snow = ft + 3;
    for (let y = Math.max(ft, 0); y < BANK; y++)
      dot(x, y, y <= snow ? (y === snow ? C.sb : C.sn) : y === ft ? C.fb : C.fa);
    const nt = BANK - 2 - np[x];
    for (let y = Math.max(nt, 1); y < BANK; y++) dot(x, y, y === nt ? C.nb : C.na);
    dot(x, BANK, C.ga);
    dot(x, BANK + 1, C.gb);
    dot(x, BANK + 2, C.gc);
    dot(x, BANK + 3, C.ea);
    for (let y = BANK + 4; y < RIVER; y++) dot(x, y, C.eb);
    dot(x, RIVER, C.ba);
    dot(x, RIVER + 1, (x * 3 + 2) % 9 < 2 ? C.ra : x % 5 === 0 ? C.rb : C.rc);
    dot(x, RIVER + 2, C.rc);
    for (let y = RIVER + 3; y < H; y++) dot(x, y, C.rd);
  }
  const tree = (cx: number, base: number, h: number) => {
    for (let dy = 0; dy < h; dy++) {
      const hw = Math.floor((dy + 1) * 0.55),
        tc = dy < 2 ? C.ta : dy < h - 2 ? C.tb : C.tc;
      for (let dx = -hw; dx <= hw; dx++) dot(cx + dx, base - h + 1 + dy, tc);
    }
    dot(cx, base + 1, C.tt);
    dot(cx, base + 2, C.tt);
  };
  for (let tx = 3; tx < cells - 3; tx += 7 + ((tx * 13 + 5) % 5)) {
    const nt = BANK - 2 - np[tx];
    if (nt < BANK - 7) tree(tx, nt + Math.floor(np[tx] * 0.55), 5 + ((tx * 7) % 4));
  }
  let rects = ""; // one rect per run of a colour down a column, not one per cell
  for (let x = 0; x < cells; x++)
    for (let y = 0; y < H; ) {
      const c = grid[x][y];
      let n = 1;
      while (y + n < H && grid[x][y + n] === c) n++;
      if (c) rects += `<rect x="${x * S}" y="${y * S}" width="${S}" height="${n * S}" fill="${c}"/>`;
      y += n;
    }
  return { src: uri(cells * S, H * S, rects), w: cells * S, h: H * S };
}

const CLOUD_ROW = [
  { shape: "lg", px: 7, top: 38, secs: 150, wait: 0 },
  { shape: "md", px: 6, top: 52, secs: 115, wait: -42 },
  { shape: "sm", px: 6, top: 42, secs: 185, wait: -92 },
  { shape: "lg", px: 6, top: 56, secs: 135, wait: -68 },
  { shape: "md", px: 5, top: 46, secs: 165, wait: -125 },
  { shape: "sm", px: 5, top: 49, secs: 200, wait: -28 },
];
const FLOATS = ["🐟", "🍂", "💦", "🌿", "🪵", "🦆", "🐸", "🍄", "🌊", "🪨", "🌰", "🐛"];

export function LodgeScene() {
  const art = useMemo(
    () => ({
      land: land(820),
      bvA: sprite(MAPS.bvA, PAL.bv, 4),
      bvB: sprite(MAPS.bvB, PAL.bv, 4),
      rcA: sprite(MAPS.rcA, PAL.rc, 3),
      rcB: sprite(MAPS.rcB, PAL.rc, 3),
      log: sprite(MAPS.log, PAL.lg, 4),
      leaf: sprite(MAPS.leafG, PAL.lf, 4),
      fish: sprite(MAPS.fish, PAL.fs, 3),
      peek: sprite(MAPS.peek, PAL.pk, 4),
      clouds: CLOUD_ROW.map((c) => ({ ...c, ...sprite(CLOUDS[c.shape], CLOUD_PAL, c.px) })),
    }),
    [],
  );
  // now and then something happens: a beaver peeks up, a fish jumps, the log rolls, something drifts off
  const [peek, setPeek] = useState<number | null>(null),
    [fish, setFish] = useState<number | null>(null),
    [roll, setRoll] = useState(false);
  const [floats, setFloats] = useState<{ id: number; what: string; left: number; bottom: number; size: number }[]>([]);
  const n = useRef(0);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let timer = 0;
    const later: number[] = [];
    const after = (ms: number, f: () => void) => later.push(window.setTimeout(f, ms));
    const events = [
        () => {
          setPeek(15 + Math.random() * 55);
          after(5500, () => setPeek(null));
        },
        () => {
          setFish(80 + Math.random() * 200);
          after(2800, () => setFish(null));
        },
        () => {
          const id = ++n.current;
          setFloats((f) => [
            ...f,
            {
              id,
              what: FLOATS[Math.floor(Math.random() * FLOATS.length)],
              left: 8 + Math.random() * 84,
              bottom: 8 + Math.random() * 35,
              size: 14 + Math.random() * 18,
            },
          ]);
          after(3500, () => setFloats((f) => f.filter((x) => x.id !== id)));
        },
        () => {
          setRoll(true);
          after(800, () => setRoll(false));
        },
      ],
      odds = [0, 0, 0, 1, 2, 2, 3];
    const next = () => {
      timer = window.setTimeout(
        () => {
          if (document.visibilityState === "visible") events[odds[Math.floor(Math.random() * odds.length)]]();
          next();
        },
        7000 + Math.random() * 18000,
      );
    };
    next();
    return () => {
      clearTimeout(timer);
      later.forEach(clearTimeout);
    };
  }, []);
  const img = (a: { src: string; w: number; h: number }, cls = "") => (
    <img src={a.src} width={a.w} height={a.h} alt="" draggable={false} className={`block max-w-none ${cls}`} />
  );
  const two = (a: { src: string; w: number; h: number }, b: { src: string; w: number; h: number }, bob: string) => (
    <div className={`relative ${bob}`} style={{ width: a.w, height: a.h }}>
      {img(a, "ls-frm-a")}
      {img(b, "ls-frm-b absolute top-0 left-0")}
    </div>
  );
  return (
    <div ref={stillOffscreen} className="ls-scene" aria-hidden>
      <div className="absolute bottom-0 left-0">{img(art.land)}</div>
      <div className="ls-shimmer" />
      {art.clouds.map((c, i) => (
        <div
          key={i}
          className="ls-cloud"
          style={{ top: `${c.top}%`, animationDuration: `${c.secs}s`, animationDelay: `${c.wait}s` }}
        >
          {img(c)}
        </div>
      ))}
      <div className="ls-beaver">{two(art.bvA, art.bvB, "ls-bob-fast")}</div>
      <div className="ls-raccoon">{two(art.rcA, art.rcB, "ls-bob")}</div>
      <div
        className="ls-log"
        style={
          roll
            ? {
                animation: "none",
                transition: "transform .7s cubic-bezier(.68,-0.55,.27,1.55)",
                transform: "rotate(180deg) translateY(-10px)",
              }
            : undefined
        }
      >
        {img(art.log)}
      </div>
      <div className="ls-ripples">
        <i />
        <i />
        <i />
      </div>
      <div className="ls-leaf">{img(art.leaf)}</div>
      {peek !== null && (
        <div className="ls-peek" style={{ left: `${peek}%` }}>
          {img(art.peek)}
        </div>
      )}
      {fish !== null && (
        <div className="ls-fish" style={{ right: fish }}>
          {img(art.fish)}
        </div>
      )}
      {floats.map((f) => (
        <div key={f.id} className="ls-float" style={{ left: `${f.left}%`, bottom: `${f.bottom}%`, fontSize: f.size }}>
          {f.what}
        </div>
      ))}
    </div>
  );
}
