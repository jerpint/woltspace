"""State management — viewport, views history, bot log, status."""

import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .config import (
    STATE_DIR,
    VIEWS_HISTORY_FILE,
    BOT_LOG_DIR,
    BOT_LOG_FILE,
    WOLTS_DIR,
    WOLTSPACE_DIR,
)

# Import session registry from container/lib
_lib_path = WOLTSPACE_DIR / "container" / "lib"
if str(_lib_path) not in sys.path:
    sys.path.insert(0, str(_lib_path))

from sessions import SessionRegistry  # noqa: E402
from harnesses import HARNESSES  # noqa: E402
from settings_files import SettingsCorruptError, edit_json, load_json_for_write, settings_lock, settings_section  # noqa: E402


# Unpinned on purpose: a fresh lodge installs the starter's latest main, so
# onboarding improves without a release. Every release check must include a
# fresh first run against that latest main (docs/releasing.md).
DEFAULT_STARTER_SEED = "https://github.com/jerpint/woltspace-starter-lodge.git"
_starter_seed_lock = threading.Lock()


def ensure_state_dir():
    STATE_DIR.mkdir(parents=True, exist_ok=True)


def sanitize_session(name: str) -> str:
    import re
    clean = re.sub(r"[^a-zA-Z0-9_-]", "", name or "")[:64]
    return clean or "main"


# ---------------------------------------------------------------------------
# Viewport — stored in session JSON, not in separate files
# ---------------------------------------------------------------------------

def has_user_created_wolt() -> bool:
    """Whether this lodge contains a user-owned wolt.

    Future bundled wolts declare ``origin: starter`` and do not satisfy the
    "create your first wolt" milestone. Existing wolts predate this field and
    therefore count as user-owned, which keeps upgrades out of first-run UI.
    """
    try:
        configs = WOLTS_DIR.glob("*/wolt/wolt.json")
        for path in configs:
            try:
                if json.loads(path.read_text()).get("origin") != "starter":
                    return True
            except (json.JSONDecodeError, OSError):
                continue
    except OSError:
        pass
    return False


def _lodge_config() -> dict:
    try:
        data = json.loads((WOLTS_DIR / "woltspace.json").read_text())
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _has_any_wolt() -> bool:
    try:
        return any(WOLTS_DIR.glob("*/wolt/wolt.json"))
    except OSError:
        return False


def has_selected_default_harness() -> bool:
    """Whether the owner explicitly answered the first-open harness prompt."""
    return _lodge_config().get("onboarding", {}).get("harness_selected") is True


def select_onboarding_harness(name: str) -> None:
    """Persist the default harness and first-run completion in one write.

    The API validates ``name`` against the harness registry before calling.
    Keeping this write beside the reader makes first-open state independent of
    harness implementation details and authentication.
    """
    with edit_json(WOLTS_DIR / "woltspace.json") as config:
        settings_section(config, "harness")["default"] = name
        settings_section(config, "onboarding")["harness_selected"] = True


def apply_default_harness_from_env(installer=None) -> bool:
    """Complete first-run from an installer's harness hint, at most once.

    Returning ``True`` means this call made the first-run choice. Existing
    owner choices always win, and invalid hints leave the browser prompt in
    place.
    """
    if has_selected_default_harness():
        return False
    name = (os.environ.get("WOLTSPACE_DEFAULT_HARNESS") or "").strip()
    if not name:
        return False
    if name not in HARNESSES:
        registered = ", ".join(sorted(HARNESSES))
        print(
            f"[onboarding] ignoring invalid WOLTSPACE_DEFAULT_HARNESS={name!r}; "
            f"registered harnesses: {registered}",
            file=sys.stderr,
        )
        return False
    try:
        select_onboarding_harness(name)
    except SettingsCorruptError as exc:
        print(f"[onboarding] default harness not saved: {exc}", file=sys.stderr)
        return False
    install_starter_seed(installer=installer)
    print(f"[onboarding] selected default harness from environment: {name}")
    return True


