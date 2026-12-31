// Interactive AskUserQuestion card inside a wolt's 1:1 chat bubble.
// Renders all prompts, headers, option labels, and descriptions strictly as plain text (never Markdown).
// Sends option indexes (`picked`) and/or `other` free text via `POST /api/messages` (`question_reply`).
import { useMemo, useRef, useState, type CSSProperties } from "react";
import type { Ctx } from "./Message";
import { tint, voiceInk } from "./Message";
import {
  sendQuestionReply,
  type QuestionAnswerInput,
  type QuestionAnswerStored,
  type QuestionItem,
  type QuestionOption,
  type QuestionPrompt,
  type QuestionReplyPayload,
  type QuestionSendResult,
} from "./question";
import type { Msg } from "./room";
import { Button } from "./ui/Button";
import { Press } from "./ui/Press";

const RECOMMENDED = /\(recommended\)/i;
const MAX_OTHER = 2000;

type IndexedOption = { key: string; index: number; opt: QuestionOption };
type IndexedQuestion = { key: string; index: number; item: QuestionItem; options: IndexedOption[] };

function indexQuestions(code: string, list: QuestionItem[]): IndexedQuestion[] {
  const seenQ = new Map<string, number>();
  const out: IndexedQuestion[] = [];
  let qi = 0;
  for (const item of list) {
    const qCount = (seenQ.get(item.question) || 0) + 1;
    seenQ.set(item.question, qCount);
    const qKey = `${code}:q:${item.question}:${qCount}`;
    const seenO = new Map<string, number>();
    const options: IndexedOption[] = [];
    let oi = 0;
    for (const opt of item.options) {
      const oCount = (seenO.get(opt.label) || 0) + 1;
      seenO.set(opt.label, oCount);
      options.push({ key: `${qKey}:o:${opt.label}:${oCount}`, index: oi, opt });
      oi++;
    }
    out.push({ key: qKey, index: qi, item, options });
    qi++;
  }
  return out;
}

