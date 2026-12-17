import { useEffect, useRef, useState } from "react";
import { ChatView, ThreadSheet } from "./App";
import { Composer } from "./Composer";
import type { Ctx } from "./Message";
import type { Msg } from "./room";
import { changeShellphone, encodeUpload, roomId, sharedCall, sharedMessages, type Shortcut } from "./shellphones";
import { threadColor } from "./Threads";
import { LinkButton } from "./ui/Button";

function address() {
  const p = new URLSearchParams(typeof location === "undefined" ? "" : location.search);
  const slug = p.get("shellphone"),
    thread = p.get("thread");
  return { slug: roomId(slug) ? slug : "", thread: roomId(thread) ? thread : "" };
}
export function useSharedRoom() {
  const [route, set] = useState(address);
  useEffect(() => {
    const read = () => set(address());
    window.addEventListener("popstate", read);
    return () => window.removeEventListener("popstate", read);
  }, []);
  function go(slug: string, thread = "", replace = false) {
    const target = slug ? `/?shellphone=${slug}${thread ? `&thread=${thread}` : ""}` : "/";
    if (replace) history.replaceState(slug ? history.state : null, "", target);
    else history.pushState({ shared: true }, "", target);
    set({ slug, thread });
  }
  const clear = () => {
    if (route.slug) go("", "", true);
  };
  return {
    ...route,
    clear,
    open: (slug: string, branch = "") => go(slug, branch, !!route.slug),
    show: (thread: string, replace = false) => go(route.slug, thread, replace),
    back: () => {
      if (history.state?.shared) history.back();
      else go(route.thread ? route.slug : "", "", true);
    },
  };
}
export type Route = ReturnType<typeof useSharedRoom>;
export function NativeRoom({ room, route, rows }: { room?: Shortcut; route: Route; rows: boolean }) {
  const { slug, thread } = route;
  const [messages, setMessages] = useState<Msg[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [lost, setLost] = useState(false);
  const [error, setError] = useState("");
  const [offline, setOffline] = useState(false);
  const stick = useRef((_on?: boolean) => {});
  const request = useRef(new AbortController());
  const retry = useRef<{ cid: string; thread: string; text: string; file?: File } | null>(null);
  const refresh = useRef(() => {});
  useEffect(() => {
    if (!room?.paired) return;
    const controller = new AbortController();
    request.current = controller;
    let after = 0,
      busy = false;
    async function read() {
      if (busy || controller.signal.aborted) return;
      busy = true;
      try {
        for (;;) {
          const result = await sharedCall(slug, { op: "read", after }, controller.signal);
          if (controller.signal.aborted) return;
          const next = sharedMessages(result.items, after);
          if (next.length) {
            setMessages((old) => old.concat(next));
            after = next[next.length - 1].n;
          }
          if (next.length < 40) break;
        }
        setOffline(false);
        setLoaded(true);
      } catch (e) {
        if (controller.signal.aborted) return;
        if (e instanceof Error && e.message === "disconnected") {
          controller.abort();
          setLost(true);
          setMessages([]);
        } else setOffline(true);
      } finally {
        busy = false;
      }
    }
    refresh.current = read;
    void read();
    const timer = setInterval(read, 3000);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, [slug, room?.paired]);
  useEffect(() => {
    if (room?.unread) void changeShellphone(slug, "seen").catch(() => {});
  }, [slug, room?.unread]);
  const color = threadColor(slug);
  if (lost || !room)
    return (
      <ThreadSheet back close={route.clear} color={color} name="Shared room" count={0}>
        <div className="p-4" role="status">
          Room disconnected. <LinkButton onClick={() => location.assign("/")}>Back to Chats</LinkButton>
        </div>
      </ThreadSheet>
    );
  const label = room.host.split(".")[0].replace(/^./, (s) => s.toUpperCase());
  const replies = new Map<string, Msg[]>();
  const roots: Msg[] = [];
  for (const m of messages) {
    if (!m.thread) roots.push(m);
    else {
      const branch = replies.get(m.thread) ?? [];
      branch.push(m);
      replies.set(m.thread, branch);
    }
  }
  const list = thread ? messages.filter((m) => m.id === thread || m.thread === thread) : roots;
  const ctx: Ctx = {
    me: "self",
    person: (email = "") => ({ email, name: email === "self" ? "You" : email.slice(7), color: threadColor(email) }),
    all: messages,
    people: [],
    wolts: [],
    seen: {},
    rows,
    view: () => {},
    sharedFile: async (m, index) => {
      try {
        const signal = request.current.signal;
        const result = await sharedCall(slug, { op: "get", id: m.id, index }, signal);
        if (signal.aborted) return;
        const bytes = Uint8Array.from(atob(result.file), (c) => c.charCodeAt(0));
        if (bytes.length > 8388608) throw Error();
        const a = document.createElement("a");
        a.download = m.files?.[index]?.name.replace(/[^a-zA-Z0-9_. -]/g, "_") || "file";
        a.href = URL.createObjectURL(new Blob([bytes], { type: "application/octet-stream" }));
        document.body.append(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 60000);
      } catch {
        setError("Download unavailable.");
      }
    },
  };
  async function submit(text: string, file?: File) {
    if (text.length > 8000 || (file && (!file.size || file.size > 8388608))) {
      setError("Use up to 8,000 characters and one nonempty file up to 8 MiB.");
      return false;
    }
    const last = retry.current;
    const cid =
      last && last.thread === thread && last.text === text && last.file === file
        ? last.cid
        : crypto.randomUUID().replaceAll("-", "");
    retry.current = { cid, text, file, thread };
    try {
      const signal = request.current.signal;
      const result = await sharedCall(
        slug,
        { op: "send", cid, thread, text, name: file?.name.slice(0, 120) || "", file: await encodeUpload(file) },
        signal,
      );
      if (signal.aborted || !roomId(result.id)) throw Error();
      retry.current = null;
      setError("");
      refresh.current();
      stick.current(true);
      if (!thread && address().slug === slug && !address().thread) route.show(result.id);
      return true;
    } catch {
      setError("Couldn’t confirm delivery. Send again to retry.");
      return false;
    }
  }
  const place = `shared:${slug}:${thread}`;
  return (
    <ThreadSheet
      back
      name={`${label} · Shared room`}
      count={Math.max(0, list.length - 1)}
      color={color}
      close={route.back}
    >
      <ChatView
        key={`feed:${place}`}
        place={place}
        list={list}
        ctx={ctx}
        state={{}}
        stick={stick}
        replies={thread ? undefined : replies}
        open={thread ? undefined : (id) => route.show(id)}
      />
      {offline && (
        <p role="status" className="text-center text-dim">
          Reconnecting…
        </p>
      )}
      {error && (
        <p role="alert" className="text-center text-acc">
          {error}
        </p>
      )}
      {loaded && thread && !list.length ? (
        <p className="p-4">Thread unavailable.</p>
      ) : (
        loaded && (
          <Composer
            key={`composer:${place}`}
            draft={place}
            wolts={[]}
            me="self"
            onText={() => {}}
            onFiles={() => {}}
            sharedSend={submit}
            placeholder={thread ? `Reply to everyone in ${label}` : `New thread in ${label}`}
          />
        )
      )}
    </ThreadSheet>
  );
}
