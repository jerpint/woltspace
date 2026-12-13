type Last = { cid?: string; kind: string; email?: string; pending?: boolean; failed?: boolean } | undefined;
export function sendHandoff(
  previous: string,
  last: Last,
  me: string,
): { pendingId: string; phase: "sending" | "sent" | "" } {
  if (!last || last.kind !== "human" || last.email !== me || !last.cid || last.failed)
    return { pendingId: "", phase: "" };
  if (last.pending) return { pendingId: last.cid, phase: "sending" };
  if (last.cid === previous) return { pendingId: "", phase: "sent" };
  return { pendingId: "", phase: "" };
}
