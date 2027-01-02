// The lodge's places along the bottom of a phone-sized screen, so they never sit only behind ☰.
import { AlarmClock, Hammer, Map as MapIcon, MessageCircle, PawPrint, Settings, SquareTerminal } from "lucide-react";
import { IconButton } from "./ui/Button";

export type Place = "chats" | "home" | "wolts" | "map" | "apps" | "wolves";

export function PlacesBar({
  at,
  go,
  waiting,
  wolves,
  onSettings,
  onShell,
}: {
  at: string;
  go: (to: Place) => void;
  waiting: number;
  wolves?: boolean;
  onSettings?: () => void;
  onShell?: () => void;
}) {
  const places = [
    ["chats", waiting ? `Messages: ${waiting} waiting on you` : "Messages", MessageCircle],
    ["wolts", "Your wolts", PawPrint],
    ["map", "The lodge map", MapIcon],
    ["apps", "Apps", Hammer],
    ["wolves", "Wolves", AlarmClock],
  ] as const;
  return (
    <nav
      data-places-bar
      aria-label="Lodge places"
      className="fixed inset-x-0 bottom-0 z-page flex items-center justify-around bg-panel border-t border-line pt-1 pb-[calc(4px+env(safe-area-inset-bottom))]"
    >
      {places
        .filter(([k]) => k !== "wolves" || wolves)
        .map(([k, label, Icon]) => (
          <span key={k} className="relative">
            <IconButton
              press="none"
              label={label}
              tone={at === k ? "outline" : "plain"}
              icon={<Icon size={19} />}
              onClick={() => go(k)}
            />
            {k === "chats" && waiting > 0 && (
              <span className="absolute top-0.5 right-0.5 w-2 h-2 rounded-full bg-acc pointer-events-none" />
            )}
          </span>
        ))}
      {onSettings && (
        <IconButton press="none" label="Lodge settings" icon={<Settings size={19} />} onClick={onSettings} />
      )}
      {onShell && <IconButton press="none" label="Terminal" icon={<SquareTerminal size={19} />} onClick={onShell} />}
    </nav>
  );
}
