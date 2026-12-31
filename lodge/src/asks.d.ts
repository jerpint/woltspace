export function splitAsk(text?: string): { text: string; options: string[]; notes: string[] };
export function isPermission(options: string[]): boolean;
export function askState(options: string[], laterMine: string[]): { open: boolean; picked: string };
