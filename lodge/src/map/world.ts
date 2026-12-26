// The lodge as a place you can pan and zoom (PixiJS 8 + pixi-viewport 6): the home page's landscape (mountains, pines,
// meadow, river), its critters (a fish jumps, a log floats by, a beaver peeks), and the lodge itself as one big hall where
// your wolts walk around. A wolt that works walks fast inside a turning window of its colour; one that waits on you stands
// still in an amber window. Around the lodge, places (a cave, a garden, a campfire, a dam...) for teams, later.
// Nothing a wolt writes is drawn here: names and states only. Tap a wolt and the page opens its chat.
import {
  Application,
  Container,
  Graphics,
  Point,
  Rectangle,
  Sprite,
  Text,
  Texture,
  TextureSource,
  TilingSprite,
} from "pixi.js";
import { Viewport } from "pixi-viewport";
import { CLOUD_PAL, CLOUDS, MAPS, PAL } from "../lodgeArt";

import moonUrl from "../scene/sky-moon.png";

const PROPS = import.meta.glob("./props/*.png", { eager: true, import: "default" }) as Record<string, string>;
const propUrl = (k: string) => PROPS[`./props/${k}.png`];

export type MapWolt = {
  name: string;
  sprite: string;
  color: string;
  ink?: string; // its colour as words on the page (a CSS value)
  kind?: string;
  drive?: string;
  st: "working" | "waiting" | "idle";
  line?: string;
  unread?: number;
  inside?: boolean;
}; // inside: in the hall; the rest wander the meadow
export type World = {
  update: (wolts: MapWolt[]) => void;
  fit: () => void;
  lodge: () => void;
  destroy: () => void;
  night: (on: boolean) => void;
};

const hex = (c: string) => parseInt(c.replace("#", "").slice(0, 6), 16);
const AMBER = 0xe8a23a,
  FONT = "Preahvihear",
  MONO = "JetBrains Mono, ui-monospace, Menlo, monospace";
const A = 4,
  WW = 3600,
  WH = 1700,
  GROUND = 1000,
  RIVER = 1340;
const nz = (i: number, k = 1) => {
  const s = Math.sin(i * 127.1 + k * 311.7) * 43758.5453;
  return s - Math.floor(s);
};
function cnv(w: number, h: number): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const x = c.getContext("2d")!;
  x.imageSmoothingEnabled = false;
  return [c, x];
}
const P = (x: CanvasRenderingContext2D, X: number, Y: number, w: number, h: number, col: string) => {
  x.fillStyle = col;
  x.fillRect(X, Y, w, h);
};
const tex = (c: HTMLCanvasElement) => {
  const t = Texture.from(c);
  t.source.scaleMode = "nearest";
  return t;
};
function mapTex(map: string[], pal: Record<string, string>) {
  const w = Math.max(...map.map((r) => r.length)),
    [c, x] = cnv(w, map.length);
  map.forEach((r, y) =>
    [...r].forEach((k, X) => {
      if (pal[k]) P(x, X, y, 1, 1, pal[k]);
    }),
  );
  return tex(c);
}
function glowTex(rgb = ["255,214,140", "255,170,80", "255,150,60"]) {
  const [c, x] = cnv(128, 128),
    g = x.createRadialGradient(64, 64, 0, 64, 64, 64);
  g.addColorStop(0, `rgba(${rgb[0]},.9)`);
  g.addColorStop(0.4, `rgba(${rgb[1]},.35)`);
  g.addColorStop(1, `rgba(${rgb[2]},0)`);
  x.fillStyle = g;
  x.fillRect(0, 0, 128, 128);
  return Texture.from(c);
}
const txt = (
  s: string,
  o: { f?: string; size?: number; w?: string; fill?: number; shadow?: boolean; ax?: number; ay?: number },
) => {
  const t = new Text({
    text: s,
    style: {
      fontFamily: o.f || MONO,
      fontSize: o.size || 11,
      fontWeight: (o.w || "600") as any,
      fill: o.fill ?? 0x18100a,
      dropShadow: o.shadow ? { color: 0, alpha: 0.6, blur: 0, distance: 2, angle: Math.PI / 2 } : undefined,
    },
    resolution: 3,
  });
  t.anchor.set(o.ax ?? 0.5, o.ay ?? 0);
  return t;
};
const loadImg = (src: string) =>
  new Promise<HTMLImageElement>((ok, no) => {
    const i = new Image();
    i.onload = () => ok(i);
    i.onerror = no;
    i.src = src;
  });

