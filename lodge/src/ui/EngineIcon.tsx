// An engine's own line icon (Claude Code, Codex, ...), built into the app and tinted with the text around it. Put it
// in a Pill's `icon` or beside an engine's name. An engine with no icon of ours shows its emoji. See ui/README.md.
const ICONS = import.meta.glob<string>("../../../public/static/engines/*.svg", {
  eager: true,
  query: "?url",
  import: "default",
});
export function EngineIcon({ h }: { h: { icon: string; emoji: string } }) {
  const url = ICONS[`../../../public${h.icon}`];
  if (!url) return h.emoji ? <span aria-hidden="true">{h.emoji}</span> : null;
  const mask = `url("${url}") center / contain no-repeat`;
  return <span aria-hidden="true" className="w-4 h-4 flex-none bg-current" style={{ mask, WebkitMask: mask }} />;
}
