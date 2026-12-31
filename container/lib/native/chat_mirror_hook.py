"""Claude Code hook: hand one event to the Lodge page's connector. See chat_mirror.py.

Always exits 0, and a lodge that is down is ignored. It prints only the owner's own answer to a permission request:
the page holds that request until a tap, while the terminal shows its dialog. No answer prints nothing.
"""

import http.client
import json
import os
import socket
import sys

FIELDS = ("hook_event_name", "prompt", "last_assistant_message", "tool_name", "tool_input")


class Local(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: int):
        super().__init__("lodge", timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def main() -> None:
    session = os.environ.get("WOLTSPACE_WOLT_SESSION", "")
    event = json.load(sys.stdin)
    name, subagent = event.get("hook_event_name"), bool(event.get("agent_id"))
    # A subagent's turn is not the session's, but its permission dialog comes up in the session's terminal.
    if not session or (subagent and name not in ("PermissionRequest", "PostToolUse")):
        return
    body = json.dumps({"session": session, **{k: event[k] for k in FIELDS if k in event},
                       **({"subagent": True} if subagent else {})})
    asking = name == "PermissionRequest"
    # A page that listens but does not answer must not hold up a turn: this runs on every tool the session uses.
    connection = Local(sys.argv[1], 86395 if asking else 2)
    connection.request("POST", "/hook/mirror", body, {"Content-Type": "application/json"})
    decision = json.loads(connection.getresponse().read() or b"{}").get("decision")
    if asking:
        out = None
        if decision in ("allow", "deny"):
            out = {"behavior": decision}
        elif isinstance(decision, dict) and decision.get("behavior") in ("allow", "deny"):
            out = {"behavior": decision["behavior"]}
            if out["behavior"] == "allow" and isinstance(decision.get("updatedInput"), dict):
                out["updatedInput"] = decision["updatedInput"]
            elif out["behavior"] == "deny" and isinstance(decision.get("message"), str):
                out["message"] = decision["message"]
        if out is not None:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": out}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
