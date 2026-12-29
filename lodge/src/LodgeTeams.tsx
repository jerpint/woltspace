// A lodge phone: the lodge's teams, in a sheet opened from the Wolts screen. The list of teams, a team's room (posts,
// replies, and the choice of who a post wakes), and its settings (name, lead, members). The lodge's own server
// answers these calls and decides who may: a room or a change it refuses is said so here, never worked around.
import { useCallback, useEffect, useState } from "react";
import { ChevronLeft, Plus, X } from "lucide-react";
import { Section, Row } from "./ui/parts";
import { Button, IconButton, LinkButton } from "./ui/Button";
import { Pill } from "./ui/Pill";
import { Tabs } from "./ui/Tabs";
import { Face } from "./ui/Face";
import { Grabber, Sheet } from "./ui/Sheet";
import { woltFace } from "./Message";
import type { Wolt } from "./room";
import { field, Members, note, OWNER_ONLY, TeamRoom, type Faces } from "./TeamRoom";
import { fetchTeams, fetchTeamSettings, saveTeam, type Team, type TeamSettings } from "./tend";

// every letter of what was typed, in order, somewhere in the name: "sft" finds softie
const fuzzy = (typed: string, name: string) => {
  let at = 0;
  const n = name.toLowerCase();
  for (const c of typed.toLowerCase().replace(/\s+/g, "")) {
    at = n.indexOf(c, at) + 1;
    if (!at) return false;
  }
  return true;
};

// a team's name, lead and members; with no `id`, a new team
function TeamForm({
  id,
  face,
  known,
  onSaved,
  onOwnerOnly,
}: {
  id?: number;
  face: Faces;
  known: string[]; // every wolt of the lodge, to say how many a team can't name yet
  onSaved: (team: NonNullable<TeamSettings["team"]>, made: boolean) => void;
  onOwnerOnly: () => void;
}) {
  const [data, setData] = useState<TeamSettings | null | false>(null);
  const [name, setName] = useState("");
  const [lead, setLead] = useState(0);
  const [members, setMembers] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState("");
  const [find, setFind] = useState("");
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
  const rest = data.options.filter((o) => !on.includes(o.mailbox_id));
  const found = rest.filter((o) => fuzzy(find, o.wolt));
  const without = known.filter((w) => !data.options.some((o) => o.wolt === w)).length;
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
      <Section title="On the team" aside={on.length ? `${on.length} · tap Lead to choose the lead` : undefined}>
        {id && !lead && <p className="mb-2 text-label text-waiting-ink">No active team lead. Choose a lead to save.</p>}
        {on.length === 0 && <p className={note}>Nobody yet. Add wolts from the list below; the first one leads.</p>}
        {data.options
          .filter((o) => on.includes(o.mailbox_id))
          .sort((x, y) => on.indexOf(x.mailbox_id) - on.indexOf(y.mailbox_id))
          .map((o) => (
            <Row
              key={o.mailbox_id}
              lead={<Face src={face(o.wolt)} size="sm" />}
              title={o.wolt}
              aside={
                <span className="flex items-center gap-1.5">
                  <Pill
                    on={lead === o.mailbox_id}
                    disabled={busy}
                    title={lead === o.mailbox_id ? "The team's lead" : `Make ${o.wolt} the lead`}
                    onClick={() => setLead(o.mailbox_id)}
                  >
                    Lead
                  </Pill>
                  <IconButton
                    press="none"
                    size="sm"
                    label={`Remove ${o.wolt}`}
                    disabled={busy}
                    icon={<X size={15} />}
                    onClick={() => toggle(o.mailbox_id)}
                  />
                </span>
              }
            />
          ))}
      </Section>
      <Section title="Add wolts" aside={`${rest.length} to pick from`}>
        {data.options.length > 6 && (
          <input
            type="search"
            aria-label="Find a wolt"
            placeholder="Find a wolt…"
            value={find}
            onChange={(e) => setFind(e.target.value)}
            className={`${field} block w-full h-9 mb-1`}
          />
        )}
        {data.options.length === 0 && <p className={note}>No wolt in this lodge has an inbox yet.</p>}
        {rest.length > 0 && found.length === 0 && <p className={note}>No wolt matches "{find.trim()}".</p>}
        {found.map((o) => (
          <Row
            key={o.mailbox_id}
            lead={<Face src={face(o.wolt)} size="sm" />}
            title={o.wolt}
            aside={<Plus size={16} className="text-acc" />}
            onClick={busy ? undefined : () => toggle(o.mailbox_id)}
          />
        ))}
        {without > 0 && (
          <p className={`mt-2 ${note}`}>
            {without} more {without === 1 ? "wolt has" : "wolts have"} no inbox yet, so a team can't name{" "}
            {without === 1 ? "it" : "them"}. A wolt gets its inbox when it starts a session.
          </p>
        )}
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
  const names = wolts.map((w) => w.wolt);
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
            known={names}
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
                  known={names}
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
