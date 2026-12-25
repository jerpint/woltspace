export function isVisible(): boolean;
export function onVisibility(f: (visible: boolean) => void): () => void;
export function everyVisible(f: () => void, ms: number, back?: () => void): () => void;
