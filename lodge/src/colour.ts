// Colour sums for a lodge's own theme: hex to OKLCH and back (so a hue can turn while the lightness stays), and the
// contrast a pair of colours reads at. No drawing, no storage.
export type Lch = { l: number; c: number; h: number };

const lin = (v: number) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
const gam = (v: number) => (v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055);
const full = (hex: string) => {
  const h = hex.slice(1);
  return h.length < 6 ? [...h].map((c) => c + c).join("") : h;
};
const parts = (hex: string) => [0, 2, 4].map((i) => Number.parseInt(full(hex).slice(i, i + 2), 16) / 255);
export const alphaOf = (hex: string) => full(hex).slice(6);
const written = (rgb: number[], alpha = "") =>
  `#${rgb
    .map((v) =>
      Math.round(Math.min(1, Math.max(0, v)) * 255)
        .toString(16)
        .padStart(2, "0"),
    )
    .join("")}${alpha}`;

export function toLch(hex: string): Lch {
  const [r, g, b] = parts(hex).map(lin);
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b),
    m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b),
    s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  const a = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    bb = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s;
  return {
    l: 0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    c: Math.hypot(a, bb),
    h: ((Math.atan2(bb, a) * 180) / Math.PI + 360) % 360,
  };
}

// a colour a screen can't show loses chroma until it can
export function toHex({ l, c, h }: Lch, alpha = ""): string {
  for (let chroma = c; ; chroma *= 0.93) {
    const a = chroma * Math.cos((h * Math.PI) / 180),
      b = chroma * Math.sin((h * Math.PI) / 180);
    const x = (l + 0.3963377774 * a + 0.2158037573 * b) ** 3,
      y = (l - 0.1055613458 * a - 0.0638541728 * b) ** 3,
      z = (l - 0.0894841775 * a - 1.291485548 * b) ** 3;
    const rgb = [
      4.0767416621 * x - 3.3077115913 * y + 0.2309699292 * z,
      -1.2684380046 * x + 2.6097574011 * y - 0.3413193965 * z,
      -0.0041960863 * x - 0.7034186147 * y + 1.707614701 * z,
    ];
    if (chroma < 0.002 || rgb.every((v) => v >= -0.0005 && v <= 1.0005))
      return written(
        rgb.map((v) => gam(Math.max(0, v))),
        alpha,
      );
  }
}

// `top` drawn over an opaque `under`
export function over(top: string, under: string): string {
  const a = alphaOf(top) ? Number.parseInt(alphaOf(top), 16) / 255 : 1,
    u = parts(under);
  return written(parts(top).map((v, i) => v * a + u[i] * (1 - a)));
}

const light = (hex: string) =>
  parts(hex)
    .map(lin)
    .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
export function contrast(a: string, b: string): number {
  const [hi, lo] = [light(a), light(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

// the hue a point on the drawn wheel shows (it is painted in HSL) as the hue the sums use
export function wheelHue(deg: number): number {
  const k = (n: number) => (n + deg / 30) % 12;
  const f = (n: number) => 0.5 - 0.4 * Math.max(-1, Math.min(k(n) - 3, 9 - k(n), 1));
  return toLch(written([f(0), f(8), f(4)])).h;
}
