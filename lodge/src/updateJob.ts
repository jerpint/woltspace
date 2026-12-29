// An update on its way. The lodge goes offline while it installs, so the page keeps the job itself (it survives a
// reload) and is done only when the lodge answers as the new release. The percentage between is an estimate from the
// time gone by: it slows as it goes and never reaches 100 on its own.
import { useEffect, useState } from "react";

const KEY = "woltspace-update";
const SLOW_AFTER = 180_000;
export type Job = { target: string; at: number };

function saved(): Job | null {
  try {
    const job = JSON.parse(localStorage.getItem(KEY) || "null");
    return job && typeof job.target === "string" && typeof job.at === "number" ? job : null;
  } catch {
    return null;
  }
}

export const percentAfter = (ms: number) => Math.max(3, Math.min(95, Math.round(95 * (1 - Math.exp(-ms / 30_000)))));

export function useUpdateJob(release: string | undefined, reload: () => void) {
  const [job, setJob] = useState<Job | null>(saved);
  const [now, setNow] = useState(Date.now);
  const done = !!job && release === job.target;
  useEffect(() => {
    if (!job || done) return;
    const tick = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(tick);
  }, [job, done]);
  const end = () => {
    localStorage.removeItem(KEY);
    setJob(null);
  };
  // the new release answered: show 100% for a moment, then load its page
  useEffect(() => {
    if (!done) return;
    const later = setTimeout(() => {
      localStorage.removeItem(KEY);
      reload();
    }, 1500);
    return () => clearTimeout(later);
  }, [done, reload]);
  const begin = (target: string) => {
    const next = { target, at: Date.now() };
    localStorage.setItem(KEY, JSON.stringify(next));
    setNow(next.at);
    setJob(next);
  };
  const percent = !job ? 0 : done ? 100 : percentAfter(now - job.at);
  return { job, done, percent, slow: !!job && !done && now - job.at > SLOW_AFTER, begin, end };
}
