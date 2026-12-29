// A team's room (LodgeTeams.tsx opens it): its posts and replies, a new post with the choice of who it wakes, and
// who is on the team. The lodge's own server answers; what it refuses is said here, never worked around.
import { useCallback, useEffect, useState } from "react";
import { RotateCw } from "lucide-react";
import { Section, Row } from "./ui/parts";
import { Button, IconButton, LinkButton } from "./ui/Button";
import { Pill } from "./ui/Pill";
import { Face } from "./ui/Face";
import {
  fetchTeamRoom,
  postToTeam,
  type Team,
  type TeamMember,
  type TeamMode,
  type TeamPost,
  type TeamPostBody,
  type TeamRoom as RoomData,
} from "./tend";

export const field =
  "min-w-0 px-3 rounded-field border border-line bg-surface text-note text-ink outline-none focus:border-acc";
export const note = "text-label text-dim";
const MODES: [TeamMode, string][] = [
  ["quiet", "Quiet"],
  ["lead", "Wake lead"],
  ["selected", "Selected"],
  ["team", "Whole team"],
];
export const OWNER_ONLY = "Rooms and team settings open only for the lodge's owner, at the owner's address.";

export type Faces = (wolt: string) => string;
export function Members({ members, face }: { members: TeamMember[]; face: Faces }) {
  if (!members.length) return <p className={note}>No active members.</p>;
  return (
    <>
      {members.map((m) => (
        <Row
          key={m.wolt}
          lead={<Face src={face(m.wolt)} size="sm" />}
          title={m.wolt}
          aside={m.role === "lead" ? "Lead" : "Member"}
        />
      ))}
    </>
  );
}

// who got a post, in the room's own words
const receipt = (p: TeamPost) => {
  if (p.mode === "quiet") return "Posted quietly";
  const to = p.mode === "lead" ? "Report to team lead · " : "",
    got = p.received || [];
  if (p.queued && got.length === p.queued) return `${to}Received by ${got.join(", ")}`;
  return `${to}Queued for ${p.queued} ${p.queued === 1 ? "member" : "members"}${got.length ? ` · Received by ${got.join(", ")}` : ""}`;
};

// A post whose answer never came is kept here, by team, with its own id: sending it again can only ever be the same
// post. It outlives the sheet, so closing and opening does not turn one message into two.
const unsure = new Map<number, TeamPostBody>();
const newId = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");

