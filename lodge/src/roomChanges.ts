// Did the room's answer say anything new? Most answers in a quiet room are the same as the last one: drawing the whole
// page and saving the snapshot again for those is work nobody sees.
const REDRAW = 30_000; // the page still draws this often: "5m ago" is worked out when a line is drawn

export function answers() {
  let last = "",
    drawn = 0;
  const reacted = new Map<string, string>(); // what each message's reactions were when last told
  // "new": take it in; "old": the same, but the words that go by the clock are due; "": nothing to do
  return (rest: { reactions?: object }): "new" | "old" | "" => {
    const { reactions, ...said } = rest,
      text = JSON.stringify(said),
      now = Date.now();
    let fresh = text !== last;
    last = text;
    // an answer carries only some messages' reactions, and may say the same ones again
    for (const [id, list] of Object.entries(reactions || {})) {
      const is = JSON.stringify(list);
      if (is === (reacted.get(id) ?? "[]")) continue;
      reacted.set(id, is);
      fresh = true;
    }
    if (!fresh && now - drawn < REDRAW) return "";
    drawn = now;
    return fresh ? "new" : "old";
  };
}
