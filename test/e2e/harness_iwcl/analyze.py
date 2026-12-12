"""Host-side judge for run.sh. Reads the files run.sh collected under OUT; never talks to a lodge.

  analyze.py boot  OUT h...   exit 0 when every harness's session is running, native-ready, boot delivered
  analyze.py done  OUT h...   exit 0 when every expected message is acknowledged
  analyze.py table OUT h...   print the pass/fail table and RESULT: PASS|FAIL
"""
import json
import re
import sys
from pathlib import Path

TESTER = "iwcl-tester"
# The lodge records CLI mail as sender "provider:terminal"; --from only names it in the body.
TESTER_SENDERS = ("provider:terminal",)


def load(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def sessions_by_wolt(out):
    by = {}
    for s in load(out / "sessions.json", []):
        if s.get("status") == "running":
            by.setdefault(s["wolt"], s)
    return by


def boot_ok(s):
    return bool(s) and s.get("native_state") == "ready" and not s.get("boot_pending")


def sends(out):
    rows = []
    for line in (out / "sends.tsv").read_text().splitlines() if (out / "sends.tsv").exists() else []:
        h, to, token, t = line.split("\t")
        rows.append({"from": h, "to": to, "token": token, "t": float(t)})
    return rows


def find(messages, sender_like, recipient):
    """Messages to `recipient` whose sender name is `sender_like` (exact, or the sender's session of that wolt)."""
    return [m for m in messages if m.get("recipient") == recipient
            and (m.get("sender_name") == sender_like or str(m.get("sender_name", "")).startswith(sender_like + "-")
                 or m.get("sender") == sender_like
                 or (sender_like == TESTER and m.get("sender") in TESTER_SENDERS))]


def hint_lines(out, wolt):
    text = (out / "lodge.log").read_text(errors="replace") if (out / "lodge.log").exists() else ""
    return re.findall(rf"inbox hint for {re.escape(wolt)} via (\S+): (\w+) \(([^)]*)\)", text)


def main():
    mode, out, harnesses = sys.argv[1], Path(sys.argv[2]), sys.argv[3:]
    by = sessions_by_wolt(out)
    if mode == "panes":  # "<wolt>=<tmux target>" per running session, for pane snapshots
        for s in load(out / "sessions.json", []):
            if s.get("status") == "running" and s.get("tmux"):
                print(f"{s['wolt']}={s['tmux']}")
        return 0
    if mode == "boot":
        return 0 if all(boot_ok(by.get(h)) for h in harnesses) else 1
    mail = load(out / "mail.json", {})
    messages, convo = mail.get("messages", []), mail.get("log", [])
    plan = sends(out)
    if mode == "done":
        for p in plan:
            got = find(messages, TESTER, p["from"])
            fwd = find(messages, p["from"], p["to"])
            if not (got and got[-1]["state"] == "acknowledged" and fwd and fwd[-1]["state"] == "acknowledged"):
                return 1
        return 0

    t_create = float((out / "t_create").read_text()) if (out / "t_create").exists() else None
    rows, ok_all = [], True
    for p in plan:
        h, s = p["from"], by.get(p["from"])
        got = find(messages, TESTER, h)
        fwd = find(messages, h, p["to"])
        body_hits = [c for c in convo if c.get("sender_name", "").split("-")[0] == h
                     and c.get("recipient_name") == p["to"] and p["token"] in (c.get("body") or "")]
        recv_ok = bool(got) and got[-1]["state"] == "acknowledged"
        lines = hint_lines(out, h)
        path = f"{(s or {}).get('inbox_adapter') or '?'}:{(s or {}).get('native_kind') or '-'}"
        if lines:
            path += f" [{lines[-1][1]} {lines[-1][2]}]"
        send_ok = bool(fwd) and bool(body_hits)
        answered = bool(fwd) and fwd[-1]["state"] == "acknowledged"
        t0 = got[-1]["created_at"] if got else p["t"]
        recv_lat = f"{got[-1]['acked_at'] - t0:.0f}s" if recv_ok and got[-1].get("acked_at") else "-"
        e2e = f"{fwd[-1]['acked_at'] - t0:.0f}s" if answered and fwd[-1].get("acked_at") else "-"
        b = boot_ok(s)
        native = (s or {}).get("inbox_adapter") == "native"
        row_ok = b and recv_ok and native and send_ok and answered
        ok_all &= row_ok
        rows.append([h, "yes" if b else f"NO ({(s or {}).get('native_code', 'no session')})",
                     ("yes " if recv_ok else "NO ") + path, f"{'yes' if send_ok else 'NO'} ->{p['to']}",
                     f"{'yes' if answered else 'NO'} (by {p['to']})", f"recv {recv_lat} / e2e {e2e}",
                     "PASS" if row_ok else "FAIL"])
    head = ["harness", "boot ok", "receive (path)", "send ok", "answered", "latency", "result"]
    widths = [max(len(str(r[i])) for r in [head, *rows]) for i in range(len(head))]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    print(fmt.format(*head))
    print(fmt.format(*["-" * w for w in widths]))
    for r in rows:
        print(fmt.format(*r))
    print()
    print("receive = tester's message hinted to the wolt and ACKed by it; path = session inbox_adapter:native kind")
    print("  [last 'inbox hint' log result]. send ok = a message from the wolt reached the target with the token")
    print("  (conversation log). answered = the target ACKed it. e2e = tester send -> target's ACK.")
    if t_create:
        print(f"model: {next(iter(by.values()), {}).get('model', '?')}")
    print(f"RESULT: {'PASS' if ok_all and rows else 'FAIL'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
