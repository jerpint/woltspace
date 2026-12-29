// Pi extension: deliver a body-free inbox hint into this session as a custom message that starts a turn.
// The attempt directory comes from the launch (WOLTSPACE_NATIVE_DIR). The hint is one file the platform
// writes atomically; claiming it is one rename, so a hint is sent at most once. Never reads mail.
import fs from "node:fs";
import http from "node:http";
import path from "node:path";

const dir = process.env.WOLTSPACE_NATIVE_DIR;
const attempt = process.env.WOLTSPACE_NATIVE_ATTEMPT;

function writeReady() {
  if (fs.existsSync(path.join(dir, "retired"))) return;
  const tmp = path.join(dir, `.ready.json.${process.pid}.tmp`);
  fs.writeFileSync(tmp, JSON.stringify({ kind: "pi-extension", attempt, pid: process.pid }), { mode: 0o600 });
  fs.renameSync(tmp, path.join(dir, "ready.json"));
  announceReady();
}

// One bounded, reader-authenticated call so mail that waited gets its hint; a failure is ignored.
function announceReady() {
  const token = process.env.WOLTSPACE_INBOX_TOKEN;
  const session = process.env.WOLTSPACE_WOLT_SESSION;
  if (!token || !session) return;
  const api = process.env.WOLTSPACE_API || "http://localhost:7777";
  fetch(`${api}/inbox/ready`, {
    method: "POST", signal: AbortSignal.timeout(2000), redirect: "error", // the token never follows one
    headers: { "Content-Type": "application/json", "X-Woltspace-Inbox-Token": token },
    body: JSON.stringify({ session, attempt }),
  }).catch(() => {});
}

// The chat mirror (chat_mirror.py): what the owner types here, and the run's last words, go to the Lodge page's
// connector in the shape Claude's hook sends, over its owner-only socket. Only while the lodge has the mirror
// on; a lodge that is down, or anything else that fails, is ignored.
const wolts = dir ? path.resolve(dir, "..", "..", "..") : "";

function mirrorOn() {
  try {
    return JSON.parse(fs.readFileSync(path.join(wolts, "woltspace.json"), "utf8")).chat_mirror?.enabled === true;
  } catch {
    return false;
  }
}

function report(event, field, text) {
  const session = process.env.WOLTSPACE_WOLT_SESSION;
  if (!session || !mirrorOn()) return;
  try {
    const body = JSON.stringify({ session, hook_event_name: event, [field]: text });
    const request = http.request({
      socketPath: path.join(wolts, ".space", "run", "connectors", "phone.page.sock"), path: "/hook/mirror",
      method: "POST", timeout: 5000,
      headers: { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(body) },
    });
    request.on("error", () => {});
    request.on("timeout", () => request.destroy());
    request.on("response", (answer) => answer.resume());
    request.end(body);
  } catch {}
}

function lastWords(messages) {
  for (const message of [...(messages || [])].reverse()) {
    if (message?.role !== "assistant") continue;
    const content = message.content;
    const text = (typeof content === "string" ? content
      : (content || []).filter((part) => part?.type === "text").map((part) => part.text || "").join("")).trim();
    if (text) return text;
  }
  return "";
}

function mirror(pi) {
  let last = "";
  // "extension" is a message another extension sent, not the owner's typing.
  pi.on("input", (event) => {
    const text = String(event?.text || "").trim();
    if (text && event?.source !== "extension") report("UserPromptSubmit", "prompt", text);
  });
  pi.on("agent_start", () => { last = ""; });
  pi.on("agent_end", (event) => { last = lastWords(event?.messages) || last; });
  // agent_end may be followed by a retry or a queued message; settled is the run's real end.
  pi.on("agent_settled", () => {
    report("Stop", "last_assistant_message", last);
    last = "";
  });
}

export default function (pi) {
  if (!dir || !attempt) return;
  mirror(pi);
  let timer;
  pi.on("session_start", () => {
    writeReady();
    timer = setInterval(() => {
      const claimed = path.join(dir, `.claimed.${process.pid}`);
      try {
        fs.renameSync(path.join(dir, "hint"), claimed);
      } catch {
        return;
      }
      const text = fs.readFileSync(claimed, "utf8").trim();
      fs.unlinkSync(claimed);
      pi.sendMessage({ customType: "inbox-hint", content: text, display: true }, { triggerTurn: true });
    }, 200);
  });
  pi.on("session_shutdown", () => clearInterval(timer));
}
