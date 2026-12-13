// A face: a wolt's sprite or a person's avatar, pixel-crisp, round when framed, with an optional ring in their colour and
// an optional state dot. Callers pass the picture (woltFace / personAvatar), so this stays free of who's who. See ui/README.md.
import { Dot, DOT } from "./parts";

const SIZE = { xs: "w-5 h-5", sm: "w-7 h-7", md: "w-9 h-9", lg: "w-[58px] h-[58px]" } as const;

export function Face({
  src,
  size = "sm",
  ring,
  state,
  label,
  busy,
  className = "",
}: {
  src: string;
  size?: keyof typeof SIZE;
  ring?: string; // a colour for the round frame (the wolt's or the person's); none: no frame
  state?: keyof typeof DOT; // a small dot at the bottom right
  label?: string; // alt text; leave out when the name is written next to it
  busy?: boolean; // the wolt is working: the face gnaws (index.css .gnaw-img)
  className?: string;
}) {
  return (
    <span className={`relative inline-block flex-none ${SIZE[size]} ${className}`}>
      <img
        src={src}
        alt={label || ""}
        className={`pixel block w-full h-full object-contain ${ring ? "rounded-full border-2 bg-paper" : ""} ${busy ? "gnaw-img" : ""}`}
        style={ring ? { borderColor: ring } : undefined}
      />
      {state && <Dot state={state} className="absolute right-0 bottom-0 ring-2 ring-panel" />}
    </span>
  );
}
