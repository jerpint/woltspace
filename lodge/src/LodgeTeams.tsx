// A lodge phone: the lodge's teams, in a sheet opened from the Wolts screen. The list of teams, a team's room (posts,
// replies, and the choice of who a post wakes), and its settings (name, lead, members). The lodge's own server
// answers these calls and decides who may: a room or a change it refuses is said so here, never worked around.
import { useCallback, useEffect, useState } from "react";
import { Check, ChevronLeft, Plus, X } from "lucide-react";
import { Section, Row } from "./ui/parts";
import { Button, IconButton, LinkButton } from "./ui/Button";
import { Pill } from "./ui/Pill";
import { Press } from "./ui/Press";
import { Tabs } from "./ui/Tabs";
import { Face } from "./ui/Face";
import { Grabber, Sheet } from "./ui/Sheet";
import { woltFace } from "./Message";
import type { Wolt } from "./room";
import { field, Members, note, OWNER_ONLY, TeamRoom, type Faces } from "./TeamRoom";
import { fetchTeams, fetchTeamSettings, saveTeam, type Team, type TeamSettings } from "./tend";

// a team's name, lead and members; with no `id`, a new team
function TeamForm({
  id,
  face,
  onSaved,
  onOwnerOnly,
}: {
  id?: number;
  face: Faces;
  onSaved: (team: NonNullable<TeamSettings["team"]>, made: boolean) => void;
  onOwnerOnly: () => void;
}) {
  const [data, setData] = useState<TeamSettings | null | false>(null);
  const [name, setName] = useState("");
  const [lead, setLead] = useState(0);
  const [members, setMembers] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState("");
  const fill = useCallback((d: TeamSettings) => {
    setData(d);
    setName(d.team?.name || "");
    setLead(d.team?.lead || 0);
    setMembers(d.team?.members.map((m) => m.mailbox_id) || []);
  }, []);
  const load = useCallback(async () => {
    const got = await fetchTeamSettings(id);
    if (got.ok) return fill(got.data);
    if (got.status === 401 || got.status === 403) return onOwnerOnly();
    setData(false);
  }, [id, fill, onOwnerOnly]);
  useEffect(() => {
    load();
  }, [load]);
  if (data === null) return <p className={`mt-4 ${note}`}>…</p>;
  if (data === false)
    return (
      <div className="mt-4">
        <p className={note}>Couldn't load the team's settings.</p>
        <Button size="sm" tone="plain" className="mt-2" onClick={load}>
          Retry
        </Button>
      </div>
    );
  // one list: a tap adds or removes a wolt. The first one added leads; when the lead leaves, the next member does.
  const on = [...new Set([...(lead ? [lead] : []), ...members])];
  const toggle = (mailbox: number) => {
    const next = on.includes(mailbox) ? on.filter((x) => x !== mailbox) : [...on, mailbox];
    setMembers(next);
    if (!next.includes(lead)) setLead(next[0] || 0);
  };
  const save = async () => {
    setBusy(true);
    setSaid("");
    const got = await saveTeam({
      ...(id ? { team_id: id } : {}),
      name: name.trim(),
      lead,
      members: on,
    });
    setBusy(false);
    if (got.ok && got.data.team) {
      fill(got.data);
      setSaid("Saved.");
      return onSaved(got.data.team, !id);
    }
    if (!got.ok && (got.status === 401 || got.status === 403)) return onOwnerOnly();
    setSaid(
      !got.ok && [404, 409, 422].includes(got.status)
        ? "Change refused. Check the name, the lead and the members."
        : "Not sure that saved. Reload before trying again.",
    );
  };
  return (
    <>
      <Section title="Team name">
        <input
          aria-label="Team name"
          value={name}
          maxLength={80}
          disabled={busy}
          onChange={(e) => setName(e.target.value)}
          className={`${field} block w-full h-9`}
        />
      </Section>
      <Section
        title="Members"
        aside={
          on.length
            ? `${on.length} · lead ${data.options.find((o) => o.mailbox_id === lead)?.wolt || "not chosen"}`
            : "tap to add"
        }
      >
        {id && !lead && <p className="mb-2 text-label text-waiting-ink">No active team lead. Choose a lead to save.</p>}
        {data.options.length === 0 && <p className={note}>No wolt in this lodge has an open inbox yet.</p>}
        {data.options.map((o) => {
          const member = on.includes(o.mailbox_id);
          return (
            <div key={o.mailbox_id} className="flex items-center gap-2 border-t first:border-t-0 border-line">
              <Press
                press="none"
                aria-pressed={member}
                disabled={busy}
                onClick={() => toggle(o.mailbox_id)}
                className="flex-1 min-w-0 flex items-center gap-2.5 py-2 border-0 bg-transparent text-left cursor-pointer active:opacity-60 disabled:opacity-50"
              >
                <Face src={face(o.wolt)} size="sm" className={member ? "" : "opacity-50"} />
                <span
                  className={`flex-1 min-w-0 truncate font-mono text-ui-lg font-semibold ${member ? "text-ink" : "text-dim"}`}
                >
                  {o.wolt}
                </span>
                {member && <Check size={16} className="flex-none text-acc" />}
              </Press>
              {member && (
                <Pill
                  on={lead === o.mailbox_id}
                  disabled={busy}
                  title={lead === o.mailbox_id ? "The team's lead" : `Make ${o.wolt} the lead`}
                  onClick={() => setLead(o.mailbox_id)}
                >
                  Lead
                </Pill>
              )}
            </div>
          );
        })}
      </Section>
      <div className="mt-4 flex items-center gap-3">
        <Button tone="main" size="sm" disabled={busy || !name.trim() || !lead} onClick={save}>
          {busy ? "Saving…" : id ? "Save team" : "Create team"}
        </Button>
        <span role="status" className={note}>
          {said}
        </span>
      </div>
    </>
  );
}

