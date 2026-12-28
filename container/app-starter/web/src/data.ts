// What the app shows and what people typed. Pages read it with useData(); a save goes to the server by itself.
import { useSyncExternalStore } from "react";

export type Item = { id: string; title: string; text: string[]; ask?: string };
export type Section = { name: string; items: Item[] };
export type Data = { title: string; sections: Section[]; saved: Record<string, string> };
export type Save = "" | "Saving" | "Saved" | "Not saved, trying again";
type State = { data?: Data; failed: boolean; saves: Record<string, Save> };

let state: State = { failed: false, saves: {} };
const hear = new Set<() => void>();
const set = (change: Partial<State>) => {
  state = { ...state, ...change };
  for (const f of hear) f();
};
export const useData = () =>
  useSyncExternalStore(
    (f) => {
      hear.add(f);
      return () => hear.delete(f);
    },
    () => state,
  );

async function call(path: string, init?: RequestInit) {
  const r = await fetch(path, { cache: "no-store", ...init });
  // The lodge's login page is an answer too, but not JSON.
  if (!r.ok || !r.headers.get("Content-Type")?.startsWith("application/json")) throw new Error(`${path}: ${r.status}`);
  return r.json();
}

export async function load() {
  set({ failed: false });
  try {
    const data = (await call("/api/data")) as Data;
    document.title = data.title;
    set({ data });
  } catch {
    set({ failed: true });
  }
}

const timers: Record<string, number> = {};
export function save(id: string, text: string) {
  if (!state.data) return;
  set({ data: { ...state.data, saved: { ...state.data.saved, [id]: text } }, saves: { ...state.saves, [id]: "Saving" } });
  clearTimeout(timers[id]);
  timers[id] = window.setTimeout(() => send(id, text), 600);
}
async function send(id: string, text: string) {
  let now: Save = "Saved";
  try {
    const headers = { "Content-Type": "application/json" };
    await call("/api/save", { method: "POST", headers, body: JSON.stringify({ id, text }) });
  } catch {
    now = "Not saved, trying again";
  }
  if (state.data?.saved[id] !== text) return; // something newer is on its way
  set({ saves: { ...state.saves, [id]: now } });
  if (now !== "Saved") timers[id] = window.setTimeout(() => send(id, text), 5000);
}
addEventListener("beforeunload", (e) => {
  if (Object.values(state.saves).some((s) => s && s !== "Saved")) e.preventDefault();
});
