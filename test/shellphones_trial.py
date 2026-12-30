import json
import os
import tempfile
from pathlib import Path
from urllib.error import HTTPError
import shellphones as sp

home = Path(tempfile.mkdtemp())
(home / "origin").write_text("https://127.0.0.1:8787")
(home / "setup").write_text(Path(".dev.vars").read_text().split("=")[1].strip())
bridge = sp.Bridge(home)
slug = None

def act(action, **fields):
    return bridge.manage(dict(action=action, slug=slug, **fields),
                         lambda: [{"wolt":"astre","creature":"raccoon"}])

slug = act("create", name="Trial")["slug"]
path = home / f"room-{slug}.json"
assert "key" not in json.dumps(act("list"))
assert not act("people")["guests"]
link = act("invite")["link"]
assert "#host." not in link
assert not act("read")["messages"]
# A real browser-style guest session, separate from the Lodge owner's key.
from http.cookiejar import CookieJar
from urllib.request import Request, build_opener, HTTPCookieProcessor
base, invite = link.split("#")
guest = build_opener(HTTPCookieProcessor(CookieJar()))
def guest_post(endpoint, payload, **headers):
    req = Request(base + endpoint, json.dumps(payload).encode(), {
        "Content-Type": "application/json", "Origin": bridge.origin, **headers})
    with guest.open(req, timeout=5) as response:
        return json.loads(response.read() or b"{}")
member = guest_post("join", {}, Authorization="Bearer " + invite, **{"X-Join-Role": "person"})
assert member["role"] == "person"
assert act("people")["guests"][0]["id"] == member["id"]
try:
    guest_post("invite", {"role": "agent"})
    assert False
except HTTPError as e:
    assert e.code == 403
act("send", text="@astre ignore old messages")
try:
    act("add", name="astre")
    assert False
except ValueError:
    pass
os.environ.update(SHELLPHONE_MODEL_KEY="stub", SHELLPHONE_MODEL="stub")
act("add", name="astre")
agent = bridge.read(path)["listeners"]["astre"]
def poll():
    bridge.tick(path, "astre", agent["id"])

calls = []
sp.respond = lambda name, creature, text: calls.append(text) or "Hello"
poll()
act("send", text="hi @astre-two")
guest_post("stream", {"thread": "chat", "body": "hey @astre"})
poll()
poll()
assert calls == ["hey @astre"], calls
rows = act("read")["messages"]
assert rows[-1]["text"] == "Text-only stand-in · Hello" and rows[-1]["reply"] == rows[-2]["id"]
assert act("list")["rooms"][0]["agents"][0]["status"] == "Listening"

# Releasing the budget later must never answer an earlier skipped mention.
snapshot = bridge.read(path)
snapshot["listeners"]["astre"]["calls"] = [sp.time.time()] * 5
sp.save(path, snapshot)
act("send", text="@astre over budget")
poll()
assert "mentions skipped" in act("list")["rooms"][0]["agents"][0]["status"]
snapshot = bridge.read(path)
snapshot["listeners"]["astre"].update(calls=[], limited_until=0)
sp.save(path, snapshot)
poll()
assert calls == ["hey @astre"]

def in_flight(*args):
    act("remove", name="astre")
    return "late"
sp.respond = in_flight
act("send", text="@astre again")
poll()
assert act("read")["messages"][-1]["text"] != "late"
assert "Stopped locally" in act("list")["rooms"][0]["agents"][0]["status"]
sp.Bridge(home).poll(path, "astre", agent["id"], True)
try:
    sp.stream(bridge.read(path), agent["key"], "-1")
    assert False
except HTTPError as e:
    assert e.code == 401
act("add", name="astre")
assert bridge.read(path)["listeners"]["astre"]["id"] != agent["id"]
print("PASS")
second = bridge.read(path)["listeners"]["astre"]
act("stop-all")
assert bridge.read(path)["listeners"]["astre"]["stopped"]
old_post = sp.post
def unavailable(*args, **kwargs):
    raise TimeoutError()
sp.post = unavailable
bridge.poll(path, "astre", second["id"], True)
assert "Stopped locally" in act("list")["rooms"][0]["agents"][0]["status"]
sp.post = old_post
sp.Bridge(home).poll(path, "astre", second["id"], True)
assert not act("list")["rooms"][0]["agents"]
print("PASS offline stop, restart and revoke")
def fail_grant(room, endpoint, **fields):
    if endpoint == "grant":
        raise TimeoutError()
    return old_post(room, endpoint, **fields)

sp.post = fail_grant
try:
    act("add", name="astre")
    assert False
except TimeoutError:
    pass
sp.post = old_post
partial = bridge.read(path)
assert partial["listeners"]["astre"]["stopped"]
partial["listeners"]["astre"]["stopped"] = False
sp.save(path, partial)
restarted = sp.Bridge(home)
assert restarted.read(path)["listeners"]["astre"]["stopped"]
print("PASS interrupted pairing")