type At = { team: Team; tab: "room" | "settings" } | "new" | null;

export function LodgeTeamsBody({ wolts, onTitle }: { wolts: Wolt[]; onTitle?: (title: string) => void }) {
  const [teams, setTeams] = useState<Team[] | null | "off" | "owner" | "down">(null);
  const [at, setAt] = useState<At>(null);
  const [ownerOnly, setOwnerOnly] = useState(false); // the lodge refused a room or settings: only the roster shows
  const face: Faces = (wolt) => woltFace(wolt, wolts.find((w) => w.wolt === wolt)?.creature);
  const load = useCallback(async () => {
    const got = await fetchTeams();
    if (got.ok) return setTeams(got.data.teams);
    setTeams(got.status === 404 ? "off" : got.status === 401 || got.status === 403 ? "owner" : "down");
  }, []);
  useEffect(() => {
    load();
  }, [load]);
  useEffect(() => {
    onTitle?.(at === "new" ? "NEW TEAM" : at ? at.team.name.toUpperCase() : "TEAMS");
  }, [at, onTitle]);
  const refused = useCallback(() => setOwnerOnly(true), []);
  if (teams === null) return <p className={`px-4 mt-4 ${note}`}>…</p>;
  if (teams === "off")
    return (
      <p className="px-4 mt-4 text-small text-dim">
        Teams are off in this lodge. Ask a wolt to set up a team: it switches them on and makes the first one with you.
      </p>
    );
  if (teams === "owner") return <p className="px-4 mt-4 text-small text-dim">{OWNER_ONLY}</p>;
  if (teams === "down")
    return (
      <div className="px-4 mt-4">
        <p className="text-small text-dim">Couldn't load the lodge's teams.</p>
        <Button size="sm" tone="plain" className="mt-2" onClick={load}>
          Retry
        </Button>
      </div>
    );
  const back = (
    <LinkButton
      className="mt-3 inline-flex items-center gap-1"
      onClick={() => {
        setAt(null);
        load();
      }}
    >
      <ChevronLeft size={14} /> All teams
    </LinkButton>
  );
  if (at === "new")
    return (
      <div className="px-4 pb-6">
        {back}
        {ownerOnly ? (
          <p className={`mt-4 ${note}`}>{OWNER_ONLY}</p>
        ) : (
          <TeamForm
            face={face}
            onOwnerOnly={refused}
            onSaved={(t) => {
              load();
              setAt({ team: { team_id: t.team_id, name: t.name, lead: null }, tab: "room" });
            }}
          />
        )}
      </div>
    );
  if (at) {
    const team = teams.find((t) => t.team_id === at.team.team_id) || at.team;
    return (
      <div className="px-4 pb-6">
        {back}
        {ownerOnly ? (
          <>
            <p className={`mt-4 ${note}`}>{OWNER_ONLY}</p>
            <Section title="Members">
              <Members members={team.members || []} face={face} />
            </Section>
          </>
        ) : (
          <>
            <Tabs
              className="mt-3"
              label="Team views"
              id="team"
              at={at.tab}
              onPick={(tab) => setAt({ team, tab: tab as "room" | "settings" })}
              items={[
                { key: "room", label: "Room" },
                { key: "settings", label: "Team settings" },
              ]}
            />
            <div id="team-panel" role="tabpanel">
              {at.tab === "room" ? (
                <TeamRoom key={team.team_id} team={team} face={face} onOwnerOnly={refused} />
              ) : (
                <TeamForm
                  key={team.team_id}
                  id={team.team_id}
                  face={face}
                  onOwnerOnly={refused}
                  onSaved={(t) => {
                    load();
                    setAt({ team: { ...team, name: t.name }, tab: "settings" });
                  }}
                />
              )}
            </div>
          </>
        )}
      </div>
    );
  }
  return (
    <div className="px-4 pb-6">
      <Section
        title="Lodge teams"
        aside={
          <Button size="sm" tone="plain" icon={<Plus size={14} />} onClick={() => setAt("new")}>
            New team
          </Button>
        }
      >
        {teams.length === 0 && (
          <p className={note}>No teams in this lodge yet. A team is a few wolts with a lead and a room of their own.</p>
        )}
        {teams.map((t) => (
          <Row
            key={t.team_id}
            title={t.name}
            line={
              (t.members || []).length
                ? (t.members || []).map((m) => (m.role === "lead" ? `${m.wolt} (lead)` : m.wolt)).join(" · ")
                : t.lead
                  ? `Lead · ${t.lead}`
                  : "No active team lead"
            }
            aside={t.members ? String(t.members.length) : undefined}
            onClick={() => setAt({ team: t, tab: "room" })}
          />
        ))}
      </Section>
    </div>
  );
}

export function LodgeTeams({ onClose, wolts }: { onClose: () => void; wolts: Wolt[] }) {
  const [title, setTitle] = useState("TEAMS");
  return (
    <Sheet
      label="Teams"
      onClose={onClose}
      z="var(--z-index-sheet)"
      size="tall"
      head={(bye) => (
        <div className="flex-none px-4 pt-2 pb-2 border-b border-line">
          <Grabber />
          <div className="flex items-center gap-2">
            <b className="flex-1 min-w-0 truncate font-mono text-ui text-dim tracking-wide">{title}</b>
            <IconButton press="none" label="Close" size="md" icon={<X size={18} />} onClick={bye} />
          </div>
        </div>
      )}
    >
      {() => <LodgeTeamsBody wolts={wolts} onTitle={setTitle} />}
    </Sheet>
  );
}
