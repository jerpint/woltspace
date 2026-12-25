export type LodgeCommandAction = "new" | "sessions" | "apps" | "help" | "kill" | "terminal" | "site" | "wolts";
export type LodgeCommand = { tag: LodgeCommandAction; text: string; label: string; description: string };

// Native shortcuts; stopping a session opens a chooser with its own confirmation.
export const lodgeCommands: LodgeCommand[] = [
  { tag: "new", text: "/new", label: "New session", description: "Start a fresh session in a new chat" },
  { tag: "sessions", text: "/sessions", label: "Sessions", description: "Browse and open this wolt’s sessions" },
  { tag: "site", text: "", label: "Site", description: "Open this wolt’s site" },
  { tag: "apps", text: "/apps", label: "Apps", description: "See the lodge’s apps and their links" },
  { tag: "terminal", text: "", label: "Terminal", description: "Open the session terminal" },
  { tag: "help", text: "/help", label: "Help", description: "Learn how these shortcuts work" },
];

// A group chat has several wolts, so the shortcuts that need one wolt's session are not here: its wolts have a card
// of their own (pause one, open its terminal), and this opens it.
export const groupLodgeCommands: LodgeCommand[] = [
  { tag: "wolts", text: "/wolts", label: "Wolts in this chat", description: "Pause a wolt here, or open its terminal" },
  ...lodgeCommands.filter((command) => command.tag === "apps" || command.tag === "help"),
];
export const GROUP_SEATS_EVENT = "lodge:group-seats"; // detail: the chat's id. The chat's head opens its wolts' card

export function matchingLodgeCommands(text: string, from: LodgeCommand[] = lodgeCommands): LodgeCommand[] | null {
  if (!/^\/[^\s]*$/.test(text)) return null;
  const query = text.slice(1).toLowerCase();
  const direct = from.filter((command) => command.tag.startsWith(query));
  return direct.length ? direct : from.filter((command) => command.label.toLowerCase().includes(query));
}