// ---------- the places around the lodge: art in art pixels, anchored bottom-centre ----------
type Place = { k: string; x: number; y: number; art: string; line?: number; w?: number; h?: number };
const PLACES: Place[] = [
  { k: "cave", x: 300, y: 1080, art: "cave" },
  { k: "garden", x: 700, y: 1100, art: "garden" },
  { k: "campfire", x: 1110, y: 1170, art: "fire" },
  { k: "dam", x: 760, y: RIVER + 150, art: "dam", line: 88 },
  { k: "workshop", x: 2540, y: 1120, art: "shed" },
  { k: "treehouse", x: 2960, y: 1110, art: "tree", line: 236 },
  { k: "lookout", x: 3360, y: 1150, art: "tower", line: 468 },
  { k: "dock", x: 2620, y: RIVER + 110, art: "dock", line: 76 },
];
const ART: Record<string, () => HTMLCanvasElement> = {
  shed() {
    const [c, x] = cnv(84, 60);
    for (let X = 8; X < 76; X++)
      for (let y = 14; y < 44; y++) P(x, X, y, 1, 1, ((X / 5) | 0) % 2 ? "#6b4424" : "#61401f");
    for (let X = 8; X < 76; X += 5) P(x, X, 14, 1, 30, "#4a2c14");
    P(x, 6, 14, 3, 46, "#5a3614");
    P(x, 75, 14, 3, 46, "#5a3614");
    for (let y = 0; y < 14; y++) P(x, 0, y, 84, 1, y % 3 === 2 ? "#4a2c14" : y % 2 ? "#8f5e30" : "#7c4f27");
    P(x, 0, 13, 84, 2, "#3e2412");
    P(x, 12, 40, 30, 3, "#a8743e");
    P(x, 14, 43, 2, 9, "#5a3614");
    P(x, 38, 43, 2, 9, "#5a3614");
    P(x, 18, 36, 8, 4, "#9aa3ad");
    P(x, 30, 37, 6, 3, "#c4531e");
    P(x, 20, 20, 18, 2, "#9aa3ad");
    for (let X = 20; X < 38; X += 2) P(x, X, 22, 1, 1, "#6a6a72");
    for (let i = 0; i < 6; i++) {
      const X = 52 + (i % 3) * 7 + (i > 2 ? 3 : 0),
        Y = i > 2 ? 44 : 50;
      P(x, X, Y, 7, 7, "#4a2c14");
      P(x, X + 1, Y + 1, 5, 5, "#c49058");
      P(x, X + 2, Y + 2, 3, 3, "#9a6a38");
    }
    P(x, 0, 58, 84, 2, "#3a2810");
    return c;
  },
  garden() {
    const [c, x] = cnv(112, 40);
    for (let X = 0; X < 112; X += 10) {
      P(x, X, 0, 2, 14, "#8f5e30");
      P(x, X, 0, 2, 1, "#b07a44");
    }
    P(x, 0, 4, 112, 1, "#a8743e");
    P(x, 0, 9, 112, 1, "#a8743e");
    for (let r = 0; r < 3; r++) {
      const y = 16 + r * 8;
      P(x, 2, y, 108, 5, "#6b4a2a");
      P(x, 2, y, 108, 1, "#7d5a36");
      for (let X = 5; X < 108; X += 6) {
        P(x, X, y - 2, 1, 3, "#3f8a3a");
        P(x, X - 1, y - 2, 1, 1, "#5fb04f");
        P(x, X + 1, y - 3, 1, 1, "#5fb04f");
        const v = nz(X, r);
        if (v < 0.25) {
          P(x, X - 1, y, 3, 2, "#e07a1f");
          P(x, X, y - 1, 1, 1, "#3f8a3a");
        } else if (v < 0.4) P(x, X, y, 2, 2, "#c43a2a");
      }
    }
    P(x, 96, 2, 2, 20, "#5a3614");
    P(x, 90, 8, 14, 2, "#5a3614");
    P(x, 94, 0, 6, 3, "#c49058");
    P(x, 93, 3, 8, 4, "#2f6fa3");
    return c;
  },
  dam() {
    const [c, x] = cnv(140, 34);
    for (let X = 0; X < 140; X++) {
      const h = Math.round(26 - ((X - 70) / 70) ** 2 * 18);
      for (let y = 34 - h; y < 34; y++) {
        const n = nz(X, y);
        P(x, X, y, 1, 1, y === 34 - h ? "#8f5e30" : n < 0.18 ? "#3e2412" : n < 0.4 ? "#8f5e30" : "#6b4424");
      }
    }
    for (let i = 0; i < 26; i++) {
      const X = (6 + nz(i, 3) * 128) | 0,
        y = (10 + nz(i, 4) * 20) | 0,
        l = (6 + nz(i, 5) * 10) | 0;
      for (let k = 0; k < l; k++) P(x, X + k, y + (((k * ((i % 3) - 1)) / 4) | 0), 1, 1, "#a8743e");
    }
    for (let X = 0; X < 140; X += 3) P(x, X, 32 + (X % 2), 2, 1, "#e8f6ff");
    return c;
  },
  tree() {
    const [c, x] = cnv(90, 134);
    P(x, 40, 40, 12, 94, "#5a3614");
    for (let y = 44; y < 134; y += 6) P(x, 42 + (y % 12 ? 0 : 6), y, 2, 3, "#3e2412");
    P(x, 34, 128, 24, 6, "#5a3614");
    const blob = (cx: number, cy: number, r: number, col: string) => {
      for (let y = -r; y <= r; y++)
        for (let X = -r; X <= r; X++) if (X * X + y * y <= r * r) P(x, cx + X, cy + y, 1, 1, col);
    };
    blob(45, 30, 28, "#2A5225");
    blob(30, 36, 18, "#2A5225");
    blob(62, 34, 18, "#2A5225");
    blob(42, 22, 20, "#3A7030");
    blob(56, 26, 12, "#3A7030");
    blob(36, 16, 8, "#4A8838");
    for (let i = 0; i < 30; i++) P(x, (20 + nz(i, 7) * 50) | 0, (10 + nz(i, 8) * 40) | 0, 2, 2, "#1A3A18");
    P(x, 10, 74, 70, 4, "#a8743e");
    P(x, 10, 78, 70, 2, "#5a3614");
    for (let X = 10; X < 80; X += 9) P(x, X, 64, 2, 10, "#8f5e30");
    P(x, 10, 64, 70, 2, "#8f5e30");
    P(x, 18, 80, 2, 54, "#5a3614");
    P(x, 26, 80, 2, 54, "#5a3614");
    for (let y = 84; y < 134; y += 7) P(x, 18, y, 10, 2, "#8f5e30");
    P(x, 60, 54, 14, 10, "#7c4f27");
    P(x, 59, 52, 16, 3, "#b14a32");
    P(x, 65, 57, 4, 4, "#ffd27a");
    return c;
  },
  tower() {
    const [c, x] = cnv(56, 150);
    for (let y = 30; y < 150; y++) {
      const k = (y - 30) / 120,
        l = Math.round(12 - k * 10),
        r = Math.round(44 + k * 10);
      P(x, l, y, 3, 1, "#5a3614");
      P(x, r, y, 3, 1, "#5a3614");
    }
    for (let y = 40; y < 150; y += 22) {
      const k = (y - 30) / 120,
        l = Math.round(12 - k * 10),
        r = Math.round(44 + k * 10);
      P(x, l, y, r - l + 3, 2, "#7c4f27");
      for (let i = 0; i < 20; i++) {
        const t = i / 20;
        P(x, Math.round(l + (r - l) * t), Math.round(y + t * 20), 2, 1, "#6b4424");
      }
    }
    P(x, 4, 30, 48, 4, "#a8743e");
    P(x, 4, 34, 48, 2, "#4a2c14");
    for (let X = 4; X < 52; X += 8) P(x, X, 20, 2, 10, "#8f5e30");
    P(x, 4, 20, 48, 2, "#8f5e30");
    for (let y = 0; y < 14; y++) {
      const hw = Math.round(4 + y * 1.9);
      P(x, 28 - hw, y, hw * 2, 1, y % 3 === 2 ? "#5e2418" : "#b14a32");
    }
    P(x, 10, 14, 2, 6, "#5a3614");
    P(x, 44, 14, 2, 6, "#5a3614");
    P(x, 27, 4, 3, 4, "#fff3b0");
    return c;
  },
  dock() {
    const [c, x] = cnv(110, 30);
    for (let X = 0; X < 80; X++) P(x, X, 8, 1, 4, X % 6 === 0 ? "#5a3614" : "#a8743e");
    P(x, 0, 12, 80, 1, "#4a2c14");
    for (let X = 2; X < 80; X += 14) P(x, X, 12, 3, 18, "#5a3614");
    P(x, 72, 0, 2, 8, "#5a3614");
    P(x, 70, 0, 6, 2, "#c4531e");
    for (let X = 84; X < 108; X++) {
      const d = Math.abs(X - 96);
      P(x, X, 18 + (d > 9 ? d - 9 : 0), 1, 6 - (d > 9 ? d - 9 : 0), "#8a4a28");
    }
    P(x, 84, 17, 24, 2, "#c4531e");
    return c;
  },
  cave() {
    const [c, x] = cnv(110, 76);
    for (let X = 0; X < 110; X++) {
      const h = Math.round(70 - ((X - 55) / 55) ** 2 * 52 + 3 * Math.sin(X * 0.3));
      for (let y = 76 - h; y < 76; y++) {
        const n = nz(X, y);
        P(x, X, y, 1, 1, y < 79 - h ? "#4A8838" : n < 0.12 ? "#5a5a62" : n < 0.5 ? "#7d7d84" : "#6a6a72");
      }
    }
    for (let y = 34; y < 76; y++) {
      if (y < 44) {
        const hh = Math.round(17 * Math.sqrt(Math.max(0, 1 - ((44 - y) / 10) ** 2))) || 0;
        P(x, 55 - hh, y, hh * 2, 1, "#1d1a1c");
      } else P(x, 38, y, 34, 1, "#1d1a1c");
    }
    P(x, 74, 58, 4, 6, "#ffd27a");
    P(x, 75, 56, 2, 2, "#3e2412");
    for (let i = 0; i < 8; i++) P(x, 44 + i * 3, 66 + (i % 2), 2, 2, "#8fd3f4");
    return c;
  },
};
const PLACE_SIZE: Record<string, [number, number]> = {
  shed: [84, 60],
  garden: [112, 40],
  dam: [140, 34],
  tree: [90, 134],
  tower: [56, 150],
  dock: [110, 30],
  cave: [110, 76],
};

type W = MapWolt & {
  c?: Container;
  win?: Container;
  blob?: Graphics;
  rays?: Graphics;
  body?: Sprite;
  nameBox?: Container;
  px?: number;
  py?: number;
  tx?: number | null;
  ty?: number;
  wait?: number;
  ph?: number;
  hover?: boolean;
};

