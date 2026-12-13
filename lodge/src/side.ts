// What each chat's side (the dock) or tray (medium, phone) is on, and the pages taken off it: one memory on this
// device (opener.ts's lodge-side), shared by the dock's chat tabs and the tray, so both widths agree and a reload
// keeps it. Read once; every change is stored and told to everyone showing it.
import { useSyncExternalStore } from "react";
import { readSide, withSide, SIDE_KEY, type Side } from "./opener";

let all: Record<string, Side> | null = null;
const subs = new Set<() => void>();
const NONE: Side = {};
const load = () => (all ??= readSide((k) => localStorage.getItem(k)));

export const sideOf = (thread: string): Side => load()[thread] || NONE;

export function setSide(thread: string, change: Side) {
  all = withSide(load(), thread, change);
  try {
    localStorage.setItem(SIDE_KEY, JSON.stringify(all));
  } catch {
    /* not remembered past this page */
  }
  for (const f of subs) f();
}

const subscribe = (f: () => void) => {
  subs.add(f);
  return () => {
    subs.delete(f);
  };
};
export const useSide = (thread: string): Side =>
  useSyncExternalStore(
    subscribe,
    () => sideOf(thread),
    () => NONE,
  );
