// Ask a wolt: any place in the app can hand a request to a wolt of your choice. The place writes the request; the
// New message sheet opens with it already written, you pick the wolt, change the words if you like, and send. It
// starts a chat like any other, so the wolt answers, asks and reports there.
type Listener = (request: string) => void;
let listener: Listener | null = null;

export function askWolt(request: string) {
  listener?.(request);
}

// the app's one screen that can open the sheet listens here
export function onAskWolt(fn: Listener) {
  listener = fn;
  return () => {
    if (listener === fn) listener = null;
  };
}
