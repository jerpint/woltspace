import { useId, useState } from "react";
import { PawPrint, TreePine, Squirrel, Leaf } from "lucide-react";

// A decorative activity cue, with a stable accessible label. Each shape changes only at the squeezed point.
export function WorkingGlyph({ wolt }: { wolt: string }) {
  const [at, setAt] = useState(0);
  const gradient = `gnaw-${useId().replace(/:/g, "")}`;
  const Icon = [PawPrint, TreePine, Squirrel, Leaf][at];
  return (
    <span className="chat-working-glyph" role="img" aria-label={`${wolt} is working`}>
      <Icon
        className="chat-working-glyph-icon"
        size={12}
        strokeWidth={2.1}
        stroke={`url(#${gradient})`}
        aria-hidden="true"
        onAnimationIteration={() => setAt((n) => (n + 1) % 4)}
      >
        <defs>
          <linearGradient id={gradient} x1="0" y1="0" x2="1" y2="0">
            <stop stopColor="#c4531e" />
            <stop offset="25%" stopColor="#b8862b" />
            <stop offset="50%" stopColor="#3a6644" />
            <stop offset="75%" stopColor="#8a4f9e" />
            <stop offset="100%" stopColor="#2f8a7a" />
          </linearGradient>
        </defs>
      </Icon>
    </span>
  );
}