export async function mountWorld(el: HTMLElement, onWolt: (name: string) => void, startsNight = false): Promise<World> {
  const size = () => ({ w: Math.max(1, el.clientWidth), h: Math.max(1, el.clientHeight) });
  const app = new Application();
  await app.init({
    width: size().w,
    height: size().h,
    background: startsNight ? 0x080720 : 0xcfe3ee,
    antialias: true,
    resolution: Math.min(2, devicePixelRatio || 1),
    autoDensity: true,
  });
  TextureSource.defaultOptions.scaleMode = "nearest";
  app.canvas.style.display = "block";
  app.canvas.style.touchAction = "none";
  el.append(app.canvas);
  const PR: Record<string, Texture> = {};
  await Promise.all(
    ["bed", "bench", "shelf", "lantern", "chest", "mug", "log", "mailbox", "fire0", "fire1", "fire2", "fire3"].map(
      async (k) => {
        const im = await loadImg(propUrl(k)),
          [c, x] = cnv(im.width, im.height);
        x.drawImage(im, 0, 0);
        PR[k] = tex(c);
      },
    ),
  );
  const GLOW = glowTex();

  const vp = new Viewport({
    screenWidth: size().w,
    screenHeight: size().h,
    worldWidth: WW,
    worldHeight: WH,
    events: app.renderer.events,
    passiveWheel: false,
    threshold: matchMedia("(hover:none)").matches ? 14 : 5,
  }); // a finger wobbles: still a tap
  app.stage.addChild(vp);
  vp.drag()
    .pinch()
    .wheel({ smooth: 4 })
    .decelerate({ friction: 0.93 })
    .clamp({ direction: "all", underflow: "center" });
  const zoomMin = () => Math.min(size().w / WW, size().h / WH) * 0.98;
  const clampZ = () => vp.clampZoom({ minScale: zoomMin(), maxScale: 3 });
  clampZ();
  const ro = new ResizeObserver(() => {
    const s = size(),
      mid = vp.center;
    app.renderer.resize(s.w, s.h);
    vp.resize(s.w, s.h, WW, WH);
    clampZ();
    vp.moveCenter(mid.x, mid.y);
  });
  ro.observe(el);

  const Lr: Record<string, Container> = {};
  ["sky", "clouds", "land", "river", "critters", "places", "lodge", "hall", "hallW", "glow", "labels"].forEach((k) => {
    Lr[k] = new Container();
    vp.addChild(Lr[k]);
  });
  Lr.hallW.sortableChildren = true;
  Lr.places.sortableChildren = true;

  // ---------- the landscape (the home page's generator, scaled up) ----------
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
  let daySky: Sprite; // behind the hills, by day; the night has its own (below)
  {
    const aw = WW / A,
      ah = RIVER / A,
      BK = GROUND / A,
      [c, x] = cnv(aw, ah);
    const sky = x.createLinearGradient(0, 0, 0, BK);
    sky.addColorStop(0, "#bcd8e8");
    sky.addColorStop(1, "#e8f0ec");
    const fp: number[] = [],
      np: number[] = [];
    for (let X = 0; X < aw; X++) {
      fp[X] = Math.round(
        10 + 9 * Math.sin(X * 0.025 + 0.3) + 5 * Math.sin(X * 0.06 + 1.7) + 3 * Math.sin(X * 0.017 + 0.9),
      );
      np[X] = Math.round(9 + 8 * Math.sin(X * 0.04 + 1) + 5 * Math.sin(X * 0.08 + 0.5) + 2 * Math.sin(X * 0.11 + 2.4));
    }
    for (let X = 0; X < aw; X++) {
      const ft = BK - 70 - fp[X] * 3;
      for (let y = ft; y < BK; y++)
        P(x, X, y, 1, 1, y <= ft + 7 ? (y === ft + 7 ? C.sb : C.sn) : y === ft + 8 ? C.fb : C.fa);
    }
    const haze = x.createLinearGradient(0, BK - 90, 0, BK);
    haze.addColorStop(0, "rgba(232,240,236,0)");
    haze.addColorStop(1, "rgba(232,240,236,.55)");
    x.fillStyle = haze;
    x.globalCompositeOperation = "source-atop"; // on the hills only: the sky behind has its own
    x.fillRect(0, BK - 90, aw, 90);
    x.globalCompositeOperation = "source-over";
    const [dc, dx] = cnv(1, BK);
    dx.fillStyle = sky;
    dx.fillRect(0, 0, 1, BK);
    dx.fillStyle = haze;
    dx.fillRect(0, BK - 90, 1, 90);
    daySky = new Sprite(tex(dc));
    daySky.scale.set(WW, A);
    Lr.land.addChild(daySky);
    for (let X = 0; X < aw; X++) {
      const nt = (BK - 8 - np[X] * 2.4) | 0;
      for (let y = nt; y < BK; y++) P(x, X, y, 1, 1, y === nt ? C.nb : C.na);
    }
    const tree = (cx: number, base: number, h: number) => {
      for (let dy = 0; dy < h; dy++) {
        const hw = Math.floor((dy + 1) * 0.42),
          col = dy < 3 ? C.ta : dy < h - 3 ? C.tb : C.tc;
        P(x, cx - hw, base - h + 1 + dy, hw * 2 + 1, 1, col);
      }
      P(x, cx, base + 1, 1, 3, C.tt);
    };
    for (let X = 4; X < aw - 4; X += 5 + ((X * 13 + 5) % 6)) {
      const nt = (BK - 8 - np[X] * 2.4) | 0;
      if (nt < BK - 6) tree(X, nt + 6 + ((X * 7) % 5), 12 + ((X * 7) % 9));
    }
    for (let X = 2; X < aw; X += 9 + ((X * 5) % 7)) tree(X, BK - 2, 7 + ((X * 3) % 5));
    for (let y = BK; y < ah; y++)
      for (let X = 0; X < aw; X++) {
        const r = (X * 73 + y * 151) % 97;
        P(x, X, y, 1, 1, y < BK + 2 ? C.ga : r < 6 ? C.gb : r < 8 ? "#86c766" : "#6aae4e");
      }
    for (let i = 0; i < 300; i++) {
      const X = (i * 197) % aw,
        y = BK + 4 + ((i * 61) % (ah - BK - 12));
      P(x, X, y, 1, 1, ["#f6e27a", "#f4f1ea", "#e98aa0", "#b9a4f0"][i % 4]);
    }
    const path = (x0: number, y0: number, x1: number, y1: number) => {
      const n = Math.hypot(x1 - x0, y1 - y0) | 0;
      for (let i = 0; i < n; i++) {
        const t = i / n,
          X = x0 + (x1 - x0) * t,
          Y = y0 + (y1 - y0) * t + Math.sin(t * Math.PI) * 6;
        P(x, X | 0, Y | 0, 4, 3, "#c9b083");
        if (i % 3 === 0) P(x, (X | 0) + 1, (Y | 0) + 3, 2, 1, "#a8906a");
      }
    };
    PLACES.forEach((p) =>
      p.y < RIVER
        ? path(WW / 2 / A, (GROUND + 40) / A, p.x / A, (p.y + 20) / A)
        : path(WW / 2 / A, (GROUND + 40) / A, p.x / A, (RIVER - 30) / A),
    );
    for (let X = 0; X < aw; X++) {
      P(x, X, ah - 6, 1, 1, C.gb);
      P(x, X, ah - 5, 1, 1, C.gc);
      P(x, X, ah - 4, 1, 2, C.ea);
      P(x, X, ah - 2, 1, 2, C.eb);
    }
    const s = new Sprite(tex(c));
    s.scale.set(A);
    Lr.land.addChild(s);
  }
  let river: TilingSprite;
  {
    const rh = (WH - RIVER) / A,
      [c, x] = cnv(64, rh);
    for (let X = 0; X < 64; X++) {
      P(x, X, 0, 1, 1, C.ba);
      P(x, X, 1, 1, 1, (X * 3 + 2) % 9 < 2 ? C.ra : X % 5 === 0 ? C.rb : C.rc);
      P(x, X, 2, 1, 1, C.rc);
      P(x, X, 3, 1, rh - 3, C.rd);
    }
    for (let i = 0; i < 50; i++)
      P(x, (i * 29) % 62, 5 + ((i * 17) % (rh - 8)), 2 + (i % 3), 1, i % 2 ? "#2A7AAA" : "#4AAAC8");
    river = new TilingSprite({ texture: tex(c), width: WW, height: WH - RIVER });
    river.tileScale.set(A);
    river.y = RIVER;
    Lr.river.addChild(river);
  }
  const clouds = (
    [
      ["lg", 1.6, 110, 0.9],
      ["md", 1.4, 190, 1.3],
      ["sm", 1.3, 80, 1.8],
      ["lg", 1.2, 250, 0.7],
      ["md", 1.1, 140, 1.1],
      ["sm", 1.2, 300, 1.5],
      ["md", 1.5, 60, 0.8],
    ] as [string, number, number, number][]
  ).map(([k, s, y, v], i) => {
    const sp = new Sprite(mapTex(CLOUDS[k], CLOUD_PAL)) as Sprite & { v: number };
    sp.scale.set(A * s);
    sp.position.set((i * WW) / 7 + 80, y);
    sp.v = v * 8;
    Lr.clouds.addChild(sp);
    return sp;
  });

  // ---------- the lodge: one big hall ----------
  const LW = 1040,
    HALL = 300,
    WALLW = 20,
    FOUND = 16,
    LX = (WW - LW) / 2,
    LTOP = GROUND - FOUND - HALL - 2 * WALLW;
  const HX = LX + WALLW,
    HY = LTOP + WALLW,
    HWD = LW - 2 * WALLW,
    HFLOOR = HY + HALL;
  let chim = { x: 0, y: 0 },
    roofTop = 0;
  {
    const aw = LW / A,
      bodyH = (HALL + 2 * WALLW) / A,
      roofH = 78,
      ow = 12,
      [c, x] = cnv(aw + ow * 2, roofH + bodyH + FOUND / A + 2);
    P(x, ow + aw - 56, 4, 16, roofH - 6, "#7d7d84");
    for (let y = 6; y < roofH; y += 4)
      for (let X = 0; X < 16; X += 5) P(x, ow + aw - 56 + X + ((y / 4) % 2 ? 2 : 0), y, 4, 3, "#6a6a72");
    P(x, ow + aw - 58, 2, 20, 4, "#5a5a62");
    for (let y = 0; y < roofH; y++) {
      const hw = Math.round(((aw / 2 + ow) * (y + 1)) / roofH),
        cx = ow + aw / 2,
        row = (y / 4) | 0;
      P(x, cx - hw, y, hw * 2, 1, y % 4 === 3 ? "#5e2418" : row % 2 ? "#9a3f2c" : "#b14a32");
      if (y % 4 !== 3) for (let X = cx - hw + (row % 2 ? 3 : 0); X < cx + hw; X += 7) P(x, X, y, 1, 1, "#7a2f20");
    }
    P(x, 0, roofH - 2, aw + ow * 2, 3, "#4a1c12");
    for (let y = 0; y < bodyH; y++) {
      const k = y % 7;
      P(x, ow, roofH + y, aw, 1, k === 0 ? "#b07a44" : k === 6 ? "#4a2c14" : k < 3 ? "#8f5e30" : "#7c4f27");
    }
    for (let y = 0; y < bodyH; y += 7)
      for (const X of [ow - 5, ow + aw - 2]) {
        P(x, X, roofH + y, 7, 6, "#4a2c14");
        P(x, X + 1, roofH + y + 1, 5, 4, "#c49058");
        P(x, X + 2, roofH + y + 2, 3, 2, "#9a6a38");
      }
    for (let X = 0; X < aw; X += 6)
      for (let r = 0; r < FOUND / A; r += 2)
        P(x, ow + X + (r % 4 ? 3 : 0), roofH + bodyH + r, 5, 2, r % 4 ? "#8a8a8a" : "#9c9c9c");
    const cx = ow + aw / 2;
    for (let y = -7; y <= 7; y++)
      for (let X = -7; X <= 7; X++) {
        const d = X * X + y * y;
        if (d <= 49) P(x, cx + X, roofH - 24 + y, 1, 1, d > 36 ? "#4a2c14" : "#ffd27a");
      }
    P(x, cx - 7, roofH - 24, 15, 1, "#4a2c14");
    P(x, cx, roofH - 31, 1, 15, "#4a2c14");
    const s = new Sprite(tex(c));
    s.scale.set(A);
    s.position.set(LX - ow * A, LTOP - roofH * A);
    Lr.lodge.addChild(s);
    chim = { x: LX + LW - 50 * A, y: LTOP - roofH * A + 2 * A };
    roofTop = LTOP - roofH * A;
  }
  let hallFire = { x: 0, y: 0 };
  {
    const aw = HWD / A,
      ah = HALL / A,
      [c, x] = cnv(aw, ah);
    for (let X = 0; X < aw; X++) P(x, X, 0, 1, ah, ((X / 6) | 0) % 2 ? "#6b4424" : "#61401f");
    for (let X = 0; X < aw; X += 6) P(x, X, 0, 1, ah, "#4a2c14");
    P(x, 0, 0, aw, 4, "#3e2412");
    P(x, 0, 4, aw, 1, "#2c180b");
    for (let X = 30; X < aw; X += 60) P(x, X, 0, 4, 8, "#3e2412");
    const fl = ah - 16;
    P(x, 0, fl, aw, 16, "#8a6a48");
    for (let y = fl; y < ah; y += 4) P(x, 0, y, aw, 1, "#6e5236");
    for (let X = 0; X < aw; X += 13) P(x, X + (X % 2 ? 4 : 0), fl, 1, 16, "#6e5236");
    P(x, 0, fl, aw, 1, "#a8865c");
    const fx = aw / 2 - 22;
    for (let y = fl - 46; y < fl; y++)
      for (let X = 0; X < 44; X++) {
        const n = nz(X + fx, y);
        P(x, fx + X, y, 1, 1, n < 0.15 ? "#5a5a62" : n < 0.5 ? "#9c9c9c" : "#8a8a8a");
      }
    for (let y = fl - 30; y < fl; y++) {
      const hw = y < fl - 24 ? Math.round(12 * Math.sqrt(Math.max(0, 1 - ((fl - 24 - y) / 6) ** 2))) : 12;
      P(x, fx + 22 - hw, y, hw * 2, 1, "#1d1410");
    }
    P(x, fx - 4, fl - 48, 52, 4, "#5a3614");
    P(x, fx + 6, fl - 56, 4, 8, "#c49058");
    P(x, fx + 34, fl - 55, 5, 7, "#2f6fa3");
    P(x, 0, 0, 2, ah, "#2c180b");
    P(x, aw - 2, 0, 2, ah, "#2c180b");
    P(x, fx - 14, fl + 6, 72, 6, "#a33b2a");
    P(x, fx - 12, fl + 7, 68, 1, "#e0a74a");
    P(x, fx - 12, fl + 10, 68, 1, "#e0a74a");
    const s = new Sprite(tex(c));
    s.scale.set(A);
    s.position.set(HX, HY);
    Lr.hall.addChild(s);
    hallFire = { x: HX + (fx + 22) * A, y: HY + (fl - 2) * A };
  }
  const prop = (k: string, x: number, y: number, s = 3, parent = Lr.hall) => {
    const p = new Sprite(PR[k]);
    p.anchor.set(0.5, 1);
    p.scale.set(s);
    p.position.set(x, y);
    parent.addChild(p);
    return p;
  };
  const glow = (x: number, y: number, s: number, a: number) => {
    const g = new Sprite(GLOW) as Sprite & { base?: number };
    g.anchor.set(0.5);
    g.position.set(x, y);
    g.scale.set(s);
    g.blendMode = "add";
    g.alpha = a;
    Lr.glow.addChild(g);
    return g;
  };
  const hallFireS = prop("fire0", hallFire.x, hallFire.y, 3.4);
  [HX + 70, HX + 150, HX + 230].forEach((x) => prop("bed", x, HFLOOR - 56, 3.4));
  prop("shelf", HX + 120, HY + 130, 3.4);
  prop("shelf", HX + HWD - 150, HY + 130, 3.4);
  prop("chest", HX + HWD - 60, HFLOOR - 56, 3);
  [HX + HWD - 330, HX + HWD - 260].forEach((x) => prop("bench", x, HFLOOR - 56, 3.4));
  prop("mug", HX + HWD - 300, HFLOOR - 100, 2);
  const lanterns = [HX + 200, HX + HWD - 220].map((x) => {
    Lr.hall.addChild(new Graphics().rect(x - 1, HY + 20, 2, 30).fill(0x2c180b));
    prop("lantern", x, HY + 100, 2.8);
    return glow(x, HY + 80, 3, 0.5);
  });
  const hallGlow = glow(hallFire.x, hallFire.y - 40, 4, 0.5);
  const plaque = new Container();
  {
    const t = txt("the lodge", { f: FONT, size: 26, w: "400", fill: 0xfbe9c8 });
    const w = t.width + 30;
    plaque.addChild(
      new Graphics()
        .roundRect(-w / 2, 0, w, 44, 6)
        .fill(0x3e2412)
        .stroke({ color: 0x8f5e30, width: 3 }),
    );
    t.y = 4;
    plaque.addChild(t);
    plaque.position.set(WW / 2, LTOP - 60);
    Lr.labels.addChild(plaque);
  }
  const lodgeCap = txt("", { size: 12, fill: 0xfbe9c8, shadow: true });
  lodgeCap.position.set(WW / 2, LTOP - 12);
  Lr.labels.addChild(lodgeCap);
  const lodgeBig = txt("the lodge", { f: FONT, size: 110, w: "400", fill: 0xfbe9c8, shadow: true, ay: 1 });
  lodgeBig.position.set(WW / 2, HY + HALL / 2 + 30);
  lodgeBig.visible = false;
  Lr.labels.addChild(lodgeBig);
  prop("mailbox", LX + LW + 70, GROUND + 52, 4, Lr.places);

  // ---------- the places, free for teams ----------
  let fireS: Sprite | null = null,
    fireG: Sprite | null = null,
    camp: Place | null = null;
  const bigs: Container[] = [],
    signs: Container[] = [];
  PLACES.forEach((p) => {
    if (p.art === "fire") {
      const st = new Graphics();
      for (let i = 0; i < 9; i++)
        st.roundRect(p.x - 44 + i * 11, p.y - 6 + Math.sin((Math.PI * i) / 8) * 4, 12, 9, 3).fill(
          i % 2 ? 0x8a8a8a : 0x9c9c9c,
        );
      Lr.places.addChild(st);
      fireS = prop("fire0", p.x, p.y, 4); // with the hall: the night dims the places, never a flame
      fireG = glow(p.x, p.y - 24, 3.4, 0.45);
      [
        [p.x - 100, p.y + 30],
        [p.x + 100, p.y + 30],
      ].forEach(([x, y]) => prop("log", x, y, 4));
      camp = p;
      p.w = 440;
      p.h = 200;
    } else {
      const [aw, ah] = PLACE_SIZE[p.art],
        s = new Sprite(tex(ART[p.art]()));
      s.anchor.set(0.5, 1);
      s.scale.set(A);
      s.position.set(p.x, p.y);
      s.zIndex = p.y;
      Lr.places.addChild(s);
      p.w = aw * A;
      p.h = ah * A;
    }
    if (p.art === "cave" || p.art === "tower") {
      const g = glow(p.art === "cave" ? p.x + 80 : p.x - 4, p.art === "cave" ? p.y - 50 : p.y - p.h! + 20, 1.4, 0.4);
      g.base = 0.4;
    }
    const sign = new Container();
    sign.position.set(p.x - p.w! / 2 - 20, p.line && p.y > RIVER ? RIVER - 30 : p.y + (p.line ? 0 : 6));
    sign.addChild(new Graphics().rect(-3, -70, 6, 74).fill(0x5a3614));
    const nm = txt(`the ${p.k}`, { f: FONT, size: 17, w: "400", fill: 0xe6d6b8, ax: 0 }),
      sub = txt("free for a team", { size: 9.5, w: "400", fill: 0xcdbb9a, ax: 0 });
    const w = Math.max(nm.width, sub.width) + 18;
    nm.position.set(-1, -115);
    sub.position.set(-1, -91);
    sign.addChild(
      new Graphics().roundRect(-10, -118, w, 46, 5).fill(0x6e5a44).stroke({ color: 0x9c8a70, width: 2 }),
      nm,
      sub,
    );
    Lr.labels.addChild(sign);
    signs.push(sign);
    const big = txt(`the ${p.k}`, { f: FONT, size: 40, w: "400", fill: 0xffffff, shadow: true, ay: 1 });
    big.alpha = 0.8;
    big.position.set(p.x, p.y - p.h! - 20);
    big.visible = false;
    Lr.labels.addChild(big);
    bigs.push(big);
  });

  // ---------- critters from the home page ----------
  const fish = new Sprite(mapTex(MAPS.fish, PAL.fs)) as Sprite & { fx: number };
  fish.anchor.set(0.5);
  fish.scale.set(A * 0.9);
  fish.visible = false;
  Lr.critters.addChild(fish);
  const flog = new Sprite(mapTex(MAPS.log, PAL.lg));
  flog.anchor.set(0.5, 0.6);
  flog.scale.set(A * 0.9);
  flog.position.set(-200, RIVER + 230);
  Lr.critters.addChild(flog);
  const peek = new Sprite(mapTex(MAPS.peek, PAL.pk)) as Sprite & { px: number };
  peek.anchor.set(0.5, 0);
  peek.scale.set(A);
  peek.visible = false;
  Lr.critters.addChild(peek);
  {
    const m = new Graphics().rect(0, 0, WW, RIVER + 60).fill(0xffffff);
    Lr.critters.addChild(m);
    peek.mask = m;
  }
  const splash: (Graphics & { vx: number; vy: number; l: number })[] = [];
  let fishAt = 4,
    peekAt = 9,
    fishT0 = -1,
    peekT0 = -1;
  const spl = (x: number, y: number, n: number) => {
    for (let i = 0; i < n; i++) {
      const g = new Graphics().rect(0, 0, A, A).fill(i % 2 ? 0x90d4e8 : 0xffffff) as Graphics & {
        vx: number;
        vy: number;
        l: number;
      };
      g.position.set(x, y);
      g.vx = (Math.random() - 0.5) * 160;
      g.vy = -80 - Math.random() * 140;
      g.l = 0.8;
      Lr.critters.addChild(g);
      splash.push(g);
    }
  };

  // ---------- the wolts, in the hall ----------
  const tip = document.createElement("div");
  Object.assign(tip.style, {
    position: "absolute",
    pointerEvents: "none",
    zIndex: "5",
    display: "none",
    maxWidth: "240px",
    padding: "8px 10px",
    borderRadius: "10px",
    background: "var(--color-panel)",
    border: "1px solid var(--color-line)",
    boxShadow: "0 8px 24px #30251833",
    font: "12px/1.4 " + MONO,
    color: "var(--color-ink)",
  });
  el.append(tip);
  const showTip = (w: W, x: number, y: number) => {
    // a little card: the wolt's face and name, what it is and what drives it, what it is up to, and what a click does
    tip.replaceChildren();
    const top = document.createElement("div");
    Object.assign(top.style, { display: "flex", alignItems: "center", gap: "8px" });
    const face = document.createElement("img");
    face.src = w.sprite;
    face.alt = "";
    Object.assign(face.style, {
      width: "34px",
      height: "34px",
      imageRendering: "pixelated",
      borderRadius: "50%",
      border: `2px solid ${w.ink || w.color}`,
      background: "var(--color-pane-head)",
      objectFit: "contain",
    });
    const who = document.createElement("div");
    const b = document.createElement("b");
    b.textContent = w.name;
    b.style.color = w.ink || w.color;
    b.style.fontSize = "13px";
    who.append(b);
    if (w.kind) {
      const k = document.createElement("div");
      k.textContent = w.kind;
      k.style.color = "var(--color-dim)";
      who.append(k);
    }
    top.append(face, who);
    tip.append(top);
    const s = document.createElement("div");
    Object.assign(s.style, { color: "var(--color-ink-soft)", marginTop: "6px" });
    s.textContent =
      (w.st === "working" ? "● working" : w.st === "waiting" ? "● waiting on you" : "○ around") +
      (w.unread ? ` · ${w.unread} new` : "") +
      (w.line ? ` · ${w.line}` : "");
    tip.append(s);
    if (w.drive) {
      const c = document.createElement("div");
      Object.assign(c.style, {
        display: "inline-block",
        marginTop: "6px",
        padding: "2px 8px",
        border: "1px solid var(--color-line)",
        borderRadius: "999px",
        background: "var(--color-surface)",
      });
      c.textContent = w.drive;
      tip.append(c);
    }
    const hint = document.createElement("div");
    Object.assign(hint.style, { marginTop: "6px", color: "var(--color-acc)", fontSize: "11px" });
    hint.textContent = "click to open";
    tip.append(hint);
    const r = el.getBoundingClientRect();
    tip.style.left = Math.min(x - r.left + 14, r.width - 250) + "px";
    tip.style.top = y - r.top + 14 + "px";
    tip.style.display = "block";
  };
  const hideTip = () => {
    tip.style.display = "none";
  };
  const touch = matchMedia("(hover:none)").matches;
  const HALLR = { x: HX + 40, w: HWD - 80, y: HFLOOR - 58, h: 46 };
  // the meadow between the lodge and the river, away from the places
  const MEADOW = { x: 80, w: WW - 160, y: GROUND + 60, h: RIVER - GROUND - 130 };
  const busy = PLACES.map((p) => ({
    x0: p.x - p.w! / 2 - 40,
    x1: p.x + p.w! / 2 + 40,
    y0: p.y - p.h! - 20,
    y1: p.y + 70,
  }));
  const randIn = (w?: W) => {
    if (!w || w.inside) return { x: HALLR.x + Math.random() * HALLR.w, y: HALLR.y + Math.random() * HALLR.h };
    for (let k = 0; k < 40; k++) {
      const x = MEADOW.x + Math.random() * MEADOW.w,
        y = MEADOW.y + Math.random() * MEADOW.h;
      if (!busy.some((b) => x > b.x0 && x < b.x1 && y > b.y0 && y < b.y1)) return { x, y };
    }
    return { x: WW / 2 + (Math.random() - 0.5) * 600, y: GROUND + 120 };
  };
  const TEX = new Map<string, Texture>();
  let wolts: W[] = [];
  function rays(col: number, alpha: number) {
    const g = new Graphics();
    for (let i = 0; i < 12; i++) {
      const a = (i * Math.PI) / 6;
      g.moveTo(0, 0)
        .arc(0, 0, 40, a, a + 0.3)
        .lineTo(0, 0)
        .fill({ color: col, alpha });
    }
    return g;
  }
  // the wolt under a point on the screen: inside its box, the nearest body centre wins
  function pick(g: { x: number; y: number }): W | null {
    // zoomed far out (a phone opens the map that way) a wolt is a few pixels wide: the box grows to a fingertip, about 24 pixels each way
    const p = vp.toWorld(g.x, g.y),
      k = Math.max(1, (touch ? 24 : 14) / (22 * vp.scale.x));
    let best: W | null = null,
      bd = Infinity;
    for (const w of wolts) {
      if (w.px == null) continue;
      const dx = p.x - w.px,
        dy = p.y - (w.py! - 25);
      if (Math.abs(dx) > 22 * k || Math.abs(dy) > 35 * k + 8) continue;
      const d = Math.hypot(dx, dy);
      if (d < bd) {
        bd = d;
        best = w;
      }
    }
    return best;
  }
  function draw(w: W) {
    const c = new Container();
    c.eventMode = "none"; // the map itself finds the wolt under the pointer (pick), so a redraw never drops a hover
    const win = new Container(),
      blob = new Graphics(),
      inner = new Container();
    win.addChild(inner);
    inner.mask = blob;
    win.addChild(blob);
    win.y = -20;
    const col = w.st === "waiting" ? AMBER : hex(w.color);
    w.rays = undefined;
    if (w.st !== "idle") {
      inner.addChild(new Graphics().rect(-30, -30, 60, 60).fill({ color: col, alpha: 0.2 }));
      w.rays = rays(col, 0.45);
      inner.addChild(w.rays);
    }
    const body = new Sprite(TEX.get(w.sprite));
    body.anchor.set(0.5, 1);
    body.height = 50;
    body.scale.x = body.scale.y;
    const name = txt(w.name, { size: 10.5, fill: hex(w.color) }),
      tag = new Graphics()
        .roundRect(-name.width / 2 - 4, 1, name.width + 8, 15, 5)
        .fill({ color: 0xffffff, alpha: 0.9 });
    name.y = 1.5;
    const nameBox = new Container();
    nameBox.addChild(tag, name);
    nameBox.y = 2;
    c.addChild(new Graphics().ellipse(0, 0, 15, 4).fill({ color: 0, alpha: 0.18 }), win, body, nameBox);
    if (w.unread) {
      const b = new Container(),
        n = txt(String(w.unread), { size: 10, fill: 0xffffff, ay: 0.5 });
      b.addChild(new Graphics().circle(0, 0, 8).fill(0xc4531e).stroke({ color: 0xffffff, width: 1.5 }), n);
      b.position.set(-19, -46);
      c.addChild(b);
    }
    Object.assign(w, { c, win, blob, body, nameBox, ph: w.ph ?? Math.random() * 10 });
    Lr.hallW.addChild(c);
  }
  async function update(next: MapWolt[]) {
    await Promise.all(
      next
        .filter((w) => !TEX.has(w.sprite))
        .map(async (w) => {
          const t = Texture.from(await loadImg(w.sprite));
          t.source.scaleMode = "nearest";
          TEX.set(w.sprite, t);
        }),
    );
    const old = new Map(wolts.map((w) => [w.name, w]));
    const fits = (w: W) =>
      w.px != null &&
      (w.inside
        ? w.px >= HALLR.x - 1 && w.px <= HALLR.x + HALLR.w + 1 && w.py! >= HALLR.y - 1 && w.py! <= HALLR.y + HALLR.h + 1
        : w.py! > GROUND);
    Lr.hallW.removeChildren().forEach((o) => o.destroy({ children: true }));
    wolts = next.map((n) => {
      const o = old.get(n.name);
      const w: W = { ...n, px: o?.px, py: o?.py, ph: o?.ph };
      if (!fits(w)) {
        const p = randIn(w);
        w.px = p.x;
        w.py = p.y;
      }
      w.tx = null;
      draw(w);
      return w;
    });
    const inn = wolts.filter((w) => w.inside).length;
    lodgeCap.text = inn
      ? `${inn} ${inn === 1 ? "wolt" : "wolts"} awake inside · ${wolts.length - inn} out on the meadow`
      : `everyone's out on the meadow`;
    far = null;
  }

  // ---------- one ticker ----------
  let gone = false,
    far: boolean | null = null,
    night = false,
    clock = 0;
  const smoke: (Graphics & { l: number; vx: number })[] = [];
  // ---------- the night: its own sky behind the hills, and moonlight on everything that has no light of its own ----------
  const MOONLIT = ["clouds", "land", "river", "critters", "places", "lodge"];
  const sky = new Container();
  sky.visible = false;
  Lr.sky.addChild(sky);
  {
    const [c, x] = cnv(1, 64),
      g = x.createLinearGradient(0, 0, 0, 64);
    g.addColorStop(0, "#080720");
    g.addColorStop(0.5, "#1a1545");
    g.addColorStop(0.8, "#3b2463");
    g.addColorStop(1, "#6a3672");
    x.fillStyle = g;
    x.fillRect(0, 0, 1, 64);
    const s = new Sprite(tex(c));
    s.width = WW;
    s.height = GROUND;
    sky.addChild(s);
  }
  // stars in five sets, each twinkling to its own beat; a pale river of small ones runs across
  const STAR = [0xfff6d8, 0x9fe8ff, 0xc9b6ff, 0xffffff, 0xffc7e6];
  const stars = STAR.map((col, k) => {
    const g = new Graphics();
    for (let i = 0; i < 64; i++) {
      const x = Math.round((nz(i, k + 3) * WW) / A) * A,
        y = Math.round((nz(i, k + 11) ** 1.4 * 640) / A) * A;
      if (i % 9) g.rect(x, y, A, A).fill(col);
      else
        g.rect(x - A, y, A * 3, A)
          .rect(x, y - A, A, A * 3)
          .fill(col); // a bright one: a little cross
    }
    sky.addChild(g);
    return g;
  });
  {
    const milky = new Graphics();
    for (let i = 0; i < 420; i++) {
      const x = nz(i, 21) * WW,
        y = 470 - x * 0.11 + (nz(i, 22) + nz(i, 23) - 1) * 150;
      milky.rect(Math.round(x / A) * A, Math.round(y / A) * A, A, A).fill({
        color: i % 3 ? 0xb9a8ff : 0x8fdcff,
        alpha: 0.15 + nz(i, 24) * 0.35,
      });
    }
    sky.addChild(milky);
  }
  void loadImg(moonUrl).then((im) => {
    if (gone) return;
    const [c, x] = cnv(im.width, im.height);
    x.drawImage(im, 0, 0);
    const halo = new Sprite(glowTex(["214,222,255", "150,160,255", "120,120,255"])),
      moon = new Sprite(tex(c));
    for (const m of [halo, moon]) {
      m.anchor.set(0.5);
      m.position.set(WW / 2 + 760, 210);
      sky.addChild(m);
    }
    halo.alpha = 0.4;
    halo.scale.set(5);
    moon.scale.set(150 / im.width);
  });
  const shot = new Graphics();
  for (let i = 0; i < 12; i++) shot.rect(i * A * 1.6, -i * A, A, A).fill({ color: 0xffffff, alpha: 1 - i / 12 });
  shot.visible = false;
  sky.addChild(shot);
  let shotAt = 3,
    shotT0 = -1;
  // what glows at night only: the campfire's light on the grass, its sparks, and fireflies over the meadow
  const nightGlow = new Container();
  nightGlow.visible = false;
  Lr.glow.addChild(nightGlow);
  const lit = (x: number, y: number, sx: number, sy: number, col = 0xffffff) => {
    const g = new Sprite(GLOW);
    g.anchor.set(0.5);
    g.position.set(x, y);
    g.scale.set(sx, sy);
    g.tint = col;
    g.blendMode = "add";
    nightGlow.addChild(g);
    return g;
  };
  const fireplace = camp as Place | null;
  const pool = fireplace && lit(fireplace.x, fireplace.y + 8, 6.4, 1.9);
  for (const k of [0.75, 1.9]) lit(WW / 2 + A / 2, LTOP - 24 * A + A / 2, k, k); // someone is up in the attic
  const flies = Array.from({ length: 22 }, (_, i) => ({
    s: lit(0, 0, 0.16, 0.16, i % 3 ? 0xb6ff7a : 0x7affd8),
    x: 120 + nz(i, 31) * (WW - 240),
    y: GROUND + 40 + nz(i, 32) * (RIVER - GROUND - 60),
    p: nz(i, 33) * 6.3,
  }));
  const sparks: (Graphics & { l: number; vx: number })[] = [];
  const setNight = (on: boolean) => {
    night = on;
    sky.visible = nightGlow.visible = on;
    daySky.visible = !on;
    for (const k of MOONLIT) Lr[k].tint = on ? 0x5f6aa8 : 0xffffff;
    Lr.clouds.alpha = on ? 0.45 : 1;
    fireS?.scale.set(on ? 5.2 : 4);
    fireG?.scale.set(on ? 5 : 3.4);
    app.renderer.background.color = on ? 0x080720 : 0xcfe3ee;
  };
  setNight(startsNight); // before the first frame, so an evening never opens on daylight
  app.ticker.add((tk) => {
    const dt = Math.min(0.05, tk.deltaMS / 1000);
    clock += dt;
    const now = clock;
    for (const w of wolts) {
      if (w.st !== "waiting") {
        if (w.tx == null || (w.wait || 0) > 0) {
          w.wait = (w.wait || 0) - dt;
          if (w.wait <= 0 && w.tx == null) {
            const p = randIn(w);
            w.tx = p.x;
            w.ty = p.y;
          }
        } else {
          const dx = w.tx - w.px!,
            dy = w.ty! - w.py!,
            d = Math.hypot(dx, dy),
            v = (w.st === "working" ? 30 : 16) * dt;
          if (d < v) {
            w.px = w.tx;
            w.py = w.ty;
            w.tx = null;
            w.wait = 1 + Math.random() * (w.st === "working" ? 2 : 5);
          } else {
            w.px! += (dx / d) * v;
            w.py! += (dy / d) * v;
            w.body!.scale.x = (dx < 0 ? -1 : 1) * Math.abs(w.body!.scale.x);
          }
        }
      }
      w.c!.position.set(w.px!, w.py!);
      w.c!.zIndex = w.py!;
      if (w.st !== "idle") {
        const t = now + w.ph!,
          s = w.st === "waiting" ? 1 + 0.05 * Math.sin(t * 2.2) : 1;
        w.blob!.clear();
        for (let i = 0; i <= 20; i++) {
          const a = (i / 20) * Math.PI * 2,
            r = (18 + 1.6 * Math.sin(a * 3 + t * 1.1) + 1.2 * Math.sin(a * 2 - t * 0.8)) * s;
          if (i) w.blob!.lineTo(Math.cos(a) * r, Math.sin(a) * r);
          else w.blob!.moveTo(Math.cos(a) * r, Math.sin(a) * r);
        }
        w.blob!.fill(0xffffff);
        if (w.rays) {
          if (w.st === "working") w.rays.rotation = (t * 2 * Math.PI) / 15;
          else w.rays.alpha = 0.55 + 0.45 * Math.sin(t * 2.2);
        }
      }
    }
    if (fireS) fireS.texture = PR["fire" + (Math.floor(now * 8) % 4)];
    hallFireS.texture = PR["fire" + ((Math.floor(now * 8) + 2) % 4)];
    if (fireG) fireG.alpha = (night ? 0.42 : 0.45) + 0.08 * Math.sin(now * 9);
    hallGlow.alpha = (night ? 0.9 : 0.5) + 0.08 * Math.sin(now * 7);
    Lr.glow.children.forEach((g) => {
      const b = (g as Sprite & { base?: number }).base;
      if (b != null) g.alpha = (night ? 0.9 : b) + 0.05 * Math.sin(now * 3);
    });
    if (night) {
      stars.forEach((g, i) => {
        g.alpha = 0.62 + 0.38 * Math.sin(now * (0.9 + i * 0.35) + i * 1.7);
      });
      if (pool) pool.alpha = 0.4 + 0.07 * Math.sin(now * 8) + 0.04 * Math.sin(now * 13);
      for (const f of flies) {
        f.s.position.set(f.x + Math.sin(now * 0.5 + f.p) * 46, f.y + Math.sin(now * 0.8 + f.p * 2) * 18);
        f.s.alpha = Math.max(0, Math.sin(now * 1.4 + f.p * 3));
      }
      if (shotT0 < 0 && now > shotAt) {
        shotT0 = now;
        shot.position.set(700 + Math.random() * (WW - 1000), 40 + Math.random() * 180);
      }
      if (shotT0 >= 0) {
        const k = (now - shotT0) / 0.9;
        shot.visible = k < 1;
        shot.x -= dt * 620;
        shot.y += dt * 390;
        shot.alpha = 1 - k;
        if (k >= 1) {
          shotT0 = -1;
          shotAt = now + 5 + Math.random() * 9;
        }
      }
      if (fireplace && Math.random() < dt * 9) {
        const s = new Graphics().rect(0, 0, A, A).fill(Math.random() < 0.5 ? 0xffb347 : 0xff6a2b) as Graphics & {
          l: number;
          vx: number;
        };
        s.position.set(fireplace.x + (Math.random() - 0.5) * 34, fireplace.y - 50);
        s.l = 1;
        s.vx = (Math.random() - 0.5) * 30;
        nightGlow.addChild(s);
        sparks.push(s);
      }
    }
    for (let i = sparks.length - 1; i >= 0; i--) {
      const s = sparks[i];
      s.l -= dt * 0.6;
      s.y -= dt * 78;
      s.x += dt * (s.vx + Math.sin(now * 5 + i) * 14);
      s.alpha = Math.max(0, s.l);
      if (s.l <= 0) {
        s.destroy();
        sparks.splice(i, 1);
      }
    }
    lanterns.forEach((g) => (g.alpha = night ? 0.95 : 0.5));
    if (Math.random() < dt * 6) {
      const s = new Graphics()
        .circle(0, 0, 8 + Math.random() * 6)
        .fill({ color: night ? 0x8a8fa8 : 0xd9dde2, alpha: 0.8 }) as Graphics & { l: number; vx: number };
      s.position.set(chim.x + Math.random() * 20, chim.y);
      s.l = 1;
      s.vx = 6 + Math.random() * 10;
      Lr.lodge.addChild(s);
      smoke.push(s);
    }
    for (let i = smoke.length - 1; i >= 0; i--) {
      const s = smoke[i];
      s.l -= dt * 0.28;
      s.y -= dt * 34;
      s.x += dt * s.vx;
      s.scale.set(1 + (1 - s.l) * 1.8);
      s.alpha = Math.max(0, s.l * 0.7);
      if (s.l <= 0) {
        s.destroy();
        smoke.splice(i, 1);
      }
    }
    clouds.forEach((c) => {
      c.x += c.v * dt;
      if (c.x > WW + 40) c.x = -c.width - 40;
    });
    river.tilePosition.x += dt * 14;
    flog.x += dt * 22;
    flog.y = RIVER + 230 + Math.sin(now * 1.3) * 4;
    flog.rotation = Math.sin(now * 1.1) * 0.04;
    if (flog.x > WW + 120) flog.x = -260;
    if (now > fishAt && fishT0 < 0) {
      fishT0 = now;
      fish.fx = 1300 + Math.random() * 1000;
      fish.visible = true;
      spl(fish.fx, RIVER + 60, 8);
    }
    if (fishT0 >= 0) {
      const k = (now - fishT0) / 1.3;
      if (k >= 1) {
        fish.visible = false;
        fishT0 = -1;
        fishAt = now + 5 + Math.random() * 8;
        spl(fish.fx + 120, RIVER + 60, 10);
      } else {
        fish.position.set(fish.fx + k * 120, RIVER + 60 - Math.sin(k * Math.PI) * 150);
        fish.rotation = -0.9 + k * 1.8;
      }
    }
    if (now > peekAt && peekT0 < 0) {
      peekT0 = now;
      peek.px = [1400, 1900, 3200, 200][Math.floor(Math.random() * 4)];
      peek.visible = true;
    }
    if (peekT0 >= 0) {
      const k = now - peekT0,
        up = k < 0.6 ? k / 0.6 : k < 3.4 ? 1 : Math.max(0, 1 - (k - 3.4) / 0.6);
      peek.position.set(peek.px, RIVER + 60 - up * 44);
      if (k > 4) {
        peek.visible = false;
        peekT0 = -1;
        peekAt = now + 10 + Math.random() * 12;
      }
    }
    for (let i = splash.length - 1; i >= 0; i--) {
      const g = splash[i];
      g.l -= dt;
      g.vy += 420 * dt;
      g.x += g.vx * dt;
      g.y += g.vy * dt;
      g.alpha = Math.max(0, g.l);
      if (g.l <= 0) {
        g.destroy();
        splash.splice(i, 1);
      }
    }
    const f = vp.scale.x < 0.36;
    if (f !== far) {
      far = f;
      wolts.forEach((w) => (w.nameBox!.visible = !f));
      bigs.forEach((b) => (b.visible = f));
      signs.forEach((s) => (s.visible = !f));
      lodgeBig.visible = f;
      plaque.visible = !f;
      lodgeCap.visible = !f;
    }
  });

  // ---------- camera ----------
  const flyTo = (x: number, y: number, w: number, h: number, time = 450) => {
    const s = size(),
      z = Math.max(zoomMin(), Math.min(2.4, Math.min(s.w / w, s.h / h)));
    vp.animate({ time, position: new Point(x + w / 2, y + h / 2), scale: z, ease: "easeOutCubic" });
  };
  const lodge = () => flyTo(LX - 60, roofTop - 80, LW + 120, GROUND - roofTop + 160);
  const fit = () => flyTo(0, 0, WW, WH);
  // double tap (or double click): zoom in on that spot, twice as close; already as close as it goes, back out
  let lastTap = { t: 0, x: 0, y: 0 };
  // hover (a mouse): the wolt under the pointer gets its card of a tip. Plain DOM events on the canvas, by the wolt's
  // place in the world, so wolts being redrawn as the lodge changes can't drop it
  if (!touch) {
    const at = (e: PointerEvent) => {
      const r = app.canvas.getBoundingClientRect();
      return { x: e.clientX - r.left, y: e.clientY - r.top };
    };
    let held = false;
    app.canvas.addEventListener("pointerdown", () => {
      held = true;
      hideTip();
    });
    addEventListener("pointerup", () => {
      held = false;
    });
    app.canvas.addEventListener("pointermove", (e) => {
      if (held || e.pointerType !== "mouse") return;
      const b = pick(at(e));
      wolts.forEach((x) => (x.hover = x === b));
      app.canvas.style.cursor = b ? "pointer" : "";
      if (b) showTip(b, e.clientX, e.clientY);
      else hideTip();
    });
    app.canvas.addEventListener("pointerleave", () => {
      wolts.forEach((x) => (x.hover = false));
      app.canvas.style.cursor = "";
      hideTip();
    });
  }
  vp.on("clicked", (e) => {
    const hit = pick(e.screen);
    if (hit) {
      hideTip();
      lastTap = { t: 0, x: 0, y: 0 };
      onWolt(hit.name);
      return;
    } // a tap on a wolt: its card
    const now = performance.now(),
      { x, y } = e.screen;
    if (now - lastTap.t < 320 && Math.hypot(x - lastTap.x, y - lastTap.y) < 30) {
      const max = 3,
        z = vp.scale.x >= max * 0.95 ? Math.max(zoomMin(), vp.scale.x / 3) : Math.min(max, vp.scale.x * 2);
      vp.animate({ time: 320, position: new Point(e.world.x, e.world.y), scale: z, ease: "easeOutCubic" });
      lastTap = { t: 0, x: 0, y: 0 };
    } else lastTap = { t: now, x, y };
  });
  {
    const s = size();
    vp.setZoom(Math.max(zoomMin(), Math.min(2.4, Math.min(s.w / (LW + 120), s.h / (GROUND - roofTop + 160)))), true);
    vp.moveCenter(WW / 2, (roofTop + GROUND) / 2 + 30);
  }
  // pause when nobody can see it: the tab is hidden or the map is scrolled out of view
  let shown = true,
    visible = !document.hidden;
  const run = () => (shown && visible ? app.ticker.start() : app.ticker.stop());
  const io = new IntersectionObserver(([e]) => {
    shown = e.isIntersecting;
    run();
  });
  io.observe(el);
  const vis = () => {
    visible = !document.hidden;
    run();
  };
  document.addEventListener("visibilitychange", vis);
  return {
    update: (w) => {
      void update(w);
    },
    fit,
    lodge,
    night: setNight,
    destroy: () => {
      gone = true;
      ro.disconnect();
      io.disconnect();
      document.removeEventListener("visibilitychange", vis);
      tip.remove();
      app.destroy(true, { children: true, texture: true });
    },
  };
}