def install_starter_seed(installer=None) -> dict:
    """Attempt the configured starter once, without making onboarding fragile."""
    path = WOLTS_DIR / "woltspace.json"
    with _starter_seed_lock:
        with settings_lock(path):
            try:
                config = load_json_for_write(path)
            except SettingsCorruptError as exc:
                print(f"[starter-seed] not attempted: {exc}", file=sys.stderr)
                return {"result": {"state": "failed", "error": str(exc)}}
            existing = config.get("starter_seed")
            if isinstance(existing, dict):
                return existing

            configured_source = os.environ.get("WOLTSPACE_STARTER_SEED")
            source = (
                DEFAULT_STARTER_SEED if configured_source is None else configured_source
            ).strip()
            installed_at = datetime.now(timezone.utc).isoformat()
            if _has_any_wolt():
                record = {
                    "source": source,
                    "installed_at": installed_at,
                    "result": {"state": "skipped", "reason": "lodge already has wolts"},
                }
                with edit_json(path) as config:
                    config["starter_seed"] = record
                return record
            if not source or source.lower() == "none":
                record = {
                    "source": source,
                    "installed_at": installed_at,
                    "result": {"state": "skipped", "reason": "starter seed disabled"},
                }
                with edit_json(path) as config:
                    config["starter_seed"] = record
                return record

            # Claim the one attempt before touching the source. A crash cannot make
            # a restart silently repeat a partially completed import.
            record = {
                "source": source,
                "installed_at": installed_at,
                "result": {"state": "installing"},
            }
            with edit_json(path) as config:
                config["starter_seed"] = record
        try:
            if installer is None:
                from woltspace.seed import install_seed
                installer = install_seed
            details = installer(
                source=source,
                wolts_dir=WOLTS_DIR,
                install_root=WOLTSPACE_DIR,
            )
            record["result"] = {"state": "installed", "details": details}
        except Exception as exc:
            record["result"] = {"state": "failed", "error": str(exc)}
            print(f"[starter-seed] install failed: {exc}", file=sys.stderr)
        try:
            with edit_json(path) as config:
                config["starter_seed"] = record
        except SettingsCorruptError as exc:
            print(f"[starter-seed] result not saved: {exc}", file=sys.stderr)
        return record


def starter_seed_status() -> dict:
    record = _lodge_config().get("starter_seed")
    if not isinstance(record, dict):
        return {"state": "pending"}
    result = record.get("result")
    if not isinstance(result, dict):
        return {"state": "failed", "error": "invalid starter seed record"}
    status = {"state": result.get("state", "failed")}
    if result.get("error"):
        status["error"] = result["error"]
    if result.get("reason"):
        status["reason"] = result["reason"]
    return status


def onboarding_status() -> dict:
    """Small, durable first-run state; harness authentication is unrelated."""
    has_user_wolt = has_user_created_wolt()
    selected = has_selected_default_harness()
    return {
        # Existing lodges without the new marker migrate safely: their
        # user-owned wolt proves setup already happened.
        "needs_harness_choice": not selected and not has_user_wolt,
        "harness_selected": selected,
        "has_user_wolt": has_user_wolt,
        "starter": starter_seed_status(),
    }


def _is_onboarding() -> bool:
    return onboarding_status()["needs_harness_choice"]


def _is_internal_http_viewport(scheme: str, host: str, port: int | None) -> bool:
    """True when an http(s) URL points at this lodge or one of its own apps."""
    from .config import PORT
    from . import tunnel as tunnel_mgr

    effective_port = port or (443 if scheme == "https" else 80)
    if host in {"localhost", "127.0.0.1", "::1"} and effective_port == PORT:
        return True

    if scheme == "https" and port in (None, 443):
        tunnel_host = tunnel_mgr.get_tunnel_hostname().lower().rstrip(".")
        if tunnel_host and host == tunnel_host:
            return True
        try:
            live_tunnel = (urlsplit(tunnel_mgr.get_tunnel_url()).hostname or "").lower().rstrip(".")
        except ValueError:
            live_tunnel = ""
        if live_tunnel and host == live_tunnel:
            return True

    try:
        import apps as apps_mod
    except Exception:
        apps_mod = None

    if host.endswith(".localhost"):
        app_name = host.removesuffix(".localhost")
        if not app_name or effective_port != PORT or apps_mod is None:
            return False
        return apps_mod.get_app(app_name) is not None or apps_mod.running_app(app_name) is not None

    if scheme == "https" and port in (None, 443):
        tunnel_domain = tunnel_mgr.get_tunnel_domain().lower().rstrip(".")
        if tunnel_domain and host.endswith(f".{tunnel_domain}"):
            app_name = host.removesuffix(f".{tunnel_domain}")
            if app_name and apps_mod is not None and (
                apps_mod.get_app(app_name) is not None or apps_mod.running_app(app_name) is not None
            ):
                return True

    from . import app as server_app
    if host in server_app._extra_hostnames():
        host_header = f"{host}:{port}" if port is not None else host
        return not server_app._nobodys_port(host_header)

    if apps_mod is None:
        return False
    if host in {"localhost", "127.0.0.1", "::1"}:
        for state in apps_mod._all_states():
            if state.get("port") == effective_port and apps_mod.running_app(state["name"]) is not None:
                return True
        return False
    if scheme == "https" and port in (None, 443):
        for state in apps_mod._all_states():
            t_url = state.get("tunnel_url")
            if isinstance(t_url, str) and t_url:
                try:
                    t_host = (urlsplit(t_url).hostname or "").lower().rstrip(".")
                except ValueError:
                    t_host = ""
                if t_host and host == t_host and apps_mod.running_app(state["name"]) is not None:
                    return True
    return False


