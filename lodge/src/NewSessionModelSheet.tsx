// New session modal for starting a fresh 1:1 chat with an optional engine/model override.
// Mid-chat model switching is intentionally not supported: changing engine or model always starts a new chat.
import { Plus, X } from "lucide-react";
import { useEffect, useState } from "react";
import type { Wolt } from "./room";
import { newSessionChat } from "./sessionsApi";
import { shortSessionTag } from "./sessionsListModel";
import { fetchHarnesses, type Harness } from "./tend";
import { Button, IconButton } from "./ui/Button";
import { Pill } from "./ui/Pill";
import { EngineIcon } from "./ui/EngineIcon";
import { Grabber, Sheet } from "./ui/Sheet";

const TIERS = ["raccoon", "beaver", "otter"] as const;

export function NewSessionModelSheet({
  wolt,
  woltObj,
  fromThread,
  fromSession,
  onCreated,
  onClose,
}: {
  wolt: string;
  woltObj?: Wolt;
  fromThread?: string;
  fromSession?: string;
  onCreated: (res: { thread: string; wolt: string; session: string }) => void;
  onClose: () => void;
}) {
  const [picker, setPicker] = useState<{ default: string; harnesses: Harness[] } | null>(null);
  const [harness, setHarness] = useState(woltObj?.harness || "");
  const [model, setModel] = useState("");
  const [freeform, setFreeform] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    let on = true;
    fetchHarnesses().then((data) => {
      if (!on || !data) return;
      setPicker(data);
      setHarness((cur) => cur || woltObj?.harness || data.default || "");
    });
    return () => {
      on = false;
    };
  }, [woltObj?.harness]);

  const activeHarness = harness || woltObj?.harness || picker?.default || "";
  const chosen = picker?.harnesses.find((h) => h.id === activeHarness);
  const tier =
    woltObj && (TIERS as readonly string[]).includes(woltObj.creature)
      ? (woltObj.creature as (typeof TIERS)[number])
      : undefined;
  const woltDefaultHarness = woltObj?.harness || picker?.default || "";
  const defaultModel =
    (activeHarness === woltDefaultHarness ? woltObj?.model : "") || (tier ? chosen?.models?.[tier] : "") || "";
  const fromTag = fromSession ? shortSessionTag(fromSession, wolt) : "";

  const start = async () => {
    setBusy(true);
    setErr("");
    const customModel = freeform.trim();
    const chosenModel = customModel || model;
    const sendHarness = activeHarness && activeHarness !== woltDefaultHarness ? activeHarness : undefined;
    const sendModel = chosenModel && chosenModel !== defaultModel ? chosenModel : undefined;
    const res = await newSessionChat({
      wolt,
      thread: fromThread,
      harness: sendHarness,
      model: sendModel,
    });
    setBusy(false);
    if ("error" in res) {
      setErr(res.error);
      return;
    }
    window.dispatchEvent(new Event("room:refresh"));
    onCreated({ thread: res.thread, wolt: res.wolt, session: res.session });
    onClose();
  };

  return (
    <Sheet
      label={`New session with ${wolt}`}
      onClose={onClose}
      z="var(--z-index-sheet)"
      size="fit"
      still
      head={(bye) => (
        <div className="flex-none px-4 pt-2 pb-2 border-b border-line">
          <Grabber />
          <div className="flex items-center gap-2">
            <b className="flex-1 min-w-0 truncate font-mono text-ui text-dim tracking-wide">
              {`NEW SESSION · ${wolt.toUpperCase()}`}
            </b>
            <IconButton press="none" label="Close" size="md" icon={<X size={18} aria-hidden />} onClick={bye} />
          </div>
          <p className="mt-1 mb-0 text-small text-dim">
            {fromTag
              ? `Starts a fresh chat linked from ${fromTag}. Your current chat stays untouched.`
              : `Starts a fresh 1:1 chat and session with ${wolt}.`}
          </p>
        </div>
      )}
    >
      {() => (
        <div className="pt-3 pb-2 flex flex-col gap-3">
          {picker === null ? (
            <p className="m-0 text-small text-dim">Loading engines…</p>
          ) : (
            <>
              <div>
                <div className="mb-1.5 font-mono text-label uppercase tracking-wider text-dim">Engine</div>
                <div className="flex flex-wrap gap-1.5">
                  {picker.harnesses.map((h) => (
                    <Pill
                      key={h.id}
                      icon={<EngineIcon h={h} />}
                      on={h.id === activeHarness}
                      disabled={busy}
                      onClick={() => {
                        setHarness(h.id);
                        setModel("");
                        setFreeform("");
                      }}
                    >
                      {`${h.label}${h.experimental ? " · exp" : ""}`}
                    </Pill>
                  ))}
                </div>
              </div>

              {chosen && chosen.catalog.length > 0 && (
                <div>
                  <div className="mb-1.5 font-mono text-label uppercase tracking-wider text-dim">Model</div>
                  <div className="flex flex-wrap gap-1.5">
                    {chosen.catalog.map((m) => {
                      const isDefault = defaultModel === m.id;
                      const isSelected = !freeform.trim() && (model ? model === m.id : isDefault);
                      return (
                        <Pill
                          key={m.id}
                          on={isSelected}
                          disabled={busy}
                          onClick={() => {
                            setModel(m.id);
                            setFreeform("");
                          }}
                        >
                          {`${m.label}${isDefault ? " · default" : ""}`}
                        </Pill>
                      );
                    })}
                  </div>
                </div>
              )}

              {chosen?.freeform_model && (
                <div>
                  <label className="block mb-1 font-mono text-label uppercase tracking-wider text-dim">
                    Custom model (optional)
                    <input
                      type="text"
                      value={freeform}
                      onChange={(e) => setFreeform(e.target.value)}
                      placeholder={defaultModel || "provider/model-id"}
                      disabled={busy}
                      className="mt-1 block w-full h-9 px-3 rounded-field border border-line bg-surface text-note text-ink outline-none focus:border-acc"
                    />
                  </label>
                </div>
              )}
            </>
          )}

          {err && <p className="m-0 font-mono text-small text-acc">{err}</p>}

          <Button
            tone="main"
            size="lg"
            press="none"
            disabled={busy}
            icon={<Plus size={18} aria-hidden />}
            onClick={() => void start()}
            className="w-full"
          >
            {busy ? "Starting…" : "Start new session"}
          </Button>
        </div>
      )}
    </Sheet>
  );
}
