// The press: every button in the kit gives under your finger the same way (astre's feel, tuned in motionStyle.ts:
// pressScale and spring). Off with reduced motion. `press="none"` for a button that must not move (a drag handle, a
// row in a list). Everything else of a button passes through: props, ref, disabled, its accessible name. See ui/README.md.
import { motion, useReducedMotion, type HTMLMotionProps } from "motion/react";
import { phoneMotion } from "../motionStyle";

export type PressProps = HTMLMotionProps<"button"> & { press?: "soft" | "none" };

export function Press({ press = "soft", type = "button", ...props }: PressProps) {
  const reduced = useReducedMotion();
  return (
    <motion.button
      type={type}
      {...props}
      whileTap={reduced || press === "none" ? undefined : { scale: phoneMotion.pressScale }}
      transition={phoneMotion.spring}
    />
  );
}
