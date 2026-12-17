"""Registered hosted rooms. Only the activity cursor and thread ID persist in the Lodge."""
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import time
import threading

LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"

def home():
    return Path(os.environ.get("SHELLPHONE_HOME") or Path.home() / ".shellphone").expanduser()

def registered():
    try:
        rooms = json.loads((home() / "rooms.json").read_text())
        if not isinstance(rooms, dict):
            return {}
        return {host: record["port"] for host, record in rooms.items()
                if len(host) <= 253 and re.fullmatch(rf"{LABEL}(?:\.{LABEL})*\.[a-z]{{2,63}}", host)
                and isinstance(record, dict) and type(record.get("port")) is int and 0 < record["port"] < 65536}
    except (OSError, ValueError):
        return {}

def schema(conn):
    conn.execute("""create table if not exists shellphones(
        host text primary key, port integer, slug text unique, alerts integer default 0,
        cursor integer, unread integer default 0, last_push real default 0)""")
    if "root" not in {r[1] for r in conn.execute("pragma table_info(shellphones)")}:
        conn.execute("alter table shellphones add column root text")
    conn.execute("""create table if not exists room_pushes(
        slug text, endpoint text, tries integer default 0, due real default 0,
        primary key(slug,endpoint))""")

def pin(conn, name):
    found = [(host, port) for host, port in registered().items()
             if name in (host, host.split(".")[0])]
    if len(found) != 1:
        return None
    host, port = found[0]
    conn.execute("insert or ignore into shellphones(host,port,slug) values(?,?,?)",
                 (host, port, secrets.token_hex(16)))
    return host if conn.execute("select 1 from shellphones where host=? and port=?", (host,port)).fetchone() else None

def signal_key(host):
    try:
        path = home() / "alerts" / host
        if path.is_symlink() or path.stat().st_mode & 0o777 != 0o600:
            return None
        key = path.read_text().strip()
        return key if re.fullmatch("[a-f0-9]{64}", key) else None
    except (OSError, ValueError):
        return None

def listing(conn):
    rows = conn.execute("select host,port,slug,alerts,unread from shellphones order by host").fetchall()
    registry = registered() if rows else {}
    return [dict(host=h, slug=s, paired=(home()/"native"/h).is_file(), alerts=bool(a), unread=bool(u), available=bool(signal_key(h)))
            for h,p,s,a,u in rows if registry.get(h) == p]

def change(conn, slug, action):
    if not isinstance(slug,str) or not re.fullmatch("[a-f0-9]{32}",slug):
        return False
    row = conn.execute("select host,port from shellphones where slug=?", (slug,)).fetchone()
    if not row:
        return False
    if action == "forget":
        if (home()/"native"/row[0]).is_file():
            return False
        conn.execute("delete from shellphones where slug=?", (slug,))
    elif action == "seen":
        conn.execute("update shellphones set unread=0 where slug=?", (slug,))
    elif action in ("on","off"):
        if action == "on" and (registered().get(row[0]) != row[1] or not signal_key(row[0])):
            return False
        conn.execute("update shellphones set alerts=?,cursor=null,unread=0 where slug=? and alerts!=?",
                     (action=="on",slug,action=="on"))
    else:
        return False
    conn.execute("delete from room_pushes where slug=?", (slug,))
    return True

def activity(host, port, key):
    stamp = str(int(time.time()))
    nonce = secrets.token_hex(16)
    tag = f"{host}:{stamp}:{nonce}"
    proof = hmac.digest(key.encode(),tag.encode(),"sha256").hex()
    c = http.client.HTTPConnection("127.0.0.1",port,timeout=2)
    try:
        c.request("GET","/lodge/activity",headers={"Host":host,"X-Lodge-Check":f"{tag}:{proof}"})
        r = c.getresponse()
        if r.status != 200:
            return None
        data = json.loads(r.read(512))
        n = data.get("cursor") if isinstance(data,dict) else None
        if type(n) is not int or not 0 <= n < 2**63:
            return None
        root = data.get("thread","")
        if not isinstance(root,str) or not re.fullmatch("[a-f0-9]{32}" if n else "",root):
            return None
        expected = hmac.digest(key.encode(),f"reply:{tag}:{n}:{root}".encode(),"sha256").hex()
        return (n,root) if secrets.compare_digest(expected,str(data.get("proof"))) else None
    finally:
        c.close()