function makeCid() {
  return `q${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
}

function optionStyle(opts: { live: boolean; selected: boolean; recommended: boolean; color: string }): CSSProperties {
  const { live, selected, recommended, color } = opts;
  if (live && selected) {
    return {
      background: tint(color, 0.72),
      borderColor: color,
      color: "var(--color-ink-bubble)",
    };
  }
  if (live && recommended) {
    return {
      background: color,
      borderColor: color,
      color: "white",
    };
  }
  if (live) {
    return {
      background: "var(--color-bubble-glass)",
      borderColor: tint(color, 0.55),
      color: voiceInk(color),
    };
  }
  if (selected) {
    return {
      background: "var(--color-bubble-glass)",
      borderColor: color,
      color: "var(--color-ink-bubble)",
    };
  }
  return {
    background: "transparent",
    borderColor: "var(--color-bubble-line)",
    color: "var(--color-dim)",
  };
}

export function QuestionCard({
  m,
  question,
  ctx,
  color,
}: {
  m: Msg;
  question: QuestionPrompt;
  ctx: Ctx;
  color: string;
}) {
  const thread = m.thread || m.id;
  const items = useMemo(() => indexQuestions(question.code, question.questions), [question.code, question.questions]);
  const isQuickSingle = items.length === 1 && !items[0]?.item.multiSelect;

  const [picked, setPicked] = useState<Record<number, number[]>>({});
  const [useOther, setUseOther] = useState<Record<number, boolean>>({});
  const [otherText, setOtherText] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [localClosed, setLocalClosed] = useState(false);
  const [localSubmitted, setLocalSubmitted] = useState<QuestionAnswerStored[] | null>(null);

  const retryKeyRef = useRef("");
  const retryCidRef = useRef("");
  const inputRefs = useRef<Record<number, HTMLInputElement | null>>({});

  const replyMsg = useMemo(
    () =>
      ctx.all.find(
        (x) =>
          x.kind === "human" &&
          (x.thread || x.id) === thread &&
          x.question_reply?.code === question.code &&
          Array.isArray(x.question_reply.answers),
      ),
    [ctx.all, thread, question.code],
  );

  const storedAnswers: QuestionAnswerStored[] | null = replyMsg?.question_reply?.answers || localSubmitted || null;

  const effectiveState: "open" | "answered" | "closed" =
    storedAnswers || question.state === "answered"
      ? "answered"
      : localClosed || question.state === "closed"
        ? "closed"
        : "open";

  const canAnswer = Boolean(ctx.answerQuestion || ctx.sayIn);
  const live = effectiveState === "open" && canAnswer && !busy;

  async function dispatchAnswers(answers: QuestionAnswerInput[], optimistic: QuestionAnswerStored[]) {
    if (!canAnswer || busy) return;
    const payload: QuestionReplyPayload = { code: question.code, answers };
    const serialized = JSON.stringify(payload);
    if (retryKeyRef.current !== serialized || !retryCidRef.current) {
      retryKeyRef.current = serialized;
      retryCidRef.current = makeCid();
    }
    const cid = retryCidRef.current;
    setBusy(true);
    setError("");
    const deliver =
      ctx.answerQuestion ||
      ((t: string, r: QuestionReplyPayload, c?: string): Promise<QuestionSendResult> => sendQuestionReply(t, r, c));
    const res = await deliver(thread, payload, cid);
    setBusy(false);
    if (res.ok) {
      retryCidRef.current = "";
      setLocalSubmitted(optimistic);
      return;
    }
    if (res.closed) {
      retryCidRef.current = "";
      setLocalClosed(true);
    }
    setError(res.error);
  }

  function toggleOption(q: IndexedQuestion, oi: number) {
    if (!live) return;
    if (isQuickSingle) {
      void dispatchAnswers([{ picked: [oi] }], [{ picked: [oi] }]);
      return;
    }
    if (q.item.multiSelect) {
      setPicked((prev) => {
        const cur = prev[q.index] || [];
        const next = cur.includes(oi) ? cur.filter((x) => x !== oi) : [...cur, oi].sort((a, b) => a - b);
        return { ...prev, [q.index]: next };
      });
      return;
    }
    setPicked((prev) => ({ ...prev, [q.index]: [oi] }));
    setUseOther((prev) => ({ ...prev, [q.index]: false }));
  }

  function toggleOther(q: IndexedQuestion) {
    if (!live) return;
    const nextOpen = !useOther[q.index];
    setUseOther((prev) => ({ ...prev, [q.index]: nextOpen }));
    if (!q.item.multiSelect && nextOpen) {
      setPicked((prev) => ({ ...prev, [q.index]: [] }));
    }
    if (nextOpen) {
      setTimeout(() => inputRefs.current[q.index]?.focus(), 0);
    }
  }

  function submitQuickOther(q: IndexedQuestion) {
    if (!live) return;
    const trimmed = (otherText[q.index] || "").trim().slice(0, MAX_OTHER);
    if (!trimmed) return;
    void dispatchAnswers([{ picked: [], other: trimmed }], [{ picked: [], other: trimmed }]);
  }

  function answerForQuestion(q: IndexedQuestion): QuestionAnswerInput | null {
    const sel = picked[q.index] || [];
    const otherOn = Boolean(useOther[q.index]);
    const trimmed = otherOn ? (otherText[q.index] || "").trim().slice(0, MAX_OTHER) : "";
    if (q.item.multiSelect) {
      if (sel.length === 0 && !trimmed) return null;
      return {
        ...(sel.length > 0 ? { picked: sel } : {}),
        ...(trimmed ? { other: trimmed } : {}),
      };
    }
    if (otherOn) {
      return trimmed ? { picked: [], other: trimmed } : null;
    }
    return sel.length === 1 ? { picked: sel } : null;
  }

  const preparedAnswers = items.map((q) => answerForQuestion(q));
  const readyCount = preparedAnswers.filter((a) => a !== null).length;
  const allReady = readyCount === items.length && items.length > 0;

  function submitForm() {
    if (!live || !allReady) return;
    const answers: QuestionAnswerInput[] = [];
    const optimistic: QuestionAnswerStored[] = [];
    for (const a of preparedAnswers) {
      if (!a) return;
      answers.push(a);
      optimistic.push({ picked: a.picked, other: a.other });
    }
    void dispatchAnswers(answers, optimistic);
  }

  return (
    <div data-tap data-question-card={effectiveState} className="mt-0.5 mb-1 flex flex-col gap-3">
      {items.map((q) => {
        const multi = Boolean(q.item.multiSelect);
        const stored = storedAnswers?.[q.index];
        const chosenIndices = effectiveState === "answered" ? stored?.picked || [] : picked[q.index] || [];
        const storedOther = effectiveState === "answered" ? (stored?.other || "").trim() : "";
        const otherActive = effectiveState === "answered" ? Boolean(storedOther) : Boolean(useOther[q.index]);

        return (
          <fieldset key={q.key} aria-label={q.item.question} className="m-0 p-0 border-0 min-w-0 flex flex-col gap-1.5">
            {(q.item.header || multi) && (
              <div className="flex flex-wrap items-center gap-1.5">
                {q.item.header && (
                  <span className="inline-block px-2 py-0.5 rounded-chip border border-line bg-paper font-mono text-tag font-semibold uppercase tracking-wider text-dim">
                    {q.item.header}
                  </span>
                )}
                {multi && effectiveState === "open" && (
                  <span className="font-mono text-tag text-dim">Select one or more</span>
                )}
              </div>
            )}

            <div className="font-sans font-semibold text-reading leading-snug text-ink whitespace-pre-wrap break-words">
              {q.item.question}
            </div>

            <div className="mt-0.5 flex flex-col gap-1.5">
              {q.options.map(({ key, index: oi, opt }) => {
                const selected = chosenIndices.includes(oi);
                const recommended =
                  isQuickSingle && effectiveState === "open" && !otherActive && RECOMMENDED.test(opt.label);
                const marker =
                  effectiveState !== "open"
                    ? selected
                      ? "✓ "
                      : ""
                    : multi
                      ? selected
                        ? "☑ "
                        : "☐ "
                      : !isQuickSingle
                        ? selected
                          ? "◉ "
                          : "○ "
                        : "";

                return (
                  <Press
                    key={key}
                    data-tap
                    data-option-index={oi}
                    aria-pressed={selected}
                    disabled={!live}
                    onClick={(e) => {
                      e.stopPropagation();
                      toggleOption(q, oi);
                    }}
                    className={`w-full min-h-11 flex items-center justify-between gap-2 px-3 py-2 rounded-bubble-sm border font-mono font-semibold text-body text-left ${live ? "cursor-pointer" : "cursor-default"}`}
                    style={optionStyle({ live, selected, recommended, color })}
                  >
                    <span className="min-w-0 break-words">
                      {marker}
                      {opt.label}
                      {opt.description && (
                        <span
                          className="block mt-0.5 font-sans font-normal text-note leading-snug"
                          style={{
                            opacity: recommended ? 0.92 : 0.78,
                            color: recommended ? "white" : live || selected ? "var(--color-ink-bubble)" : undefined,
                          }}
                        >
                          {opt.description}
                        </span>
                      )}
                    </span>
                  </Press>
                );
              })}

              {effectiveState === "open" && canAnswer && (
                <div className="flex flex-col gap-1.5">
                  <Press
                    data-tap
                    data-other-toggle={q.index}
                    aria-expanded={otherActive}
                    disabled={!live}
                    onClick={(e) => {
                      e.stopPropagation();
                      toggleOther(q);
                    }}
                    className={`w-full min-h-10 flex items-center justify-between gap-2 px-3 py-1.5 rounded-bubble-sm border font-mono font-semibold text-ui text-left ${live ? "cursor-pointer" : "cursor-default"}`}
                    style={optionStyle({ live, selected: otherActive, recommended: false, color })}
                  >
                    <span>
                      {multi ? (otherActive ? "☑ " : "☐ ") : !isQuickSingle ? (otherActive ? "◉ " : "○ ") : ""}
                      Other…
                    </span>
                  </Press>

                  {otherActive && (
                    <div className="flex items-center gap-1.5">
                      <input
                        ref={(el) => {
                          inputRefs.current[q.index] = el;
                        }}
                        type="text"
                        data-tap
                        data-other-input={q.index}
                        maxLength={MAX_OTHER}
                        disabled={!live}
                        aria-label={`Other answer for ${q.item.question}`}
                        placeholder="Type your answer…"
                        value={otherText[q.index] || ""}
                        onClick={(e) => e.stopPropagation()}
                        onChange={(e) => {
                          const val = e.target.value;
                          setOtherText((prev) => ({ ...prev, [q.index]: val }));
                        }}
                        onKeyDown={(e) => {
                          e.stopPropagation();
                          if (e.key === "Enter" && !e.shiftKey) {
                            e.preventDefault();
                            if (isQuickSingle) submitQuickOther(q);
                            else if (allReady) submitForm();
                          }
                        }}
                        className="min-w-0 flex-1 h-10 px-3 rounded-control border border-line bg-surface font-sans text-body text-ink focus:border-acc focus:outline-none disabled:opacity-50"
                      />
                      {isQuickSingle && (
                        <Button
                          tone="main"
                          size="md"
                          data-tap
                          disabled={!live || !(otherText[q.index] || "").trim()}
                          onClick={(e) => {
                            e.stopPropagation();
                            submitQuickOther(q);
                          }}
                        >
                          {busy ? "Sending…" : "Send"}
                        </Button>
                      )}
                    </div>
                  )}
                </div>
              )}

              {effectiveState === "answered" && storedOther && (
                <div
                  data-other-answered={q.index}
                  className="w-full min-h-10 flex items-center px-3 py-2 rounded-bubble-sm border font-mono font-semibold text-body break-words"
                  style={optionStyle({ live: false, selected: true, recommended: false, color })}
                >
                  <span className="min-w-0 break-words">{`✓ Other: ${storedOther}`}</span>
                </div>
              )}
            </div>
          </fieldset>
        );
      })}

      {!isQuickSingle && effectiveState === "open" && canAnswer && (
        <div className="flex items-center justify-end gap-2 pt-0.5">
          <Button
            tone="main"
            size="md"
            data-tap
            data-question-submit
            disabled={!live || !allReady}
            onClick={(e) => {
              e.stopPropagation();
              submitForm();
            }}
          >
            {busy ? "Sending…" : items.length > 1 ? `Send answers (${readyCount}/${items.length})` : "Send answer"}
          </Button>
        </div>
      )}

      {error && effectiveState === "open" && (
        <div role="alert" className="font-mono text-caption text-acc">
          {error}
        </div>
      )}

      {effectiveState === "closed" && (
        <div data-question-closed className="font-mono text-caption text-dim">
          {error || "Answered or closed in the terminal."}
        </div>
      )}

      {effectiveState === "answered" && !storedAnswers && (
        <div className="font-mono text-caption text-dim">Answered.</div>
      )}
    </div>
  );
}
