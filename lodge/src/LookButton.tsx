// The sun and moon at the top right of the main page: one tap turns the whole page light or dark (look.ts).
import { Moon, Sun } from "lucide-react";
import { setLook, useLook } from "./look";
import { IconButton } from "./ui/Button";

export function LookButton({ className = "" }: { className?: string }) {
  const dark = useLook() === "dark";
  return (
    <IconButton
      size="md"
      round
      tone="outline"
      label={dark ? "Dark. Switch to light" : "Light. Switch to dark"}
      icon={dark ? <Moon size={18} className="text-acc" /> : <Sun size={18} className="text-acc" />}
      onClick={() => setLook(dark ? "light" : "dark")}
      className={className}
    />
  );
}
