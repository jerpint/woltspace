// Short-lived animation eligibility, never persisted with messages.
const recentlySent = new Map<string, number>();
export function markSentMotion(cid: string) {
  const now = Date.now();
  for (const [id, at] of recentlySent) if (now - at > 5000) recentlySent.delete(id);
  recentlySent.set(cid, now);
}
export function takeSentMotion(cid: string) {
  const at = recentlySent.get(cid);
  recentlySent.delete(cid);
  return at !== undefined && Date.now() - at < 5000;
}

// Initial history, background catch-up, patches, and our own server echoes stay still.
export function incomingMotionEligible(
  m: { n: number; at: number; kind: string; email?: string; meta?: Record<string, string> },
  options: { initialized: boolean; visible: boolean; after: number; me: string; now: number },
) {
  const age = options.now - m.at;
  return (
    options.initialized &&
    options.visible &&
    m.n > options.after &&
    age >= 0 &&
    age < 5 &&
    ((m.kind === "wolt" && !m.meta?.note) || (m.kind === "human" && !!m.email && m.email !== options.me))
  );
}
