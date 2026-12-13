// A sealed frame: HTML an agent wrote, drawn where it can reach nothing (pages.js makes the document, with its policy).
//
// Usually the frame is the page's own: a sandboxed frame with no origin, and the page itself may frame no address at
// all, so the sealed page can't be sent anywhere. On a lodge phone that shows its host their own wolts' sites, the page
// may frame the lodge's address. There the sealed page lives one frame further in: this frame is the room's own small
// wrapper (/sealed.html), which may frame nothing, and the wrapper holds the sandboxed frame. The wrapper passes the
// sealed page's messages out and ours in, unchanged, so whoever uses this talks to `contentWindow` as before.
import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import { otherOrigin } from "./pages";

// Whether sealed frames go through the wrapper is read from the page's own lock, the one thing that decides what a
// frame of ours could be sent to. A sealed page is our direct frame only when the lock is there and says exactly what
// the page was built with, frame-src 'none'. Anything else (another policy, or none to be found) and it goes through
// the wrapper, which may frame nothing whatever this page may. Read once, before anything is drawn, and never from
// what the room says later.
const lock =
  typeof document === "undefined" ? null : document.querySelector('meta[http-equiv="Content-Security-Policy"]');
const policy = lock ? (lock.getAttribute("content") || "").trim() : "";
export const wrapper = { on: !(lock && policy === "frame-src 'none'") };
// Whether the lock lets this page frame its own address: the lodge's terminal page, when the room is the lodge itself
// and says its terminal is here. Read from the lock, like the rest.
export const framesOwn = policy.startsWith("frame-src ") && policy.split(/\s+/).includes("'self'");

// Whether an address the room names as the lodge's may be framed as a trusted site: only one that is truly another
// place than this page, as the browser itself reads both. A site framed from the page's own origin, with its scripts
// and its own origin kept, could reach into the page. An address that can't be read, or isn't https, is no.
export const elsewhere = (base: string | undefined): string => otherOrigin(base, location.origin);

export const SealedFrame = forwardRef<HTMLIFrameElement, { html: string; title: string; className?: string }>(
  function SealedFrame({ html, title, className }, ref) {
    const own = useRef<HTMLIFrameElement>(null),
      wrapped = useRef(wrapper.on).current; // one way for this frame's whole life
    useImperativeHandle(ref, () => own.current as HTMLIFrameElement);
    useEffect(() => {
      if (!wrapped) return;
      const give = () => own.current?.contentWindow?.postMessage({ seal: 1, html }, location.origin);
      const hear = (e: MessageEvent) => {
        // the wrapper says when it is there to be handed the page
        if (
          own.current &&
          e.source === own.current.contentWindow &&
          e.origin === location.origin &&
          e.data &&
          e.data.seal === "ready"
        )
          give();
      };
      addEventListener("message", hear);
      give(); // already there (the page's HTML changed): hand it the new one
      return () => removeEventListener("message", hear);
    }, [html, wrapped]);
    return wrapped ? (
      <iframe ref={own} title={title} src="/sealed.html" referrerPolicy="no-referrer" allow="" className={className} />
    ) : (
      <iframe
        ref={own}
        title={title}
        srcDoc={html}
        sandbox="allow-scripts"
        referrerPolicy="no-referrer"
        allow=""
        className={className}
      />
    );
  },
);
