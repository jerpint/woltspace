// /lodge-embed state & optimistic text/file/voice sending.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useAppScreen, useToldOnce } from "./appScreen";
import type { Recording } from "./Listening";
import { type Msg, type PageOrigin, postChatFiles, postChatMessage, postChatVoice, type Screen, useRoom } from "./room";
import { markSentMotion } from "./sentMotion";
import {
  chatOriginOf,
  chatSessionOf,
  formatDraftSessionLabel,
  latestKnownSession,
  parsePageQuoteMessage,
  readEmbedQuery,
  sessionStreamFor,
  useWoltRecentSession,
} from "./SessionStream";
import { useSiblingNotice } from "./siblingNotice";
import { useSeen } from "./Threads";

export type EmbedView = "draft" | "thread" | "stream";
type SendTarget = { replyTo: string; ses: string; previewSes: string; origin?: PageOrigin; screen?: Screen };
type RetrySpec =
  | { kind: "text"; text: string; tgt: SendTarget; wolt: string }
  | { kind: "files"; files: File[]; text: string; tgt: SendTarget; wolt: string }
  | { kind: "voice"; rec: Recording; tgt: SendTarget; wolt: string };

export function useEmbedController() {
  const init = useMemo(() => readEmbedQuery(typeof location !== "undefined" ? location.search : ""), []);
  const startQuote = Boolean(init.hasQuote && init.quote);
  const onApp = useAppScreen();
  const inApp = Boolean(onApp.name);
  const { state, msgs, setMsgs, error, setError, person, after } = useRoom();
  const { seen, mark } = useSeen(state.read);
  const [wolt, setWolt] = useState(init.wolt);
  const [curPage, setCurPage] = useState(init.page);
  const [draftOrigin, setDraftOrigin] = useState<PageOrigin>({ page: init.page, quote: init.quote });
  const [view, setView] = useState<EmbedView>(startQuote ? "draft" : init.thread ? "thread" : "stream");
  const [navd, setNavd] = useState(Boolean(startQuote || init.thread));
  const [sesTarget, setSessionTarget] = useState("recent");
  const [threadId, setThreadId] = useState(startQuote ? "" : init.thread);
  const [composerSlot, setComposerSlot] = useState(startQuote ? "" : init.thread);
  const [activeSession, setActiveSession] = useState("");
  const restoring = useRef(Boolean(!startQuote && init.thread));
  const msgsRef = useRef(msgs);
  msgsRef.current = msgs;
  const stick = useRef((_on?: boolean) => {});
  const vTgt = useRef(new Map<string, SendTarget>());
  const pendingRoots = useRef(new Map<string, Promise<string | null>>());
  const voiceResolvers = useRef(new Map<string, (id: string | null) => void>());
  const settledRoots = useRef(new Map<string, string>());
  const retries = useRef(new Map<string, RetrySpec>());

  const wName = inApp ? onApp.app?.wolt || "" : wolt || state.members.wolts[0]?.wolt || "";
  const wObj = state.members.wolts.find((w) => w.wolt === wName);
  const { recent, ready: sesReady } = useWoltRecentSession(wName);

  const openThread = useCallback((id: string) => {
    setNavd(true);
    setThreadId(id);
    setComposerSlot(id);
    setView("thread");
  }, []);

  const { roots, replies } = useMemo(() => {
    const map = new Map<string, Msg[]>();
    const top: Msg[] = [];
    for (const m of msgs) {
      if (m.thread) map.set(m.thread, [...(map.get(m.thread) || []), m]);
      else if (m.kind === "human" || m.kind === "wolt") top.push(m);
    }
    return { roots: top, replies: map };
  }, [msgs]);

  const latestSes = useMemo(
    () => latestKnownSession(recent?.name, wName, roots, replies, state),
    [recent?.name, wName, roots, replies, state],
  );

  useEffect(() => {
    if (!activeSession && latestSes) setActiveSession(latestSes);
  }, [activeSession, latestSes]);

  useEffect(() => {
    if (!restoring.current || !state.me || state.cached) return;
    restoring.current = false;
    const found = threadId ? roots.find((r) => r.id === threadId) : undefined;
    if (!found) {
      setThreadId("");
      setComposerSlot("");
      setView("stream");
      return;
    }
    const ses = chatSessionOf(found.id, found, replies.get(found.id) || [], state);
    if (ses) setActiveSession(ses);
  }, [state.me, state.cached, roots, replies, state, threadId]);

  useEffect(() => {
    const stateReady = Boolean(state.me || state.cached);
    if (
      !navd &&
      view === "stream" &&
      stateReady &&
      sesReady &&
      !latestSes &&
      (inApp ? wName : roots.length === 0 && curPage)
    )
      setView("draft");
  }, [navd, view, state.me, state.cached, sesReady, latestSes, roots.length, curPage, inApp, wName]);

  useEffect(() => {
    if (!threadId || msgs.some((m) => m.id === threadId)) return;
    const real = msgs.find((m) => m.cid === threadId);
    if (real) {
      // a new chat can land in a chat its session has already (settle)
      settledRoots.current.set(threadId, real.thread || real.id);
      setThreadId(real.thread || real.id);
    }
  }, [msgs, threadId]);

  const framed = Boolean(typeof window !== "undefined" && window.parent && window.parent !== window);
  const sesRef = useRef({ active: "", latest: "" });
  sesRef.current = { active: activeSession, latest: latestSes };
  useEffect(() => {
    if (inApp) return; // an app talks through appScreen.ts, and only about what is on screen
    if (framed) window.parent.postMessage({ shellphone: 1, type: "embed-ready" }, location.origin);
    const hear = (e: MessageEvent) => {
      if (e.origin !== location.origin || (framed && e.source !== window.parent)) return;
      if (e.data && typeof e.data === "object" && (e.data as { type?: string }).type === "embed-ping") {
        if (framed) window.parent.postMessage({ shellphone: 1, type: "embed-ready" }, location.origin);
        return;
      }
      const q = parsePageQuoteMessage(e.data);
      if (!q) return;
      if (framed) {
        const ack = q.id !== undefined ? { id: q.id } : {};
        window.parent.postMessage({ shellphone: 1, type: "page-quote-ack", ...ack }, location.origin);
      }
      const { active, latest } = sesRef.current;
      setWolt(q.wolt);
      setCurPage(q.page);
      setNavd(true);
      setDraftOrigin({ page: q.page, quote: q.quote });
      if (q.quote) setSessionTarget((p) => active || p || "recent");
      setView(q.quote || (!active && !latest) ? "draft" : "stream");
    };
    window.addEventListener("message", hear);
    return () => window.removeEventListener("message", hear);
  }, [framed, inApp]);

  const activeRoot = threadId ? roots.find((r) => r.id === threadId) : undefined;
  const isSettledThread = Boolean(threadId && activeRoot && !activeRoot.pending && !activeRoot.failed);
  const activeReplies = useMemo(() => (threadId ? replies.get(threadId) || [] : []), [threadId, replies]);
  const threadSes = threadId ? chatSessionOf(threadId, activeRoot, activeReplies, state) || activeSession : "";
  const threadOrigin = threadId ? chatOriginOf(threadId, activeRoot, state) : undefined;

  useEffect(() => {
    if (restoring.current) return;
    const persisted = view === "thread" && isSettledThread ? threadId : "";
    if (framed && !inApp) {
      window.parent.postMessage({ shellphone: 1, type: "embed-state", thread: persisted }, location.origin);
    }
    if (typeof history !== "undefined" && typeof location !== "undefined") {
      const u = new URL(location.href);
      if (persisted) {
        u.searchParams.set("thread", persisted);
        u.searchParams.delete("quote");
      } else {
        u.searchParams.delete("thread");
      }
      if (u.search !== location.search) history.replaceState(null, "", `${u.pathname}${u.search}${u.hash}`);
    }
  }, [framed, inApp, view, threadId, isSettledThread]);

  const streamSes = activeSession || latestSes;
  const lodgeState = useMemo(() => ({ ...state, lodge: true }), [state]);
  const streamData = useMemo(
    () => sessionStreamFor(wName, streamSes, roots, replies, lodgeState, seen),
    [wName, streamSes, roots, replies, lodgeState, seen],
  );

  const shown = onApp.open; // nothing is read behind a closed drawer
  useEffect(() => {
    if (!shown) return;
    if (view === "thread" && isSettledThread) {
      const tail = activeReplies.at(-1) || activeRoot;
      if (tail) mark(threadId, tail.n);
    } else if (view === "stream" && streamData.primaryChatId) {
      const pId = streamData.primaryChatId;
      const pTail = (replies.get(pId) || []).at(-1) || roots.find((r) => r.id === pId);
      if (pTail) mark(pId, pTail.n);
    }
  }, [
    shown,
    view,
    isSettledThread,
    threadId,
    activeReplies,
    activeRoot,
    streamData.primaryChatId,
    replies,
    roots,
    mark,
  ]);

  const siblingNotice = useSiblingNotice({
    thread: view === "thread" ? threadId : "",
    threadSes,
    streamSes,
    streamData,
    wName,
    roots,
    replies,
    state: lodgeState,
    seen,
    floor: activeRoot?.n || 0,
    openThread,
    openStream: () => {
      setActiveSession(threadSes);
      setNavd(true);
      setView("stream");
    },
  });

  const draftLabel = formatDraftSessionLabel(wName, sesTarget, recent);
  const previewSes = sesTarget === "recent" ? recent?.name || "" : sesTarget === "new" ? "" : sesTarget;

  const goesTo = view === "draft" ? previewSes : view === "thread" ? threadSes : streamSes;
  const { screen, tell } = useToldOnce(onApp.screen, goesTo, (chat) =>
    chatSessionOf(
      chat,
      roots.find((r) => r.id === chat),
      replies.get(chat) || [],
      state,
    ),
  );

  const targetNow = (): SendTarget => ({
    replyTo: view === "thread" ? threadId : view === "stream" ? streamData.primaryChatId : "",
    ses: view === "draft" ? sesTarget : streamSes || "recent",
    previewSes: view === "draft" ? previewSes : streamSes,
    origin: view === "draft" && draftOrigin.page ? draftOrigin : undefined,
    screen,
  });

  const prog = (cid: string, tail: string) => (p: number) =>
    setMsgs((m) =>
      m.map((x) => (x.id === cid ? { ...x, progress: p < 1 ? `sending ${Math.round(p * 100)}%` : tail } : x)),
    );

  const begin = (pre: string, patch: Partial<Msg>, tgt: SendTarget): string => {
    const cid = `${pre}${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
    markSentMotion(cid);
    setNavd(true);
    const mappedReply = tgt.replyTo ? settledRoots.current.get(tgt.replyTo) || tgt.replyTo : "";
    const row: Msg = {
      id: cid,
      cid,
      n: after.current + 0.9,
      at: Date.now() / 1000,
      kind: "human",
      email: state.me,
      pending: true,
      ...(mappedReply ? { thread: mappedReply } : {}),
      ...(tgt.previewSes ? { session: tgt.previewSes } : {}),
      ...(tgt.origin ? { origin: tgt.origin } : {}),
      ...(tgt.screen ? { screen: tgt.screen } : {}),
      ...patch,
    };
    setMsgs((m) => [...m, row]);
    if (view === "draft") {
      setThreadId(cid);
      setComposerSlot(cid);
      setView("thread");
    }
    stick.current();
    return cid;
  };

  const settle = async (cid: string, r: Response | null): Promise<string | null> => {
    const real = r?.ok ? ((await r.json().catch(() => null)) as Msg | null) : null;
    if (real?.id) {
      for (const f of real.files || []) if (!/^(\/|https?:)/.test(f.url)) f.url = `/${f.url}`;
      if (real.session) setActiveSession(real.session);
      const spec = retries.current.get(cid);
      // A new chat sent to a session that has a chat already is put in that chat: the answer names it as its thread.
      const home = real.thread || real.id;
      const opened = spec ? !spec.tgt.replyTo : !real.thread; // sent as a new chat
      if (spec?.tgt.screen) tell(home, spec.tgt.screen);
      if (opened) {
        settledRoots.current.set(cid, home);
        for (const [k, other] of retries.current.entries()) {
          if (other.tgt.replyTo === cid) retries.current.set(k, { ...other, tgt: { ...other.tgt, replyTo: home } });
        }
      }
      retries.current.delete(cid);
      setThreadId((cur) => (cur === cid ? home : cur));
      setMsgs((m) => {
        const swapped = m.some((x) => x.id === real.id)
          ? m.filter((x) => x.id !== cid)
          : m.map((x) => (x.id === cid ? real : x));
        return swapped.map((x) => (opened && x.thread === cid ? { ...x, thread: home } : x)).sort((a, b) => a.n - b.n);
      });
      window.dispatchEvent(new Event("room:refresh"));
      return opened ? home : real.id;
    }
    setMsgs((m) => m.map((x) => (x.id === cid ? { ...x, pending: false, failed: true, progress: undefined } : x)));
    setError(r ? ((await r.json().catch(() => ({}))) as { error?: string }).error || "That didn't send." : "Offline.");
    return null;
  };

  const resolveThread = async (replyTo: string): Promise<string | null> => {
    if (!replyTo) return "";
    const mapped = settledRoots.current.get(replyTo);
    if (mapped) return mapped;
    const inflight = pendingRoots.current.get(replyTo);
    if (inflight) return await inflight;
    const byCid = msgsRef.current.find((m) => m.cid === replyTo && m.id !== replyTo && !m.pending && !m.failed);
    if (byCid) return byCid.id;
    const local = msgsRef.current.find((m) => m.id === replyTo);
    if (local && (local.pending || local.failed)) return null;
    return replyTo;
  };

  const sendHttp = async (cid: string, spec: RetrySpec, replyThread: string): Promise<Response | null> => {
    try {
      if (spec.kind === "text") {
        const screen = spec.tgt.screen ? { screen: spec.tgt.screen } : {};
        const body = replyThread
          ? { text: spec.text, cid, thread: replyThread, ...screen }
          : {
              ...screen,
              text: spec.text,
              cid,
              who: { [spec.wolt]: "in" as const },
              ...(spec.tgt.ses ? { session: spec.tgt.ses } : {}),
              ...(spec.tgt.origin ? { origin: spec.tgt.origin } : {}),
            };
        return await postChatMessage(body);
      }
      if (spec.kind === "files") {
        const req = replyThread
          ? { files: spec.files, text: spec.text, cid, thread: replyThread, screen: spec.tgt.screen }
          : {
              files: spec.files,
              text: spec.text,
              cid,
              wolt: spec.wolt,
              session: spec.tgt.ses,
              origin: spec.tgt.origin,
              screen: spec.tgt.screen,
            };
        return await postChatFiles(req, prog(cid, "saving"));
      }
      const req = replyThread
        ? {
            blob: spec.rec.blob,
            type: spec.rec.type,
            seconds: spec.rec.seconds,
            peaks: spec.rec.peaks,
            cid,
            screen: spec.tgt.screen,
            thread: replyThread,
          }
        : {
            blob: spec.rec.blob,
            type: spec.rec.type,
            seconds: spec.rec.seconds,
            peaks: spec.rec.peaks,
            cid,
            screen: spec.tgt.screen,
            wolt: spec.wolt,
            session: spec.tgt.ses,
            origin: spec.tgt.origin,
          };
      return await postChatVoice(req, prog(cid, "transcribing"));
    } catch {
      return null;
    }
  };

  const dispatchSend = async (cid: string, spec: RetrySpec): Promise<string | null> => {
    retries.current.set(cid, spec);
    // A new chat is on its way before anything is awaited: a reply right behind it waits, and hears how it ended.
    let done = (_id: string | null) => {};
    if (!spec.tgt.replyTo) {
      const voice = voiceResolvers.current.get(cid);
      voiceResolvers.current.delete(cid);
      if (voice) done = voice;
      else
        pendingRoots.current.set(
          cid,
          new Promise<string | null>((res) => {
            done = res;
          }),
        );
    }
    const ended = (id: string | null) => {
      if (!spec.tgt.replyTo) pendingRoots.current.delete(cid);
      done(id);
      return id;
    };
    if (inApp) {
      const now = await onApp.check();
      if (!now) {
        await settle(cid, null);
        setError("Not sent: the lodge didn't confirm this app. Try again.");
        return ended(null);
      }
      if (now.wolt !== spec.wolt) {
        // The app has another wolt now: this waits, unsent, as a new chat with that one.
        await settle(cid, null);
        const tgt = { replyTo: "", ses: "recent", previewSes: "", screen: spec.tgt.screen };
        retries.current.set(cid, { ...spec, wolt: now.wolt, tgt });
        setMsgs((m) => m.map((x) => (x.id === cid ? { ...x, thread: undefined, session: undefined } : x)));
        setActiveSession("");
        setSessionTarget("recent");
        setThreadId(cid);
        setComposerSlot(cid);
        setView("thread");
        setError(`Not sent: this app's wolt is now ${now.wolt}. Tap your message to send it to ${now.wolt}.`);
        return ended(null);
      }
    }
    onApp.sent(spec.tgt.screen);
    if (!spec.tgt.replyTo) return ended(await settle(cid, await sendHttp(cid, spec, "")));
    const realThread = await resolveThread(spec.tgt.replyTo);
    if (!realThread) return await settle(cid, null);
    const updated: RetrySpec = { ...spec, tgt: { ...spec.tgt, replyTo: realThread } };
    retries.current.set(cid, updated);
    return await settle(cid, await sendHttp(cid, updated, realThread));
  };

  const onText = async (text: string) => {
    if (!wName) return;
    const tgt = targetNow();
    const cid = begin("t", { text }, tgt);
    await dispatchSend(cid, { kind: "text", text, tgt, wolt: wName });
  };

  const onFiles = async (list: File[], text: string) => {
    if (!wName) return;
    const tgt = targetNow();
    const local = list.map((f) => ({
      name: f.name,
      type: (f.name.split(".").pop() || f.type.split("/")[1] || "").toLowerCase(),
      size: f.size,
      url: URL.createObjectURL(f),
    }));
    const cid = begin("f", { text, files: local, progress: "sending" }, tgt);
    await dispatchSend(cid, { kind: "files", files: list, text, tgt, wolt: wName });
  };

  const onVoiceStart = (seconds: number) => {
    const tgt = targetNow();
    const cid = begin("v", { text: "", audio: "local", seconds }, tgt);
    vTgt.current.set(cid, tgt);
    if (!tgt.replyTo) {
      const p = new Promise<string | null>((res) => {
        voiceResolvers.current.set(cid, res);
      });
      pendingRoots.current.set(cid, p);
    }
    return cid;
  };

  const onVoiceDone = async (rec: Recording | null, cid?: string) => {
    const tgt = cid ? vTgt.current.get(cid) : undefined;
    if (cid) vTgt.current.delete(cid);
    if (!rec || !cid || !tgt || !wName) {
      if (cid) {
        const res = voiceResolvers.current.get(cid);
        voiceResolvers.current.delete(cid);
        pendingRoots.current.delete(cid);
        res?.(null);
        setMsgs((m) => m.filter((x) => x.id !== cid));
      }
      return;
    }
    setMsgs((m) =>
      m.map((x) =>
        x.id === cid ? { ...x, localUrl: URL.createObjectURL(rec.blob), seconds: rec.seconds, peaks: rec.peaks } : x,
      ),
    );
    await dispatchSend(cid, { kind: "voice", rec, tgt, wolt: wName });
  };

  const onRetry = async (cid: string) => {
    const spec = retries.current.get(cid);
    if (!spec) return;
    setError("");
    const progress = spec.kind === "files" ? "sending" : spec.kind === "voice" ? "transcribing" : undefined;
    setMsgs((m) => m.map((x) => (x.id === cid ? { ...x, pending: true, failed: false, progress } : x)));
    await dispatchSend(cid, spec);
  };

  return {
    onApp,
    screen,
    inApp,
    state,
    msgs,
    person,
    seen,
    stick,
    error,
    setError,
    framed,
    wName,
    wObj,
    curPage,
    roots,
    view,
    setView,
    setNavd,
    draftOrigin,
    setDraftOrigin,
    draftLabel,
    previewSes,
    setSessionTarget,
    threadId,
    composerSlot,
    isSettledThread,
    openThread,
    activeRoot,
    activeReplies,
    threadSes,
    threadOrigin,
    siblingNotice,
    streamSes,
    setActiveSession,
    streamData,
    onText,
    onFiles,
    onVoiceStart,
    onVoiceDone,
    onRetry,
  };
}
