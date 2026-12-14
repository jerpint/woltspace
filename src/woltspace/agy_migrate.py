"""One-shot container-boot migration for per-wolt Antigravity homes.

Copies each wolt's owned Antigravity conversations from the shared
`<wolts_dir>/.gemini/antigravity-cli` into `<wolt>/.gemini/antigravity-cli`
and seeds the wolt's login/config once. Never modifies the shared folder.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import sqlite3
import tempfile
from collections import defaultdict
from pathlib import Path

_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_SQLITE_COMPANIONS = ("-wal", "-shm", "-journal")
_STAGING_DIR_NAME = ".woltspace-migrate"


def _sha256_and_size(path: Path) -> tuple[int, str]:
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            h.update(chunk)
    return size, h.hexdigest()


def _is_inside_wolt(path: Path, wolt_real: Path) -> bool:
    resolved = path.resolve()
    return resolved == wolt_real or wolt_real in resolved.parents


def _ensure_real_dir(path: Path, wolt_real: Path, mode: int = 0o700) -> None:
    if not _is_inside_wolt(path.parent, wolt_real):
        raise ValueError(f"parent resolves outside wolt: {path.parent}")
    if path.is_symlink():
        path.unlink()
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, mode)


def _ensure_gitignore(directory: Path) -> None:
    gi = directory / ".gitignore"
    if not gi.exists() and not gi.is_symlink():
        gi.write_text("*\n", encoding="utf-8")


def _seed_file_once(src: Path, dst: Path, mode: int = 0o600) -> bool:
    if dst.exists() or dst.is_symlink() or not src.is_file():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(dst.parent), prefix=".seed.")
    tmp_path = Path(tmp_name)
    try:
        os.close(fd)
        shutil.copyfile(src, tmp_path)
        os.chmod(tmp_path, mode)
        try:
            os.link(tmp_path, dst)
        except FileExistsError:
            return False
        except OSError:
            if dst.exists():
                return False
            os.replace(tmp_path, dst)
            return True
        return True
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def seed_wolt_agy_home(wolt_dir: Path, seed_gemini: Path) -> None:
    """Ensure real per-wolt agy dirs (700), .gitignore, and one-time seed files."""
    wolt_real = wolt_dir.resolve()
    seed_real = seed_gemini.resolve()
    gemini_dir = wolt_dir / ".gemini"
    cli_dir = gemini_dir / "antigravity-cli"
    cfg_parent = wolt_dir / ".config"
    cfg_dir = cfg_parent / "antigravity"

    if cfg_parent.is_symlink():
        raise ValueError(f"refusing symlinked .config under {wolt_dir}")
    if gemini_dir.is_symlink() and gemini_dir.resolve() != seed_real:
        raise ValueError(f"refusing non-legacy .gemini symlink under {wolt_dir}")
    if cfg_dir.is_symlink() and cfg_dir.resolve() != (seed_real / "antigravity-config").resolve():
        raise ValueError(f"refusing non-legacy .config/antigravity symlink under {wolt_dir}")

    _ensure_real_dir(gemini_dir, wolt_real, 0o700)
    _ensure_real_dir(cli_dir, wolt_real, 0o700)
    _ensure_real_dir(cfg_dir, wolt_real, 0o700)

    _ensure_gitignore(gemini_dir)
    _ensure_gitignore(cfg_dir)

    _seed_file_once(
        seed_gemini / "antigravity-cli" / "antigravity-oauth-token",
        cli_dir / "antigravity-oauth-token",
        0o600,
    )
    _seed_file_once(
        seed_gemini / "antigravity-cli" / "settings.json",
        cli_dir / "settings.json",
        0o600,
    )
    _seed_file_once(
        seed_gemini / "config" / "config.json",
        gemini_dir / "config" / "config.json",
        0o600,
    )
    onboarding_src = seed_gemini / "antigravity-cli" / "cache" / "onboarding.json"
    onboarding_dst = cli_dir / "cache" / "onboarding.json"
    if not onboarding_dst.exists() and not onboarding_dst.is_symlink() and onboarding_src.is_file():
        _ensure_real_dir(cli_dir / "cache", wolt_real, 0o700)
        _seed_file_once(onboarding_src, onboarding_dst, 0o600)


def _read_owned_conversations(lodge_db: Path) -> tuple[dict[str, list[str]], set[str]] | None:
    """Return ({wolt_name: [cid, ...]}, multi_owner_cids) or None if lodge.db unreadable."""
    if not lodge_db.is_file():
        print(f"agy-migrate: lodge.db not found at {lodge_db}; skipped")
        return None
    owners_by_cid: dict[str, set[str]] = defaultdict(set)
    try:
        conn = sqlite3.connect(f"file:{lodge_db}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        print(f"agy-migrate: lodge.db unreadable ({exc}); skipped")
        return None
    try:
        cur = conn.execute(
            "SELECT wolt, harness_session_id FROM sessions "
            "WHERE harness = 'antigravity' "
            "AND wolt IS NOT NULL AND wolt != '' "
            "AND harness_session_id IS NOT NULL AND harness_session_id != ''"
        )
        for wolt, cid in cur.fetchall():
            if not isinstance(wolt, str) or not isinstance(cid, str):
                continue
            cid_str = cid.strip()
            wolt_str = wolt.strip()
            if not _UUID_RE.match(cid_str):
                continue
            owners_by_cid[cid_str].add(wolt_str)
    except sqlite3.Error as exc:
        print(f"agy-migrate: lodge.db unreadable ({exc}); skipped")
        return None
    finally:
        conn.close()

    by_wolt: dict[str, list[str]] = defaultdict(list)
    multi_owner: set[str] = set()
    for cid, owners in sorted(owners_by_cid.items()):
        if len(owners) == 1:
            owner = next(iter(owners))
            by_wolt[owner].append(cid)
        elif len(owners) > 1:
            multi_owner.add(cid)
    return dict(by_wolt), multi_owner


def _is_valid_wolt_dir(wolts_dir: Path, wolt_name: str) -> Path | None:
    if not wolt_name or wolt_name.startswith(".") or "/" in wolt_name or "\\" in wolt_name:
        return None
    wolt_dir = wolts_dir / wolt_name
    if wolt_dir.is_symlink() or not wolt_dir.is_dir():
        return None
    if not (wolt_dir / "wolt" / "wolt.json").is_file():
        return None
    return wolt_dir


def _copy_and_verify_file(src: Path, dst: Path) -> bool:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    return _sha256_and_size(src) == _sha256_and_size(dst)


def _copy_and_verify_tree(src_dir: Path, dst_dir: Path) -> bool:
    dst_dir.mkdir(parents=True, exist_ok=True)
    for root, dirs, files in os.walk(src_dir):
        rel_root = Path(root).relative_to(src_dir)
        target_root = dst_dir / rel_root
        target_root.mkdir(parents=True, exist_ok=True)
        for d in dirs:
            (target_root / d).mkdir(parents=True, exist_ok=True)
        for fname in files:
            src_file = Path(root) / fname
            if src_file.is_symlink() or not src_file.is_file():
                continue
            if not _copy_and_verify_file(src_file, target_root / fname):
                return False
    return True


def _fold_staged_sqlite(staged_db: Path, folded_db: Path) -> bool:
    src_conn = sqlite3.connect(str(staged_db))
    dst_conn = sqlite3.connect(str(folded_db))
    try:
        src_conn.backup(dst_conn)
        rows = dst_conn.execute("PRAGMA quick_check").fetchall()
        return rows == [("ok",)]
    except sqlite3.DatabaseError:
        return False
    finally:
        dst_conn.close()
        src_conn.close()


def _move_without_overwrite(src: Path, dst: Path) -> None:
    if dst.exists() or dst.is_symlink():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    os.replace(src, dst)


def _migrate_one_chat(src_cli: Path, dst_cli: Path, cid: str) -> str:
    """Copy and verify one conversation into dst_cli. Returns 'copied', 'exists', 'missing', or 'failed'."""
    src_db = src_cli / "conversations" / f"{cid}.db"
    dst_db = dst_cli / "conversations" / f"{cid}.db"
    if dst_db.exists():
        return "exists"
    if not src_db.is_file():
        return "missing"

    staging = dst_cli / _STAGING_DIR_NAME / cid
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)

    try:
        staged_conv_dir = staging / "conversations"
        staged_db = staged_conv_dir / f"{cid}.db"
        if not _copy_and_verify_file(src_db, staged_db):
            return "failed"

        companions_present = False
        for suffix in _SQLITE_COMPANIONS:
            comp_src = src_cli / "conversations" / f"{cid}.db{suffix}"
            if comp_src.is_file():
                companions_present = True
                if not _copy_and_verify_file(comp_src, staged_conv_dir / f"{cid}.db{suffix}"):
                    return "failed"

        final_staged_db = staged_db
        if companions_present:
            folded_db = staged_conv_dir / f"{cid}.folded.db"
            if not _fold_staged_sqlite(staged_db, folded_db):
                return "failed"
            # Remove un-folded copy and companions so no -wal/-shm enters the wolt.
            for suffix in ("", *_SQLITE_COMPANIONS):
                p = staged_conv_dir / f"{cid}.db{suffix}"
                if p.exists():
                    p.unlink()
            final_staged_db = folded_db

        # Copy brain/<id>/ if present
        src_brain = src_cli / "brain" / cid
        staged_brain = staging / "brain" / cid
        if src_brain.is_dir() and not src_brain.is_symlink():
            if not _copy_and_verify_tree(src_brain, staged_brain):
                return "failed"

        # Copy annotations/<id>* if present
        src_ann_dir = src_cli / "annotations"
        staged_ann_dir = staging / "annotations"
        ann_names: list[str] = []
        if src_ann_dir.is_dir():
            for entry in sorted(src_ann_dir.iterdir()):
                if not entry.name.startswith(cid) or entry.is_symlink():
                    continue
                if entry.is_dir():
                    if not _copy_and_verify_tree(entry, staged_ann_dir / entry.name):
                        return "failed"
                    ann_names.append(entry.name)
                elif entry.is_file():
                    if not _copy_and_verify_file(entry, staged_ann_dir / entry.name):
                        return "failed"
                    ann_names.append(entry.name)

        # Move pieces into place; conversations/<id>.db goes LAST as the done marker.
        if staged_brain.exists():
            _move_without_overwrite(staged_brain, dst_cli / "brain" / cid)
        for name in ann_names:
            _move_without_overwrite(staged_ann_dir / name, dst_cli / "annotations" / name)
        _move_without_overwrite(final_staged_db, dst_db)
        return "copied"
    except Exception:
        return "failed"
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def migrate_agy_homes(wolts_dir: Path, seed_gemini: Path | None = None) -> dict[str, tuple[int, int]]:
    """Run one-shot per-wolt Antigravity migration. Never raises."""
    results: dict[str, tuple[int, int]] = {}
    try:
        seed = seed_gemini or (wolts_dir / ".gemini")
        src_cli = seed / "antigravity-cli"
        lodge_db = wolts_dir / ".space" / "lodge.db"
        parsed = _read_owned_conversations(lodge_db)
        if parsed is None:
            return results
        by_wolt, multi_owner = parsed

        owned_cids = {cid for cids in by_wolt.values() for cid in cids}
        conv_dir = src_cli / "conversations"
        no_owner = 0
        if conv_dir.is_dir():
            for entry in conv_dir.iterdir():
                if entry.suffix == ".db" and entry.is_file():
                    if entry.stem not in owned_cids:
                        no_owner += 1

        if not by_wolt:
            if no_owner:
                print(f"agy-migrate: no_owner={no_owner} (multi_owner={len(multi_owner)})")
            return results

        for wolt_name, cids in sorted(by_wolt.items()):
            wolt_dir = _is_valid_wolt_dir(wolts_dir, wolt_name)
            if wolt_dir is None:
                continue
            try:
                seed_wolt_agy_home(wolt_dir, seed)
                dst_cli = wolt_dir / ".gemini" / "antigravity-cli"
                # Clear only our staging folder at start of this wolt's run.
                staging_root = dst_cli / _STAGING_DIR_NAME
                if staging_root.exists():
                    shutil.rmtree(staging_root, ignore_errors=True)

                copied = 0
                already_there = 0
                failed = 0
                missing = 0
                for cid in cids:
                    status = _migrate_one_chat(src_cli, dst_cli, cid)
                    if status == "copied":
                        copied += 1
                    elif status == "exists":
                        already_there += 1
                    elif status == "missing":
                        missing += 1
                    else:
                        failed += 1

                if staging_root.exists():
                    shutil.rmtree(staging_root, ignore_errors=True)

                results[wolt_name] = (copied, already_there + missing + failed)
                print(
                    f"agy-migrate: {wolt_name} copied={copied} "
                    f"already_there={already_there} failed={failed} missing={missing}"
                )
            except Exception as exc:
                print(f"agy-migrate: {wolt_name} error: {exc}")

        if no_owner:
            print(f"agy-migrate: no_owner={no_owner} (multi_owner={len(multi_owner)})")
    except Exception as exc:
        print(f"agy-migrate: skipped due to error: {exc}")
    return results
