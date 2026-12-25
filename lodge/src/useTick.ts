import { createContext, useContext, useEffect, useState } from "react";
import { everyVisible } from "./visible.js";

// true for what is on the page but behind something else (a phone's chat list under an open chat)
export const Covered = createContext(false);

// A busy wolt's line of lore, a new one every few seconds: counts up while `on`, and stops when nobody can see it.
export function useTick(on: boolean, ms = 2400): number {
  const [tick, setTick] = useState(0),
    run = useContext(Covered) ? false : on;
  useEffect(() => (run ? everyVisible(() => setTick((n) => n + 1), ms) : undefined), [run, ms]);
  return tick;
}