export function TeamRoom({ team, face, onOwnerOnly }: { team: Team; face: Faces; onOwnerOnly: () => void }) {
  const id = team.team_id;
  const [room, setRoom] = useState<RoomData | null | false>(null);
  const [text, setText] = useState(() => unsure.get(id)?.text || "");
  const [mode, setMode] = useState<TeamMode>(() => unsure.get(id)?.mode || "lead");
  const [picked, setPicked] = useState<number[]>(() => unsure.get(id)?.selected || []);
  const [replyTo, setReplyTo] = useState<number | null>(() => unsure.get(id)?.parent_id ?? null);
  const [pending, setPending] = useState<TeamPostBody | null>(() => unsure.get(id) || null);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState(() =>
    unsure.has(id) ? "Post status unknown. Retry the same post to confirm." : "",
  );
  const load = useCallback(async () => {
    const got = await fetchTeamRoom(id);
    if (got.ok) return setRoom(got.data);
    if (got.status === 401 || got.status === 403) return onOwnerOnly();
    setRoom(false);
  }, [id, onOwnerOnly]);
  useEffect(() => {
    load();
  }, [load]);
  if (room === null) return <p className={`mt-4 ${note}`}>…</p>;
  if (room === false)
    return (
      <div className="mt-4">
        <p className={note}>Couldn't open this room. Rooms need the lodge's inbox to be on.</p>
        <Button size="sm" tone="plain" className="mt-2" onClick={load}>
          Retry
        </Button>
      </div>
    );
  const { posts, members } = room;
  const lead = members.find((m) => m.role === "lead");
  const chosen = members.filter((m) => picked.includes(m.mailbox_id));
  const locked = busy || !!pending;
  const audience = {
    quiet: "Room history only · no wakes",
    lead: lead ? `Goes to the active lead · ${lead.wolt}` : "No active team lead",
    selected: chosen.length ? `Selected · ${chosen.map((m) => m.wolt).join(", ")}` : "Choose who receives inbox mail.",
    team: "Goes to the active members at send time.",
  }[mode];
  const can =
    mode === "quiet" ||
    (mode === "lead" && !!lead) ||
    (mode === "selected" && chosen.length > 0) ||
    (mode === "team" && members.length > 0);
  const forget = () => {
    unsure.delete(id);
    setPending(null);
  };
  const send = async () => {
    const retrying = !!pending;
    const body: TeamPostBody = pending || {
      team_id: id,
      submission_id: newId(),
      text,
      mode,
      parent_id: replyTo,
      selected: mode === "selected" ? picked : [],
    };
    unsure.set(id, body);
    setPending(body);
    setBusy(true);
    setSaid("");
    const got = await postToTeam(body);
    setBusy(false);
    if (got.ok) {
      forget();
      const post = got.data.post;
      setRoom((r) => (r && !r.posts.some((p) => p.id === post.id) ? { ...r, posts: [...r.posts, post] } : r));
      setText("");
      setReplyTo(null);
      setMode("lead");
      setPicked([]);
      return setSaid(receipt(post));
    }
    if (got.status === 401 || got.status === 403) return onOwnerOnly();
    // refused for sure, so the draft unlocks; any other answer leaves the post's fate open and it stays locked
    const cap = got.status === 409 && got.detail.reason === "too_many_members";
    if (cap || (!retrying && [404, 409, 422].includes(got.status))) {
      forget();
      return setSaid(
        cap
          ? `Post refused: it would wake more than ${got.detail.limit} wolts. Pick fewer members.`
          : "Post refused. Check the team and your message before sending again.",
      );
    }
    setSaid("Post status unknown. Retry the same post to confirm.");
  };
  const kids = (parent: number | null) => posts.filter((p) => (p.parent_id ?? null) === parent);
  const known = new Set(posts.map((p) => p.id));
  const tops = posts.filter((p) => p.parent_id == null || !known.has(p.parent_id));
  const show = (p: TeamPost, depth: number) => (
    <li key={p.id} className={depth ? "ml-4 pl-3 border-l border-line" : ""}>
      <article className="py-2">
        <div className="flex items-center gap-2">
          <Face src={face(p.author)} size="xs" />
          <b className="flex-1 min-w-0 truncate font-mono text-note">{p.author}</b>
          <time
            className="flex-none font-mono text-label text-dim"
            dateTime={new Date(p.created_at * 1000).toISOString()}
          >
            {new Date(p.created_at * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}
          </time>
        </div>
        <p className="m-0 mt-1 text-note text-ink whitespace-pre-wrap [overflow-wrap:anywhere]">{p.text}</p>
        <div className="mt-1 flex items-baseline gap-2 font-mono text-label text-dim">
          <span className="flex-1 min-w-0">
            {receipt(p)} · {p.source}
          </span>
          <LinkButton
            disabled={locked}
            onClick={() => {
              setReplyTo(p.id);
              document.getElementById(`team-post-${id}`)?.focus();
            }}
          >
            Reply
          </LinkButton>
        </div>
      </article>
      {depth < 6 && kids(p.id).length > 0 && (
        <ol className="m-0 p-0 list-none">{kids(p.id).map((k) => show(k, depth + 1))}</ol>
      )}
    </li>
  );
  const parent = posts.find((p) => p.id === replyTo);
  return (
    <>
      <Section
        title="Room"
        aside={<IconButton press="none" size="sm" label="Refresh" icon={<RotateCw size={15} />} onClick={load} />}
      >
        {posts.length === 0 && <p className={note}>Start the first conversation.</p>}
        <ol aria-label="Room posts" className="m-0 p-0 list-none">
          {tops.map((p) => show(p, 0))}
        </ol>
      </Section>
      <Section title={replyTo === null ? "New post" : `Reply to ${parent ? parent.author : "an earlier post"}`}>
        {replyTo !== null && !locked && (
          <LinkButton className="mb-1" onClick={() => setReplyTo(null)}>
            Cancel reply
          </LinkButton>
        )}
        <textarea
          id={`team-post-${id}`}
          aria-label={`Message ${team.name}`}
          placeholder={`Message ${team.name}…`}
          rows={3}
          readOnly={locked}
          value={pending ? pending.text : text}
          onChange={(e) => setText(e.target.value)}
          className={`${field} block w-full py-2 resize-none`}
        />
        <fieldset className="m-0 p-0 border-0 mt-2 flex flex-wrap gap-1.5">
          <legend className="sr-only">Who is woken</legend>
          {MODES.map(([k, label]) => (
            <Pill key={k} size="lg" on={mode === k} disabled={locked} onClick={() => setMode(k)}>
              {label}
            </Pill>
          ))}
        </fieldset>
        {mode === "selected" && (
          <fieldset className="m-0 p-0 border-0 mt-2 flex flex-wrap gap-1.5">
            <legend className="sr-only">Choose members</legend>
            {members.map((m) => (
              <Pill
                key={m.mailbox_id}
                on={picked.includes(m.mailbox_id)}
                disabled={locked}
                onClick={() =>
                  setPicked((had) =>
                    had.includes(m.mailbox_id) ? had.filter((x) => x !== m.mailbox_id) : [...had, m.mailbox_id],
                  )
                }
              >
                {m.wolt}
              </Pill>
            ))}
          </fieldset>
        )}
        <p className={`mt-2 ${note}`}>{audience}</p>
        <div className="mt-2 flex items-center gap-3">
          <Button tone="main" size="sm" disabled={busy || (!pending && (!text.trim() || !can))} onClick={send}>
            {busy ? "Sending…" : pending ? "Retry same post" : "Send"}
          </Button>
          {pending && !busy && (
            <LinkButton
              onClick={() => {
                forget();
                setText("");
                setReplyTo(null);
                setSaid("");
              }}
            >
              Start a separate message
            </LinkButton>
          )}
        </div>
        <p role="status" className={`mt-2 ${note}`}>
          {said}
        </p>
      </Section>
      <Section title="Members" aside={String(members.length)}>
        <Members members={members} face={face} />
      </Section>
    </>
  );
}