def classify_viewport_url(raw: object) -> tuple[str, bool] | None:
    """Validate a viewport URL and classify it as (url, is_external), or None if unsafe."""
    if not isinstance(raw, str) or not raw or len(raw) > 2048:
        return None
    if raw[0] == " " or raw[-1] == " ":
        return None
    if any(ord(ch) <= 0x1F or ord(ch) == 0x7F or ch == "\\" for ch in raw):
        return None
    if raw.startswith("/"):
        if raw.startswith("//") or raw[:4].lower() == "/%5c":
            return None
        return (raw, False)
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError:
        return None
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.netloc or not parsed.hostname:
        return None
    if " " in parsed.scheme or " " in parsed.netloc:
        return None
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return None
    host = parsed.hostname.lower().rstrip(".")
    if not host:
        return None
    return (raw, not _is_internal_http_viewport(scheme, host, port))


def get_current_url(session: str = "main") -> str | None:
    reg = SessionRegistry(WOLTS_DIR)
    data = reg.get(sanitize_session(session), check_alive=False)
    if data:
        checked = classify_viewport_url(data.get("viewport_url") or None)
        if checked and not checked[1]:
            return checked[0]
        return None
    # No session found — show the lodge, whose home owns the first-run picker.
    if _is_onboarding():
        return "/"
    return None


def set_current_url(url: str, session: str = "main", port: int = 7777):
    checked = classify_viewport_url(url)
    if checked is None:
        raise ValueError("invalid viewport url")
    reg = SessionRegistry(WOLTS_DIR)
    name = sanitize_session(session)
    reg.set_viewport(name, checked[0], port=port)
    print(f"[current:{name}] → {checked[0]}")


def get_current_meta(session: str = "main") -> dict:
    """Get viewport metadata dict — url, external, port, updated, and any pending redirect."""
    reg = SessionRegistry(WOLTS_DIR)
    name = sanitize_session(session)
    data = reg.get(name, check_alive=False)
    if not data:
        if _is_onboarding():
            return {"url": "/", "external": False, "updated": 0}
        return {"url": None, "external": False, "updated": 0}
    checked = classify_viewport_url(data.get("viewport_url") or None)
    meta = {
        "url": checked[0] if checked else None,
        "external": bool(checked and checked[1]),
        "port": data.get("viewport_port", 7777),
        "updated": data.get("viewport_updated", 0),
    }
    # If viewing an app, include its tunnel_url for remote access
    vp_url = meta["url"] or ""
    if meta["port"] != 7777 or vp_url.startswith("/app/"):
        import re
        app_match = re.match(r"^/app/([^/]+)", vp_url)
        if app_match:
            try:
                from apps import running_app
                run_state = running_app(app_match.group(1))
                if run_state and run_state.get("tunnel_url"):
                    meta["tunnel_url"] = run_state["tunnel_url"]
            except Exception:
                pass
    # Check for pending redirect and clear it atomically
    redirect = reg.clear_redirect(name)
    if redirect:
        meta["redirect"] = redirect
    return meta


# ---------------------------------------------------------------------------
# Views history
# ---------------------------------------------------------------------------

def derive_title(url: str) -> str:
    from .config import SPARKS_DIR

    if url in ("/", "/index.html"):
        return "home"
    if url.startswith("/history/"):
        spark_id = url[len("/history/"):]
        try:
            data = json.loads((SPARKS_DIR / f"{spark_id}.json").read_text())
            return data.get("title", spark_id)
        except Exception:
            return spark_id
    name = url.split("/")[-1].replace(".html", "").replace("-", " ")
    return name or url


def log_view(url: str, title: str | None = None):
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        entry = json.dumps({"url": url, "title": title or derive_title(url), "t": int(time.time() * 1000)})
        with open(VIEWS_HISTORY_FILE, "a") as f:
            f.write(entry + "\n")
    except Exception:
        pass


def read_views_history(n: int = 100) -> list[dict]:
    if not VIEWS_HISTORY_FILE.exists():
        return []
    try:
        lines = VIEWS_HISTORY_FILE.read_text().strip().splitlines()
        entries = []
        for line in lines:
            try:
                entries.append(json.loads(line))
            except Exception:
                pass
        return list(reversed(entries[-n:]))
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Bot log
# ---------------------------------------------------------------------------

def bot_log(event: str, data: dict):
    try:
        BOT_LOG_DIR.mkdir(parents=True, exist_ok=True)
        from datetime import datetime, timezone
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        entry = json.dumps({"ts": ts, "event": event, **data})
        with open(BOT_LOG_FILE, "a") as f:
            f.write(entry + "\n")
    except Exception:
        pass
