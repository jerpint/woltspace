// /lodge-embed state & optimistic text/file/voice sending.
import { useEffect, useMemo, useRef, useState } from "react";
import type { Recording } from "./Listening";
import { type Msg, type PageOrigin, postChatFiles, postChatMessage, postChatVoice, useRoom } from "./room";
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
import { useSeen } from "./Threads";

export type EmbedView = "draft" | "thread" | "stream";
type SendTarget = { replyTo: string; ses: string; previewSes: string; origin?: PageOrigin };

export function useEmbedController() {
  const init = useMemo(() => readEmbedQuery(typeof location !== "undefined" ? location.search : ""), []);
  const { state, msgs, setMsgs, error, setError, person, after } = useRoom();
  const { seen, mark } = useSeen(state.read);
  const [wolt, setWolt] = useState(init.wolt);
  const [curPage, setCurPage] = useState(init.page);
  const [draftOrigin, setDraftOrigin] = useState<PageOrigin>({ page: init.page, quote: init.quote });
  const [view, setView] = useState<EmbedView>(init.hasQuote && init.quote ? "draft" : "stream");
  const [navd, setNavd] = useState(Boolean(init.hasQuote && init.quote));
  const [sesTarget, setSessionTarget] = useState("recent");
  const [threadId, setThreadId] = useState("");
  const [activeSession, setActiveSession] = useState("");
  const stick = useRef((_on?: boolean) => {});
  const vTgt = useRef(new Map<string, SendTarget>());

  const wName = wolt || state.members.wolts[0]?.wolt || "";
  const wObj = state.members.wolts.find((w) => w.wolt === wName);
  const { recent, ready: sesReady } = useWoltRecentSession(wName);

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
    const stateReady = Boolean(state.me || state.cached);
    if (!navd && view === "stream" && stateReady && sesReady && !latestSes && roots.length === 0 && curPage)
      setView("draft");
  }, [navd, view, state.me, state.cached, sesReady, latestSes, roots.length, curPage]);

  useEffect(() => {
    if (!threadId || msgs.some((m) => m.id === threadId)) return;
    const real = msgs.find((m) => m.cid === threadId);
    if (real) setThreadId(real.id);
  }, [msgs, threadId]);

  const framed = Boolean(typeof window !== "undefined" && window.parent && window.parent !== window);
  const sesRef = useRef({ active: "", latest: "" });
  sesRef.current = { active: activeSession, latest: latestSes };
  useEffect(() => {
    if (framed) window.parent.postMessage({ shellphone: 1, type: "embed-ready" }, location.origin);
    const hear = (e: MessageEvent) => {
      if (e.origin !== location.origin || (framed && e.source !== window.parent)) return;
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
  }, [framed]);

  const activeRoot = threadId ? roots.find((r) => r.id === threadId) : undefined;
  const activeReplies = useMemo(() => (threadId ? replies.get(threadId) || [] : []), [threadId, replies]);
  const threadSes = threadId ? chatSessionOf(threadId, activeRoot, activeReplies, state) || activeSession : "";
  const threadOrigin = threadId ? chatOriginOf(threadId, activeRoot, state) : undefined;

  useEffect(() => {
    const tail = activeReplies.at(-1) || activeRoot;
    if (view === "thread" && threadId && tail) mark(threadId, tail.n);
  }, [view, threadId, activeReplies, activeRoot, mark]);

  const streamSes = activeSession || latestSes;
  const lodgeState = useMemo(() => ({ ...state, lodge: true }), [state]);
  const streamData = useMemo(
    () => sessionStreamFor(wName, streamSes, roots, replies, lodgeState, seen),
    [wName, streamSes, roots, replies, lodgeState, seen],
  );

  const draftLabel = formatDraftSessionLabel(wName, sesTarget, recent);
  const previewSes = sesTarget === "recent" ? recent?.name || "" : sesTarget === "new" ? "" : sesTarget;

  const targetNow = (): SendTarget => ({
    replyTo: view === "thread" ? threadId : view === "stream" ? streamData.primaryChatId : "",
    ses: view === "draft" ? sesTarget : streamSes || "recent",
    previewSes: view === "draft" ? previewSes : streamSes,
    origin: view === "draft" && draftOrigin.page ? draftOrigin : undefined,
  });

  const prog = (cid: string, tail: string) => (p: number) =>
    setMsgs((m) =>
      m.map((x) => (x.id === cid ? { ...x, progress: p < 1 ? `sending ${Math.round(p * 100)}%` : tail } : x)),
    );

  const begin = (pre: string, patch: Partial<Msg>, tgt: SendTarget): string => {
    const cid = `${pre}${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
    markSentMotion(cid);
    setNavd(true);
    const row: Msg = {
      id: cid,
      cid,
      n: after.current + 0.9,
      at: Date.now() / 1000,
      kind: "human",
      email: state.me,
      pending: true,
      ...(tgt.replyTo ? { thread: tgt.replyTo } : {}),
      ...(tgt.previewSes ? { session: tgt.previewSes } : {}),
      ...(tgt.origin ? { origin: tgt.origin } : {}),
      ...patch,
    };
    setMsgs((m) => [...m, row]);
    if (view === "draft") {
      setThreadId(cid);
      setView("thread");
    }
    stick.current();
    return cid;
  };

  const settle = async (cid: string, r: Response | null, drop = false) => {
    const real = r?.ok ? ((await r.json().catch(() => null)) as Msg | null) : null;
    if (real?.id) {
      for (const f of real.files || []) if (!/^(\/|https?:)/.test(f.url)) f.url = `/${f.url}`;
      if (real.session) setActiveSession(real.session);
      setThreadId((cur) => (cur === cid ? real.id : cur));
      setMsgs((m) =>
        (m.some((x) => x.id === real.id)
          ? m.filter((x) => x.id !== cid)
          : m.map((x) => (x.id === cid ? real : x))
        ).sort((a, b) => a.n - b.n),
      );
      window.dispatchEvent(new Event("room:refresh"));
      return;
    }
    setMsgs((m) =>
      drop ? m.filter((x) => x.id !== cid) : m.map((x) => (x.id === cid ? { ...x, pending: false, failed: true } : x)),
    );
    setError(r ? ((await r.json().catch(() => ({}))) as { error?: string }).error || "That didn't send." : "Offline.");
  };

  const onText = async (text: string) => {
    if (!wName) return;
    const tgt = targetNow();
    const cid = begin("t", { text }, tgt);
    const body = tgt.replyTo
      ? { text, cid, thread: tgt.replyTo }
      : {
          text,
          cid,
          who: { [wName]: "in" as const },
          ...(tgt.ses ? { session: tgt.ses } : {}),
          ...(tgt.origin ? { origin: tgt.origin } : {}),
        };
    await settle(cid, await postChatMessage(body));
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
    const req = tgt.replyTo
      ? { files: list, text, cid, thread: tgt.replyTo }
      : { files: list, text, cid, wolt: wName, session: tgt.ses, origin: tgt.origin };
    await settle(cid, await postChatFiles(req, prog(cid, "saving")), true);
  };

  const onVoiceStart = (seconds: number) => {
    const tgt = targetNow();
    const cid = begin("v", { text: "", audio: "local", seconds }, tgt);
    vTgt.current.set(cid, tgt);
    return cid;
  };

  const onVoiceDone = async (rec: Recording | null, cid?: string) => {
    const tgt = cid ? vTgt.current.get(cid) : undefined;
    if (cid) vTgt.current.delete(cid);
    if (!rec || !cid || !tgt || !wName) return void (cid && setMsgs((m) => m.filter((x) => x.id !== cid)));
    setMsgs((m) =>
      m.map((x) => (x.id === cid ? { ...x, localUrl: URL.createObjectURL(rec.blob), seconds: rec.seconds } : x)),
    );
    const req = tgt.replyTo
      ? { blob: rec.blob, type: rec.type, seconds: rec.seconds, cid, thread: tgt.replyTo }
      : {
          blob: rec.blob,
          type: rec.type,
          seconds: rec.seconds,
          cid,
          wolt: wName,
          session: tgt.ses,
          origin: tgt.origin,
        };
    await settle(cid, await postChatVoice(req, prog(cid, "transcribing")));
  };

  return {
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
    setThreadId,
    activeRoot,
    activeReplies,
    threadSes,
    threadOrigin,
    streamSes,
    setActiveSession,
    streamData,
    onText,
    onFiles,
    onVoiceStart,
    onVoiceDone,
  };
}