def poll(db):
    with db() as conn:
        rows = conn.execute("select host,port,slug from shellphones where alerts=1").fetchall()
    registry = registered() if rows else {}
    for host,port,slug in rows:
        if registry.get(host) != port or not (key:=signal_key(host)):
            continue
        try:
            result = activity(host,port,key)
        except (ValueError,OSError,http.client.HTTPException):
            continue
        if result is None:
            continue
        n,root = result
        with db() as conn:
            conn.execute("begin immediate")
            row = conn.execute("select cursor,last_push from shellphones where slug=? and alerts=1",(slug,)).fetchone()
            if not row or row[0] == n:
                continue
            conn.execute("update shellphones set cursor=?,root=? where slug=?", (n,root,slug))
            if row[0] is None or n < row[0]:
                continue
            conn.execute("update shellphones set unread=1 where slug=?", (slug,))
            if time.time()-row[1] >= 30:
                conn.execute("update shellphones set last_push=? where slug=?", (time.time(),slug))
                conn.execute("insert or ignore into room_pushes(slug,endpoint) select ?,endpoint from subscriptions",(slug,))

def valid_call(d):
    if not isinstance(d,dict):
        return False
    def field(k,pat):
        return isinstance(d.get(k),str) and re.fullmatch(pat,d[k])
    ident = "[a-f0-9]{32}"
    if d == {"op":"revoke"}:
        return True
    if d.get("op")=="read":
        return set(d)=={"op","after"} and type(d["after"]) is int and 0<=d["after"]<2**63
    if d.get("op")=="get":
        return set(d)=={"op","id","index"} and field("id",ident) and type(d["index"]) is int and 0<=d["index"]<10
    return (d.get("op")=="send" and set(d)=={"op","cid","thread","text","name","file"}
            and field("cid",ident) and field("thread",f"(?:{ident})?")
            and isinstance(d["text"],str) and len(d["text"])<=8000
            and isinstance(d["name"],str) and len(d["name"])<=120
            and isinstance(d["file"],str) and len(d["file"])<=11184812
            and bool(d["file"])==bool(d["name"]) and bool(d["text"].strip() or d["file"]))


def native(db,slug,d):
    if not isinstance(slug,str) or not valid_call(d):
        return 400,{}
    with db() as conn:
        row = conn.execute("select host,port from shellphones where slug=?", (slug,)).fetchone()
        if not row:
            return 401,{}
        host,port = row
        path = home()/"native"/host
        try:
            key = path.read_bytes() if path.is_file() and not path.is_symlink() and path.stat().st_mode & 0o777 == 0o600 else b""
            if d["op"]=="revoke":
                path.unlink(missing_ok=True)
                (home()/"alerts"/host).unlink(missing_ok=True)
                change(conn,slug,"forget")
        except OSError:
            return 500,{}
    if registered().get(host)!=port or not re.fullmatch(b"[a-f0-9]{64}",key):
        code,result = 401,{}
    else:
        code,result = exchange(host,port,key,d)
    if d["op"]=="revoke":
        return 200,{"remote":code==200}
    if code==410:
        with db() as conn:
            conn.execute("begin immediate")
            if path.is_file() and not path.is_symlink() and secrets.compare_digest(key,path.read_bytes()):
                path.unlink()
                (home()/"alerts"/host).unlink(missing_ok=True)
                change(conn,slug,"off")
        return 401,{"disconnected":True}
    if not path.is_file():
        return 401,{}
    if code==200 and d["op"]=="read" and isinstance(result,dict):
        result["room"]=host
    return code,result


def exchange(host,port,key,d):
    raw = json.dumps(d).encode()
    token = f"{int(time.time())}:{secrets.token_hex(16)}"
    tag = f"{host}:{token}:".encode()
    proof = hmac.digest(key,b"request:"+tag+raw,"sha256").hex()
    c = http.client.HTTPConnection("127.0.0.1",port,timeout=12)
    try:
        # A closed room's port can be reused. Authenticate this exact connection before sending any content.
        receipt = hmac.digest(key,b"revoked:"+host.encode(),"sha256").hex().encode()
        c.request("GET","/lodge/native-check",headers={"Host":host,"X-Nonce":token,
                  "X-Grant":hashlib.sha256(receipt).hexdigest()})
        c.auto_open = 0
        check = c.getresponse()
        if check.status==410 and check.length==64 and secrets.compare_digest(receipt,check.read(64)):
            return 410,{}
        if check.status==401:
            return 401,{}
        if (check.status!=200 or check.will_close or check.length!=64 or
                not secrets.compare_digest(check.read(64),hmac.digest(key,b"check:"+tag,"sha256").hex().encode())):
            return 502,{}
        c.request("POST","/lodge/native",raw,{"Host":host,"X-Native":token+":"+proof})
        r = c.getresponse()
        if r.status!=200:
            return (401 if r.status==401 else 502),{}
        data = json.loads(r.read(12000000))
        result = data["data"].encode()
        if not secrets.compare_digest(hmac.digest(key,b"reply:"+tag+result,"sha256").hex(),data["proof"]):
            return 502,{}
        return 200,json.loads(result)
    except (ValueError,OSError,http.client.HTTPException,KeyError,TypeError,AttributeError,RecursionError):
        return 502,{}
    finally:
        c.close()

