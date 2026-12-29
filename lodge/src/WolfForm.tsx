// The wolf's sentence editor: wolt, schedule, prompt, channel, ported from classic's wolves.js into the kit. The
// moving parts stay native form controls (select, date, time, textarea); only the day toggles and the buttons are
// the kit's own pieces (ui/README.md).
import { useState } from "react";
import { ChevronLeft } from "lucide-react";
import { Button, LinkButton } from "./ui/Button";
import { Pill } from "./ui/Pill";
import type { Wolt } from "./room";
import { DAY1, ord, wolfProblem, type NotifyChannel, type Pills, type Repeat } from "./wolf";

export type WolfFormValue = { wolt: string; pills: Pills; prompt: string; notify: NotifyChannel | "" };

const field = "mt-1 w-full h-10 px-2.5 rounded-xl border border-line bg-surface font-mono text-ui text-ink";
const label = "block mt-3 font-mono text-note font-semibold text-dim";

export function WolfForm({
  title,
  wolts,
  channels,
  initial,
  submitLabel,
  onCancel,
  onSubmit,
  pending,
  error,
}: {
  title: string;
  wolts: Wolt[];
  channels: NotifyChannel[];
  initial: WolfFormValue;
  submitLabel: string;
  onCancel: () => void;
  onSubmit: (v: WolfFormValue) => void;
  pending: boolean;
  error: string;
}) {
  const [wolt, setWolt] = useState(initial.wolt);
  const [pills, setPills] = useState<Pills>(initial.pills);
  const [prompt, setPrompt] = useState(initial.prompt);
  const [notify, setNotify] = useState<NotifyChannel | "">(initial.notify);
  const [tried, setTried] = useState(false);
  const set = (next: Partial<Pills>) => setPills((p) => ({ ...p, ...next }));
  const toggleDay = (d: number) => {
    const has = pills.days.includes(d);
    if (has && pills.days.length === 1) return; // keep at least one day
    set({ days: has ? pills.days.filter((x) => x !== d) : [...pills.days, d].sort((a, b) => a - b) });
  };
  const problem = wolfProblem(wolt, prompt, pills);
  // a channel just chosen on an older cron (not offered here any more) stays visible, so it isn't silently dropped
  const chans = [...new Set([...channels, ...(notify ? [notify] : [])])];
  return (
    <div className="mt-1 pb-2">
      <LinkButton tone="quiet" onClick={onCancel} icon={<ChevronLeft size={16} />}>
        Wolves
      </LinkButton>
      <b className="block mt-2 font-mono text-chat">{title}</b>
      <label className={label} htmlFor="wolf-wolt">
        Wake
      </label>
      <select id="wolf-wolt" className={field} value={wolt} onChange={(e) => setWolt(e.target.value)}>
        <option value="">choose a wolt</option>
        {wolts.map((w) => (
          <option key={w.wolt} value={w.wolt}>
            {w.wolt}
          </option>
        ))}
      </select>
      <label className={label} htmlFor="wolf-repeat">
        How often
      </label>
      <select
        id="wolf-repeat"
        className={field}
        value={pills.repeat}
        onChange={(e) => {
          const repeat = e.target.value as Repeat;
          set({ repeat, ...(repeat === "days" && !pills.days.length ? { days: [1] } : {}) });
        }}
      >
        <option value="once">Once</option>
        <option value="daily">Every day</option>
        <option value="weekdays">Every weekday</option>
        <option value="days">Every week on</option>
        <option value="monthly">Every month</option>
        {pills.repeat === "custom" && <option value="custom">On a custom schedule</option>}
      </select>
      {pills.repeat === "once" && (
        <input
          aria-label="date"
          type="date"
          className={field}
          value={pills.date}
          onChange={(e) => set({ date: e.target.value })}
        />
      )}
      {pills.repeat === "days" && (
        <div className="flex gap-1.5 mt-2">
          {[...DAY1.entries()].map(([i, d]) => (
            <Pill key={i} size="sm" on={pills.days.includes(i)} onClick={() => toggleDay(i)} title={d}>
              {d}
            </Pill>
          ))}
        </div>
      )}
      {pills.repeat === "monthly" && (
        <select
          aria-label="day of the month"
          className={field}
          value={pills.dom}
          onChange={(e) => set({ dom: +e.target.value })}
        >
          {Array.from({ length: 28 }, (_, i) => i + 1).map((n) => (
            <option key={n} value={n}>
              the {ord(n)}
            </option>
          ))}
        </select>
      )}
      {pills.repeat !== "custom" && (
        <input
          aria-label="time"
          type="time"
          className={field}
          value={pills.time}
          onChange={(e) => set({ time: e.target.value })}
        />
      )}
      {pills.repeat === "custom" && <p className="mt-2 mb-0 font-mono text-small text-dim">On: {pills.custom}</p>}
      <label className={label} htmlFor="wolf-prompt">
        And tell it
      </label>
      <textarea
        id="wolf-prompt"
        className={`${field} h-auto py-2`}
        rows={3}
        value={prompt}
        onChange={(e) => setPrompt(e.target.value)}
        placeholder="e.g. write my morning digest"
      />
      {chans.length > 0 && (
        <>
          <label className={label} htmlFor="wolf-notify">
            Also ping me when it runs
          </label>
          <select
            id="wolf-notify"
            className={field}
            value={notify}
            onChange={(e) => setNotify(e.target.value as NotifyChannel | "")}
          >
            <option value="">Off</option>
            {chans.map((c) => (
              <option key={c} value={c}>
                On {c === "telegram" ? "Telegram" : "Slack"}
              </option>
            ))}
          </select>
        </>
      )}
      {(error || (tried && problem)) && <p className="mt-2 mb-0 text-small text-acc">{error || problem}</p>}
      <div className="flex gap-2 mt-3.5">
        <Button tone="plain" size="lg" press="none" onClick={onCancel} className="flex-1">
          Cancel
        </Button>
        <Button
          tone="main"
          size="lg"
          press="none"
          disabled={pending}
          onClick={() => {
            if (problem) setTried(true);
            else onSubmit({ wolt, pills, prompt, notify });
          }}
          className="flex-1"
        >
          {submitLabel}
        </Button>
      </div>
    </div>
  );
}
