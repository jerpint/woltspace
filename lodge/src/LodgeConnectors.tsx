// A lodge phone, in the lodge's Settings: its address and the connectors it runs (the chat apps, and any other).
// Each one's state, a restart, and for the ones with a setup skill, a wolt to walk you through it. Calls: tend.ts.
import { useCallback, useEffect, useState } from "react";
import { Section, Dot, Row } from "./ui/parts";
import { Button } from "./ui/Button";
import type { Wolt } from "./room";
import { fetchLodgeConnectors, restartLodgeConnector, type LodgeConnector, type LodgeConnectorsData } from "./tend";

// the connectors a wolt can set up with you, and the skill it uses
const SETUP: Record<string, { name: string; skill: string }> = {
  cloudflare: { name: "Cloudflare", skill: "woltspace-cloudflare" },
  telegram: { name: "Telegram", skill: "woltspace-setup-telegram" },
  slack: { name: "Slack", skill: "woltspace-setup-slack" },
  whatsapp: { name: "WhatsApp", skill: "woltspace-setup-whatsapp" },
};
const OWN = "phone"; // the connector this page talks through
const ALWAYS = ["telegram", "slack"]; // offered even before the lodge runs them
const HELPERS = new Set(["raccoon", "beaver", "otter", "rodent"]);

const title = (name: string) => SETUP[name]?.name || (name === OWN ? "Lodge app" : name);
const running = (c?: LodgeConnector) => c?.state === "running";

export function LodgeConnectors({ wolts, onAsk }: { wolts?: Wolt[]; onAsk?: (wolt: string, text: string) => void }) {
  const [data, setData] = useState<LodgeConnectorsData | null | false>(null);
  const [busy, setBusy] = useState("");
  const [note, setNote] = useState("");
  const load = useCallback(() => fetchLodgeConnectors().then((d) => setData(d ?? false)), []);
  useEffect(() => {
    load();
  }, [load]);
  const helper = wolts?.find((w) => HELPERS.has(w.creature))?.wolt;
  const setUp = (key: string, fix: boolean) =>
    onAsk && helper ? (
      <Button
        size="sm"
        tone="plain"
        onClick={() =>
          onAsk(
            helper,
            `Help me ${fix ? "check" : "set up"} ${SETUP[key].name} for this lodge. Use your ${SETUP[key].skill} skill and guide me through it.`,
          )
        }
      >
        {fix ? "Fix with a wolt" : "Set up with a wolt"}
      </Button>
    ) : null;
  async function restart(name: string) {
    setBusy(name);
    setNote("");
    const r = await restartLodgeConnector(name);
    // the app's own connector cannot answer for its own restart: it is back a moment later, and the list says how
    if (name === OWN) await new Promise((done) => setTimeout(done, 4000));
    else if ("error" in r) {
      setNote(r.error);
      return setBusy("");
    }
    await load();
    setNote(`${title(name)} restarted.`);
    setBusy("");
  }
  if (data === null) return <Section title="Connectors">…</Section>;
  if (data === false)
    return (
      <Section title="Connectors">
        <p className="text-label text-dim">Can't reach the lodge's connectors right now.</p>
      </Section>
    );
  const by = new Map(data.connectors.map((c) => [c.name, c]));
  // a chat app the lodge knows but has switched off still gets its line, with the wolt that can set it up
  const names = [
    ...new Set([...ALWAYS, ...data.connectors.filter((c) => c.enabled || SETUP[c.name]).map((c) => c.name)]),
  ];
  const reach = data.address.mode !== "off";
  return (
    <Section title="Connectors" aside="how the lodge is reached">
      <p role="status" className="min-h-4 text-label text-dim">
        {note}
      </p>
      <Row
        lead={<Dot state={reach ? "awake" : "off"} />}
        title="Cloudflare"
        line={
          data.address.mode === "named"
            ? `${data.address.url} · permanent address`
            : data.address.mode === "quick"
              ? `${data.address.url} · temporary address`
              : "No lodge address yet"
        }
        aside={setUp("cloudflare", reach)}
      />
      {names.map((name) => {
        const c = by.get(name),
          on = running(c);
        return (
          <Row
            key={name}
            lead={<Dot state={on ? "awake" : "off"} />}
            title={title(name)}
            line={c?.error || (on ? "Running" : c?.enabled ? c.state || "Not running" : "Not connected yet")}
            aside={
              <span className="flex items-center gap-1.5">
                {SETUP[name] && setUp(name, on)}
                {c?.enabled && (
                  <Button size="sm" tone="plain" disabled={!!busy} onClick={() => restart(name)}>
                    {busy === name ? "Restarting…" : "Restart"}
                  </Button>
                )}
              </span>
            }
          />
        );
      })}
    </Section>
  );
}
