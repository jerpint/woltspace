// A newer Woltspace release, as the lodge's state says it (UpdateOffer.tsx shows it).
// `direct` installs from the page; otherwise it is a new release line, with migration steps.
export type Update = {
  installed: string;
  target: string;
  notes: string;
  direct: boolean;
  running?: boolean;
  error?: string;
  attempt?: number; // the lodge's count of the installs it started
  since?: number; // when the lodge's program that counts them started
};
