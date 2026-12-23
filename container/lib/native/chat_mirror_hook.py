"""Claude Code hook: hand one event to the Lodge page's connector. See chat_mirror.py.

Prints nothing and always exits 0: it never decides anything for the engine, and a lodge that is down is ignored.
"""

import http.client
import json
import os
import socket
import sys

FIELDS = ("hook_event_name", "prompt", "last_assistant_message", "tool_name", "tool_input")


class Local(http.client.HTTPConnection):
    def __init__(self, path: str):
        super().__init__("lodge", timeout=5)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def main() -> None:
    session = os.environ.get("WOLTSPACE_WOLT_SESSION", "")
    event = json.load(sys.stdin)
    if not session or event.get("agent_id"):  # a subagent's turn is not the session's
        return
    body = json.dumps({"session": session, **{k: event[k] for k in FIELDS if k in event}})
    connection = Local(sys.argv[1])
    connection.request("POST", "/hook/mirror", body, {"Content-Type": "application/json"})
    connection.getresponse().read()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
