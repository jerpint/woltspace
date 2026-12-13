// Hats, from the Hat Shop: each person picks one for themselves and one for each of their own wolts, and everyone in the
// room sees them on their faces. The room keeps the choices (state.looks for wolts, state.faces "hat-<id>" for people);
// App puts them in `worn` on every update, so any face drawn anywhere wears the right hat.
import list from "./hats/hats.json";

export const HATS = list as { id: string; name: string; w: number; h: number }[];
// inlined: a face is an SVG data URI, and an image inside one can only come from another data URI
const srcs = import.meta.glob("./hats/h-*.png", { eager: true, query: "?inline", import: "default" }) as Record<
  string,
  string
>;
export const hatSrc = (id?: string) => (id ? srcs[`./hats/h-${id}.png`] : undefined);
export const hatSize = (id: string) => HATS.find((h) => h.id === id) || { w: 16, h: 16 };

// A wolt that never chose wears a hat picked from its name, the same one on every screen. Choosing one saves it in the
// wolt's wolt.json (look.hat); choosing "none" saves NO_HAT, so a bare head stays bare.
export const NO_HAT = "none";
export function defaultHat(name: string) {
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return HATS[h % HATS.length].id;
}
export const woltHat = (name: string, looks: Record<string, Record<string, string>> = {}) => {
  const hat = looks[name]?.hat;
  return hat === undefined ? defaultHat(name) : hatSrc(hat) ? hat : "";
};

export const worn: { wolts: Record<string, string>; people: Record<string, string> } = { wolts: {}, people: {} };
export function wear(
  looks: Record<string, Record<string, string>> = {},
  faces: Record<string, string> = {},
  wolts: string[] = [],
) {
  worn.wolts = Object.fromEntries(
    [...new Set([...wolts, ...Object.keys(looks)])].map((w) => [w, woltHat(w, looks)]).filter(([, h]) => h),
  );
  worn.people = Object.fromEntries(
    Object.entries(faces)
      .filter(([, f]) => f.startsWith("hat-") && hatSrc(f.slice(4)))
      .map(([e, f]) => [e, f.slice(4)]),
  );
}