def pairing_material(private, peer, hostname):
    """Bind the displayed code and two independent keys to this exchange and room."""
    import base64
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    ours = private.public_key().public_bytes_raw()
    shared = private.exchange(X25519PublicKey.from_public_bytes(peer))
    context = b"Shellphone pair 1:" + hostname.encode("ascii") + b":" + b"".join(sorted([ours, peer]))
    material = HKDF(algorithm=hashes.SHA256(), length=71, salt=None, info=context).derive(shared)
    code = base64.b32encode(material[64:]).decode()[:10]
    return code, material[:32].hex().encode(), material[32:64].hex().encode()


def save_grants(entries):
    made = []
    try:
        for path, value in entries:
            with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
                made.append(path)
                out.write(value)
    except OSError:
        for path in made:
            path.unlink(missing_ok=True)
        raise

PAIR_LOCKS = [threading.Lock() for _ in range(32)]
PAIRING = {}


def pair_room(db, slug, action):
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    if not isinstance(slug,str) or action not in ("start","check"):
        return 400, {}
    with db() as conn:
        row = conn.execute("select host,port from shellphones where slug=?", (slug,)).fetchone()
    if not row or registered().get(row[0]) != row[1]:
        return 404, {}
    hostname, port = row
    with PAIR_LOCKS[hash(slug) % len(PAIR_LOCKS)]:
        now = time.monotonic()
        if slug in PAIRING and PAIRING[slug][0] <= now:
            del PAIRING[slug]
        if (home()/"native"/hostname).exists():
            return 409, {}
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            if action == "start" and slug not in PAIRING:
                private = X25519PrivateKey.generate()
                body = json.dumps({"room":hostname,"public":private.public_key().public_bytes_raw().hex()})
                c.request("POST","/lodge/pair",body,{"Host":"pair.localhost","Content-Type":"application/json"})
                response = c.getresponse()
                if response.status != 200:
                    return (response.status if response.status in (409,429) else 502), {}
                peer = bytes.fromhex(json.loads(response.read(256))["public"])
                PAIRING[slug] = (now+180,hostname,port,*pairing_material(private,peer,hostname))
            if slug not in PAIRING:
                return 410, {}
            expires, name, address, code, chat, alerts = PAIRING[slug]
            if (name,address) != (hostname,port):
                return 403, {}
            if action == "start":
                return 200, {"code":code[:5]+"-"+code[5:],"seconds":int(expires-now)}
            token = f"{int(time.time())}:{secrets.token_hex(16)}"
            c.request("GET","/lodge/native-check",headers={"Host":hostname,"X-Nonce":token})
            response = c.getresponse()
            if response.status == 401:
                return 200, {"pending":True}
            expected = hmac.digest(chat,f"check:{hostname}:{token}:".encode(),"sha256").hex().encode()
            if response.status != 200 or response.length != 64 or not secrets.compare_digest(response.read(64),expected):
                return 403, {}
            with db() as conn:
                conn.execute("begin immediate")
                if not conn.execute("select 1 from shellphones where slug=? and host=? and port=?", (slug,hostname,port)).fetchone():
                    return 404, {}
                for name in ("native","alerts"):
                    directory = home()/name
                    directory.mkdir(mode=0o700,exist_ok=True)
                    if directory.is_symlink() or directory.stat().st_mode & 0o077:
                        return 403, {}
                save_grants([(home()/"alerts"/hostname,alerts),(home()/"native"/hostname,chat)])
            del PAIRING[slug]
            return 200, {"connected":True}
        except (OSError,KeyError,ValueError,TypeError,http.client.HTTPException):
            return 502, {}
        finally:
            c.close()
