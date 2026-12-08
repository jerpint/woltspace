"""Quota signals for a scheduled launch. None means unknown, 0 means available."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shlex
import selectors
import subprocess
import time
import tomllib
from contextlib import closing
from datetime import datetime
from pathlib import Path

import lodge_db
from runtime_context import RuntimeContext

PASSIVE = {"claude", "antigravity"}
MAX_RESET = 8 * 24 * 60 * 60
PASSIVE_MAX_AGE = 30 * 60
PASSIVE_REFRESH_INTERVAL = PASSIVE_MAX_AGE // 2


def _number(value):
    return type(value) in (float, int) and -1e15 <= value <= 1e15 and math.isfinite(value)


def _reset(value, now):
    if _number(value) and now < value <= now + MAX_RESET:
        return value
    return None


def _windows(windows, now):
    """A missing timestamp on an exhausted window leaves the next reset unknown."""
    exhausted = [reset for remaining, reset in windows if remaining <= 0]
    if exhausted:
        resets = [_reset(value, now) for value in exhausted]
        return max(resets) if all(reset is not None for reset in resets) else None
    return 0 if windows else None


def _slug(value):
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") if isinstance(value, str) else ""


def _matches_model(target, observed):
    target, observed = _slug(target), _slug(observed)
    if target in {"opus", "sonnet", "haiku", "fable"}:
        return observed == target or observed.startswith(f"claude-{target}-")
    return bool(target) and target == observed


def _agy_group(model):
    if model.startswith("gemini-"):
        return "gemini"
    if model.startswith(("claude-", "gpt-")):
        return "claude-gpt"
    return ""


def _iso_reset(value):
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.timestamp() if dt.tzinfo else None
    except (ValueError, OverflowError, OSError):
        return None


def statusline_quota(harness, model, payload, now):
    if not isinstance(payload, dict):
        return None
    observed = payload.get("model")
    if not isinstance(observed, dict) or not any(
        _matches_model(model, observed.get(key)) for key in ("id", "display_name")
    ):
        return None
    if harness == "claude":
        limits = payload.get("rate_limits")
        if not isinstance(limits, dict):
            return None
        windows = [limits.get(key) for key in ("five_hour", "seven_day")]
        return _windows([
            (100 - value["used_percentage"], value.get("resets_at"))
            for value in windows
            if isinstance(value, dict) and _number(value.get("used_percentage"))
        ], now)
    if harness != "antigravity" or payload.get("agent_state") in ("authenticating", "initializing"):
        return None
    quota, model = payload.get("quota"), _slug(model)
    if not isinstance(quota, dict):
        return None
    windows = []
    group = _agy_group(model)
    for key, value in quota.items():
        bucket = _slug(key)
        if not (group and bucket in (f"{group}-weekly", f"{group}-5h", f"{group}-five-hour")
                or any(bucket == f"{model}-{suffix}" for suffix in ("weekly", "5h", "five-hour"))):
            continue
        if not isinstance(value, dict) or value.get("disabled"):
            continue
        remaining = value.get("remaining_fraction", value.get("remaining_amount"))
        if _number(remaining) and remaining >= 0:
            # Repeated status payloads can be cached. A relative countdown alone
            # cannot safely establish a fresh, absolute block.
            windows.append((remaining, _iso_reset(value.get("reset_time"))))
    return _windows(windows, now)


def passive_profile(root, wolt, harness):
    """Invalidate a sample when the local credential file is replaced. Never read it."""
    home = Path.home()
    if harness == "claude":
        if any(os.environ.get(name) for name in (
            "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
            "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
        )):
            return None
        path = _claude_config_dir(root, wolt) / ".credentials.json"
    else:
        if any(os.environ.get(name) for name in ("GOOGLE_API_KEY", "GEMINI_API_KEY", "GOOGLE_GENAI_USE_VERTEXAI")):
            return None
        path = home / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"
    return _profile(root, path)


def _claude_config_dir(root, wolt):
    home = Path.home()
    if RuntimeContext.from_env().isolation == "external" and (root / wolt / ".claude").is_dir():
        home = root / wolt
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude")


def _profile(root, path):
    try:
        stat = path.stat()
        marker = (stat.st_dev, stat.st_ino, stat.st_mtime_ns)
    except FileNotFoundError:
        marker = ()  # keyring or a long-lived token
    except OSError:
        return None
    return hashlib.sha256(repr((str(root.resolve()), str(path), marker)).encode()).hexdigest()


def profile(root, wolt, harness):
    if harness in PASSIVE:
        return passive_profile(root, wolt, harness)
    if harness == "codex" and (env := _codex_env(root, wolt)) is not None:
        return _profile(root, Path(env.get("CODEX_HOME") or Path.home() / ".codex") / "auth.json")
    return None


def sample_statusline(root, wolt, harness, model, payload, now=None):
    now = time.time() if now is None else now
    reset = statusline_quota(harness, model, payload, now)
    profile = passive_profile(root, wolt, harness) if reset is not None else None
    if profile is None:
        return
    with closing(lodge_db.connect(root)) as conn:
        previous = conn.execute(
            "SELECT profile, blocked_until, observed FROM wolf_quota WHERE wolt=? AND harness=? AND model=?",
            (wolt, harness, model),
        ).fetchone()
    # An absolute reset stays valid until it passes. Healthy reports need a
    # periodically refreshed timestamp to retain their freshness.
    if (previous and (previous["profile"], previous["blocked_until"]) == (profile, reset)
            and (reset or now - previous["observed"] < PASSIVE_REFRESH_INTERVAL)):
        return
    with lodge_db.write(root) as conn:
        conn.execute(
            """INSERT INTO wolf_quota VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(wolt, harness, model) DO UPDATE SET profile=excluded.profile,
                 observed=excluded.observed, blocked_until=excluded.blocked_until
               WHERE excluded.observed >= wolf_quota.observed
                 AND (excluded.blocked_until != wolf_quota.blocked_until
                      OR excluded.profile != wolf_quota.profile
                      OR (excluded.blocked_until = 0 AND excluded.observed >= wolf_quota.observed + ?))""",
            (wolt, harness, model, profile, now, reset, PASSIVE_REFRESH_INTERVAL),
        )


def _passive_observation(root, wolt, harness, model, now):
    with closing(lodge_db.connect(root)) as conn:
        row = conn.execute(
            "SELECT * FROM wolf_quota WHERE wolt=? AND harness=? AND model=?", (wolt, harness, model)
        ).fetchone()
    if row is None or row["profile"] != passive_profile(root, wolt, harness) or row["observed"] > now:
        return None
    if row["blocked_until"]:
        return _reset(row["blocked_until"], now)
    return 0 if now - row["observed"] <= PASSIVE_MAX_AGE else None


def observe_sessions(root, wolt):
    import wolfcore
    try:
        entries = wolfcore.read_wolf_json(wolfcore.wolf_json_path(root, wolt))["crons"]
    except (ValueError, OSError):
        return False
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        try:
            if wolfcore.quota_delay_minutes(entry):
                return True
        except wolfcore.CronError:
            continue
    return False


def claude_statusline(root, wolt, workdir, session):
    """Install a process-only observer when the owner has no status line of their own."""
    if not passive_profile(root, wolt, "claude"):
        return None
    config = _claude_config_dir(root, wolt)
    workdir = Path(workdir)
    settings = [config / "settings.json"]
    for parent in (workdir, *workdir.parents):
        settings.extend(parent / ".claude" / name for name in ("settings.json", "settings.local.json"))
    for path in set(settings):
        try:
            data = json.loads(path.read_text())
        except FileNotFoundError:
            continue
        except (ValueError, OSError):
            return None
        if not isinstance(data, dict) or "statusLine" in data:
            return None
    return {
        "type": "command", "padding": 0,
        "command": shlex.join([
            str(Path(__file__).parent.parent / "bin" / "woltspace-python"),
            str(Path(__file__).with_name("wolf_quota_status.py")), session,
        ]),
    }


def _codex_quota(account, snapshot, now):
    if (account.get("account") or {}).get("type") != "chatgpt":
        return None
    buckets = snapshot.get("rateLimitsByLimitId") or {}
    main = buckets.get("codex") or snapshot.get("rateLimits") or {}
    if main.get("limitId") not in (None, "codex") or main.get("spendControlReached"):
        return None
    reason = main.get("rateLimitReachedType")
    if reason not in (None, "rate_limit_reached"):
        return None
    if snapshot.get("ordinaryUsageAllowed") is True:
        return 0
    windows = [main.get(key) for key in ("primary", "secondary")]
    reset = _windows([
        (100 - value["usedPercent"], value.get("resetsAt"))
        for value in windows if isinstance(value, dict) and _number(value.get("usedPercent"))
    ], now)
    if reset and (snapshot.get("ordinaryUsageAllowed") is False or reason == "rate_limit_reached"):
        return reset
    if reset == 0 and "ordinaryUsageAllowed" not in snapshot and main.get("rateLimitReachedType", False) is None:
        return 0
    return None


def _codex_env(root, wolt):
    env = os.environ.copy()
    if RuntimeContext.from_env().isolation == "external":
        env.update(HOME=str(root / wolt), CODEX_HOME=str(root / wolt / ".codex"))
    home = Path(env.get("CODEX_HOME") or Path.home() / ".codex")
    if not home.is_dir():
        return None
    if any(env.get(name) for name in ("OPENAI_BASE_URL", "CODEX_API_KEY", "OPENAI_API_KEY")):
        return None
    configs = [home / "config.toml", *(parent / ".codex" / "config.toml"
                                    for parent in (root / wolt, *(root / wolt).parents))]
    for path in set(configs):
        try:
            with path.open("rb") as handle:
                config = tomllib.load(handle)
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            return None
        if any(key in config for key in ("model_providers", "profiles", "profile", "openai_base_url")):
            return None
        if config.get("model_provider", "openai") != "openai":
            return None
    return env


def _codex_rpc(env, cwd, timeout=4):
    """Read account metadata over stdio. Keep stdin open until both replies arrive."""
    end = time.monotonic() + timeout
    proc = subprocess.Popen(
        ["codex", "app-server", "--listen", "stdio://"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=cwd, env=env,
    )
    try:
        def send(*messages):
            proc.stdin.write(b"".join(json.dumps(message).encode() + b"\n" for message in messages))
            proc.stdin.flush()

        send({"id": 1, "method": "initialize", "params": {
            "clientInfo": {"name": "woltspace-wolf", "version": "1"},
        }})
        replies, buffer = {}, b""
        with selectors.DefaultSelector() as selector:
            selector.register(proc.stdout, selectors.EVENT_READ)
            while time.monotonic() < end and selector.select(max(0, end - time.monotonic())):
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk or len(buffer) > 1024 * 1024:
                    break
                buffer += chunk
                while b"\n" in buffer:
                    line, buffer = buffer.split(b"\n", 1)
                    response = json.loads(line)
                    ident = response.get("id")
                    if ident == 1 and isinstance(response.get("result"), dict) and 1 not in replies:
                        replies[1] = response["result"]
                        send({"method": "initialized"}, {"id": 2, "method": "account/rateLimits/read",
                                                        "params": {"excludeResetCreditDetails": True}},
                             {"id": 3, "method": "account/read", "params": {"refreshToken": False}})
                    elif ident in (2, 3):
                        replies[ident] = response.get("result") or {}
                if 2 in replies and 3 in replies:
                    return replies[3], replies[2]
        return {}, {}
    finally:
        proc.kill()
        proc.stdin.close()
        proc.stdout.close()
        proc.wait(timeout=1)


def observe(root, wolt, harness, model, now):
    if harness in PASSIVE:
        return _passive_observation(root, wolt, harness, model, now)
    # Codex-Spark uses a separate meter from the shared Codex quota.
    if harness != "codex" or not model or model == "gpt-5.3-codex-spark":
        return None
    try:
        env = _codex_env(root, wolt)
        if env is not None:
            return _codex_quota(*_codex_rpc(env, root / wolt), now)
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        pass
    return None
