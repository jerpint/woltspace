// Shared interaction tuning. Keep behavior and delivery state independent of motion.
export const phoneMotion = {
  pressScale: 0.90,
  spring: { type: "spring", stiffness: 520, damping: 32 } as const,
  bubbleRise: 12,
  bubbleStartOpacity: 0.7,
  bubbleStartScale: 0.98,
  bubbleDuration: 0.25,
  statusRise: 4,
  statusDuration: 0.18,
  sentNoticeMs: 2200,
};
