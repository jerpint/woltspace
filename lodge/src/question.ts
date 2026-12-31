// Structured AskUserQuestion wire types and reply helper over room.ts `send()`.
import { send } from "./room";

export type QuestionOption = { label: string; description?: string };
export type QuestionItem = {
  question: string;
  header?: string;
  options: QuestionOption[];
  multiSelect?: boolean;
};
export type QuestionPrompt = {
  code: string;
  state: "open" | "answered" | "closed";
  questions: QuestionItem[];
};
export type QuestionAnswerInput = { picked?: number[]; other?: string };
export type QuestionReplyPayload = { code: string; answers: QuestionAnswerInput[] };
export type QuestionAnswerStored = { picked?: number[]; other?: string; display?: string };
export type QuestionReplyStored = { code: string; answers: QuestionAnswerStored[] };

export type QuestionSendResult = { ok: true } | { ok: false; closed?: boolean; error: string };

export async function sendQuestionReply(
  thread: string,
  question_reply: QuestionReplyPayload,
  cid = `q${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`,
): Promise<QuestionSendResult> {
  const r = await send("/api/messages", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ thread, cid, question_reply }),
  });
  if (!r) return { ok: false, error: "Can't reach the room." };
  if (!r.ok) {
    const body = (await r.json().catch(() => ({}))) as { error?: string };
    return {
      ok: false,
      closed: r.status === 409,
      error: body.error || (r.status === 409 ? "That question is no longer open." : "That didn't send."),
    };
  }
  if (typeof window !== "undefined") window.dispatchEvent(new Event("room:refresh"));
  return { ok: true };
}
