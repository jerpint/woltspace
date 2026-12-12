export type LodgeCommandAction = "new" | "sessions" | "apps" | "help" | "kill" | "terminal" | "site";
export type LodgeCommand = { tag: LodgeCommandAction; text: string; label: string; description: string };

// Native shortcuts; stopping a session opens a chooser with its own confirmation.
export const lodgeCommands: LodgeCommand[] = [
  { tag: "new", text: "/new", label: "New session", description: "Start a fresh session with this wolt" },
  { tag: "sessions", text: "/sessions", label: "Sessions", description: "See sessions and choose one to talk to" },
  { tag: "site", text: "", label: "Site", description: "Open this wolt’s site" },
  { tag: "apps", text: "/apps", label: "Apps", description: "See the lodge’s apps and their links" },
  { tag: "terminal", text: "", label: "Terminal", description: "Open the session terminal" },
  { tag: "help", text: "/help", label: "Help", description: "Learn how these shortcuts work" },
];

export function matchingLodgeCommands(text: string): LodgeCommand[] | null {
  if (!/^\/[^\s]*$/.test(text)) return null;
  const query = text.slice(1).toLowerCase();
  const direct = lodgeCommands.filter((command) => command.tag.startsWith(query));
  return direct.length ? direct : lodgeCommands.filter((command) => command.label.toLowerCase().includes(query));
}
