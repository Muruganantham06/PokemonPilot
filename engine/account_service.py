import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone

import engine.history_store as history_store

_LOCK = threading.Lock()
MAX_VERIFY_ATTEMPTS = int(os.environ.get("POKEMONPILOT_MAX_VERIFY_ATTEMPTS", "5"))
VERIFY_LOCKOUT_SECONDS = int(os.environ.get("POKEMONPILOT_VERIFY_LOCKOUT_SEC", "300"))
VERIFICATION_REQUIRED_MSG = (
    "Welcome to PokémonPilot! Access verification is required before using the bot. "
    "Run /verify to activate your access."
)
EXEMPT_VERIFICATION_COMMANDS = {"verify", "help"}
ALL_BOT_COMMANDS = (
    "verify",
    "team-build",
    "team-analyze",
    "improve-team",
    "counter-team",
    "replay-analyze",
    "damage-calc",
    "pokemon",
    "formats",
    "my-teams",
    "import-team",
    "export-team",
    "account",
    "settings",
    "help",
    "server-settings",
    "server-roles",
    "server-commands",
    "server-info",
)


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _connect():
    history_store.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(history_store.DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            username TEXT NOT NULL DEFAULT '',
            email TEXT DEFAULT '',
            source TEXT NOT NULL DEFAULT 'discord_only',
            preferences_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS discord_links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            internal_user_id TEXT NOT NULL,
            discord_user_id TEXT NOT NULL UNIQUE,
            website_user_id TEXT UNIQUE,
            discord_username TEXT DEFAULT '',
            link_status TEXT NOT NULL DEFAULT 'discord_only',
            created_at TEXT NOT NULL,
            linked_at TEXT,
            last_sync_at TEXT,
            FOREIGN KEY (internal_user_id) REFERENCES users(id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS oauth_states (
            state TEXT PRIMARY KEY,
            discord_user_id TEXT DEFAULT '',
            website_user_id TEXT DEFAULT '',
            code_verifier TEXT NOT NULL,
            redirect_uri TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            used INTEGER NOT NULL DEFAULT 0
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS guild_configs (
            guild_id TEXT PRIMARY KEY,
            guild_name TEXT DEFAULT '',
            mode TEXT NOT NULL DEFAULT 'public',
            owner_restricted INTEGER NOT NULL DEFAULT 0,
            default_format TEXT NOT NULL DEFAULT 'gen9ou',
            allowed_role_ids_json TEXT NOT NULL DEFAULT '[]',
            allowed_channel_ids_json TEXT NOT NULL DEFAULT '[]',
            disabled_commands_json TEXT NOT NULL DEFAULT '[]',
            usage_count INTEGER NOT NULL DEFAULT 0,
            updated_by TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            actor_type TEXT NOT NULL,
            actor_id TEXT NOT NULL,
            guild_id TEXT DEFAULT '',
            action TEXT NOT NULL,
            status TEXT NOT NULL,
            details_json TEXT DEFAULT '{}'
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS discord_access_verifications (
            discord_user_id TEXT PRIMARY KEY,
            is_verified INTEGER NOT NULL DEFAULT 0,
            verified_at TEXT,
            verification_method TEXT NOT NULL DEFAULT '',
            failed_attempts INTEGER NOT NULL DEFAULT 0,
            lockout_until TEXT,
            passkey_digest TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        )
    """)
    # Non-destructive owner_user_id migration on existing shared tables
    for tbl in ("saved_teams", "battles"):
        exists = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (tbl,)
        ).fetchone()
        if exists:
            cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
            if "owner_user_id" not in cols:
                conn.execute(f"ALTER TABLE {tbl} ADD COLUMN owner_user_id TEXT NOT NULL DEFAULT ''")
    conn.commit()
    return conn


def _count_owner_records(conn, internal_user_id):
    teams = 0
    battles = 0
    if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='saved_teams'").fetchone():
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(saved_teams)").fetchall()}
        if "owner_user_id" in cols:
            teams = conn.execute("SELECT COUNT(*) FROM saved_teams WHERE owner_user_id = ?", (internal_user_id,)).fetchone()[0]
    if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='battles'").fetchone():
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(battles)").fetchall()}
        if "owner_user_id" in cols:
            battles = conn.execute("SELECT COUNT(*) FROM battles WHERE owner_user_id = ?", (internal_user_id,)).fetchone()[0]
    return int(teams), int(battles)


def log_audit(actor_type, actor_id, guild_id, action, status, details=None):
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                "INSERT INTO audit_logs (created_at, actor_type, actor_id, guild_id, action, status, details_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (_now_iso(), str(actor_type), str(actor_id), str(guild_id or ""), str(action), str(status), json.dumps(details or {})),
            )
            conn.commit()
        finally:
            conn.close()


def list_audit_logs(limit=50, guild_id=""):
    limit = max(1, min(200, int(limit or 50)))
    with _LOCK:
        conn = _connect()
        try:
            if guild_id:
                rows = conn.execute(
                    "SELECT * FROM audit_logs WHERE guild_id = ? ORDER BY id DESC LIMIT ?",
                    (str(guild_id), limit),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [
                {
                    "id": r["id"],
                    "created_at": r["created_at"],
                    "actor_type": r["actor_type"],
                    "actor_id": r["actor_id"],
                    "guild_id": r["guild_id"],
                    "action": r["action"],
                    "status": r["status"],
                    "details": json.loads(r["details_json"] or "{}"),
                }
                for r in rows
            ]
        finally:
            conn.close()


def get_or_create_discord_user(discord_user_id, discord_username=""):
    did = str(discord_user_id or "").strip()
    if not did:
        raise ValueError("discord_user_id is required.")
    now = _now_iso()
    with _LOCK:
        conn = _connect()
        try:
            link = conn.execute("SELECT * FROM discord_links WHERE discord_user_id = ?", (did,)).fetchone()
            if link:
                if discord_username and discord_username != link["discord_username"]:
                    conn.execute("UPDATE discord_links SET discord_username = ? WHERE discord_user_id = ?", (str(discord_username)[:80], did))
                    conn.commit()
                uid = link["internal_user_id"]
            else:
                uid = f"usr_{uuid.uuid4().hex}"
                conn.execute(
                    "INSERT INTO users (id, username, source, preferences_json, created_at, updated_at) VALUES (?, ?, 'discord_only', '{}', ?, ?)",
                    (uid, str(discord_username or f"discord-{did}")[:80], now, now),
                )
                conn.execute(
                    "INSERT INTO discord_links (internal_user_id, discord_user_id, website_user_id, discord_username, link_status, created_at) VALUES (?, ?, NULL, ?, 'discord_only', ?)",
                    (uid, did, str(discord_username or "")[:80], now),
                )
                conn.commit()
            user = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            link = conn.execute("SELECT * FROM discord_links WHERE discord_user_id = ?", (did,)).fetchone()
            ver = conn.execute("SELECT is_verified, verified_at, verification_method FROM discord_access_verifications WHERE discord_user_id = ?", (did,)).fetchone()
            t_cnt, b_cnt = _count_owner_records(conn, uid)
            return {
                "internal_user_id": uid,
                "discord_user_id": did,
                "discord_username": link["discord_username"],
                "website_user_id": link["website_user_id"],
                "link_status": link["link_status"],
                "is_verified": bool(ver["is_verified"]) if ver else False,
                "verified_at": ver["verified_at"] if ver else None,
                "verification_method": ver["verification_method"] if ver else "",
                "preferences": json.loads(user["preferences_json"] or "{}"),
                "created_at": link["created_at"],
                "linked_at": link["linked_at"],
                "last_sync_at": link["last_sync_at"],
                "saved_teams_count": t_cnt,
                "replays_count": b_cnt,
            }
        finally:
            conn.close()


def get_or_create_website_user(website_user_id, username="", email=""):
    wid = str(website_user_id or "").strip()
    if not wid:
        raise ValueError("website_user_id is required.")
    now = _now_iso()
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (wid,)).fetchone()
            if not row:
                conn.execute(
                    "INSERT INTO users (id, username, email, source, preferences_json, created_at, updated_at) VALUES (?, ?, ?, 'web', '{}', ?, ?)",
                    (wid, str(username or wid)[:80], str(email or "")[:120], now, now),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM users WHERE id = ?", (wid,)).fetchone()
            return {
                "internal_user_id": row["id"],
                "username": row["username"],
                "source": row["source"],
                "preferences": json.loads(row["preferences_json"] or "{}"),
            }
        finally:
            conn.close()


def create_oauth_state(discord_user_id="", website_user_id="", redirect_uri="", ttl_seconds=600):
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
    now_dt = datetime.now(timezone.utc)
    exp_dt = now_dt + timedelta(seconds=max(60, int(ttl_seconds)))
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                "INSERT INTO oauth_states (state, discord_user_id, website_user_id, code_verifier, redirect_uri, created_at, expires_at, used) VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
                (state, str(discord_user_id or ""), str(website_user_id or ""), verifier, str(redirect_uri or ""), now_dt.isoformat(), exp_dt.isoformat()),
            )
            conn.commit()
        finally:
            conn.close()
    return {
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "expires_at": exp_dt.isoformat(),
    }


def consume_oauth_state(state):
    st = str(state or "").strip()
    if not st:
        raise ValueError("Missing OAuth state.")
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM oauth_states WHERE state = ?", (st,)).fetchone()
            if not row:
                raise ValueError("Invalid OAuth state.")
            if row["used"]:
                raise ValueError("OAuth state has already been used.")
            exp = datetime.fromisoformat(row["expires_at"].replace("Z", "+00:00"))
            if datetime.now(timezone.utc) > exp:
                raise ValueError("OAuth state has expired.")
            conn.execute("UPDATE oauth_states SET used = 1 WHERE state = ?", (st,))
            conn.commit()
            return dict(row)
        finally:
            conn.close()


def preview_account_merge(discord_user_id, website_user_id):
    d_acc = get_or_create_discord_user(discord_user_id)
    w_acc = get_or_create_website_user(website_user_id)
    with _LOCK:
        conn = _connect()
        try:
            dt, db = _count_owner_records(conn, d_acc["internal_user_id"])
            wt, wb = _count_owner_records(conn, w_acc["internal_user_id"])
            return {
                "discord_user_id": d_acc["discord_user_id"],
                "website_user_id": w_acc["internal_user_id"],
                "discord_records": {"teams": dt, "replays": db},
                "website_records": {"teams": wt, "replays": wb},
                "requires_confirmation": (dt + db) > 0 and (wt + wb) > 0,
                "note": "Linking preserves all saved teams, replays, and preferences from both accounts without deleting records.",
            }
        finally:
            conn.close()


def link_discord_to_website(discord_user_id, website_user_id, discord_username="", confirmed=False):
    did = str(discord_user_id or "").strip()
    wid = str(website_user_id or "").strip()
    if not did or not wid:
        raise ValueError("Both discord_user_id and website_user_id are required.")
    d_acc = get_or_create_discord_user(did, discord_username=discord_username)
    get_or_create_website_user(wid)

    with _LOCK:
        conn = _connect()
        try:
            # Enforce unique 1:1 mapping — block hijacking
            existing_by_wid = conn.execute(
                "SELECT discord_user_id FROM discord_links WHERE website_user_id = ? AND discord_user_id != ?",
                (wid, did),
            ).fetchone()
            if existing_by_wid:
                raise ValueError("This PokémonPilot website account is already linked to another Discord account.")
            cur_link = conn.execute("SELECT * FROM discord_links WHERE discord_user_id = ?", (did,)).fetchone()
            if cur_link and cur_link["website_user_id"] and cur_link["website_user_id"] != wid and cur_link["link_status"] == "linked":
                raise ValueError("This Discord account is already linked to a different website account. Unlink first.")

            dt, db = _count_owner_records(conn, d_acc["internal_user_id"])
            wt, wb = _count_owner_records(conn, wid)
            if (dt + db) > 0 and (wt + wb) > 0 and not confirmed:
                raise ValueError("MERGE_CONFIRMATION_REQUIRED: Both accounts contain saved records. Confirm merge to preserve and combine them.")

            # Safely migrate Discord-only records to website_user_id (non-destructive!)
            old_uid = d_acc["internal_user_id"]
            if old_uid != wid:
                for tbl in ("saved_teams", "battles"):
                    if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone():
                        conn.execute(f"UPDATE {tbl} SET owner_user_id = ? WHERE owner_user_id = ?", (wid, old_uid))
                # Merge preferences (website keys win, discord keys fill gaps)
                w_row = conn.execute("SELECT preferences_json FROM users WHERE id = ?", (wid,)).fetchone()
                d_row = conn.execute("SELECT preferences_json FROM users WHERE id = ?", (old_uid,)).fetchone()
                merged_prefs = {
                    **json.loads((d_row["preferences_json"] if d_row else "{}") or "{}"),
                    **json.loads((w_row["preferences_json"] if w_row else "{}") or "{}"),
                }
                conn.execute("UPDATE users SET preferences_json = ?, source = 'linked', updated_at = ? WHERE id = ?", (json.dumps(merged_prefs), _now_iso(), wid))

            now = _now_iso()
            conn.execute(
                """
                UPDATE discord_links
                SET internal_user_id = ?, website_user_id = ?, discord_username = COALESCE(NULLIF(?, ''), discord_username),
                    link_status = 'linked', linked_at = ?, last_sync_at = ?
                WHERE discord_user_id = ?
                """,
                (wid, wid, str(discord_username or "")[:80], now, now, did),
            )
            conn.commit()
        finally:
            conn.close()
    log_audit("discord_user", did, "", "account_link", "ok", {"website_user_id": wid, "confirmed": bool(confirmed)})
    return get_or_create_discord_user(did)


def unlink_discord_account(discord_user_id, revoke=False):
    did = str(discord_user_id or "").strip()
    if not did:
        raise ValueError("discord_user_id is required.")
    now = _now_iso()
    new_status = "revoked" if revoke else "unlinked"
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM discord_links WHERE discord_user_id = ?", (did,)).fetchone()
            if not row:
                raise ValueError("Discord account not found.")
            # Preserve BOTH accounts' data intact! Give Discord account its own fresh pointer if needed
            new_uid = f"usr_{uuid.uuid4().hex}"
            conn.execute(
                "INSERT INTO users (id, username, source, preferences_json, created_at, updated_at) VALUES (?, ?, 'discord_only', '{}', ?, ?)",
                (new_uid, row["discord_username"] or f"discord-{did}", now, now),
            )
            conn.execute(
                "UPDATE discord_links SET internal_user_id = ?, website_user_id = NULL, link_status = ?, last_sync_at = ? WHERE discord_user_id = ?",
                (new_uid, new_status, now, did),
            )
            conn.commit()
        finally:
            conn.close()
    log_audit("discord_user", did, "", "account_revoke" if revoke else "account_unlink", "ok", {"data_preserved": True})
    return get_or_create_discord_user(did)


def sync_account(discord_user_id):
    acc = get_or_create_discord_user(discord_user_id)
    now = _now_iso()
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("UPDATE discord_links SET last_sync_at = ? WHERE discord_user_id = ?", (now, acc["discord_user_id"]))
            conn.commit()
        finally:
            conn.close()
    return get_or_create_discord_user(discord_user_id)


def update_user_preferences(discord_user_id, prefs):
    if not isinstance(prefs, dict):
        raise ValueError("Preferences must be a JSON object.")
    acc = get_or_create_discord_user(discord_user_id)
    allowed = {"default_format", "default_playstyle", "pokepaste_author", "notifications"}
    clean = {k: prefs[k] for k in allowed if k in prefs}
    merged = {**acc["preferences"], **clean}
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("UPDATE users SET preferences_json = ?, updated_at = ? WHERE id = ?", (json.dumps(merged), _now_iso(), acc["internal_user_id"]))
            conn.commit()
        finally:
            conn.close()
    return get_or_create_discord_user(discord_user_id)


def get_guild_config(guild_id):
    gid = str(guild_id or "").strip()
    if not gid:
        raise ValueError("guild_id is required.")
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM guild_configs WHERE guild_id = ?", (gid,)).fetchone()
            if not row:
                now = _now_iso()
                conn.execute(
                    "INSERT INTO guild_configs (guild_id, mode, created_at, updated_at) VALUES (?, 'public', ?, ?)",
                    (gid, now, now),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM guild_configs WHERE guild_id = ?", (gid,)).fetchone()
            return {
                "guild_id": row["guild_id"],
                "guild_name": row["guild_name"] or "",
                "mode": row["mode"],
                "owner_restricted": bool(row["owner_restricted"]),
                "default_format": row["default_format"] or "gen9ou",
                "allowed_role_ids": json.loads(row["allowed_role_ids_json"] or "[]"),
                "allowed_channel_ids": json.loads(row["allowed_channel_ids_json"] or "[]"),
                "disabled_commands": json.loads(row["disabled_commands_json"] or "[]"),
                "usage_count": int(row["usage_count"] or 0),
                "updated_by": row["updated_by"] or "",
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
        finally:
            conn.close()


def update_guild_config(guild_id, updates, actor_id=""):
    cfg = get_guild_config(guild_id)
    if not isinstance(updates, dict):
        raise ValueError("Updates must be a JSON object.")
    mode = str(updates.get("mode", cfg["mode"])).lower()
    if mode not in ("public", "private"):
        raise ValueError("mode must be 'public' or 'private'.")
    guild_name = str(updates.get("guild_name", cfg["guild_name"]))[:100]
    owner_restricted = 1 if updates.get("owner_restricted", cfg["owner_restricted"]) else 0
    default_format = str(updates.get("default_format", cfg["default_format"]))[:40]
    allowed_roles = [str(x).strip() for x in updates.get("allowed_role_ids", cfg["allowed_role_ids"]) if str(x).strip()]
    allowed_chans = [str(x).strip() for x in updates.get("allowed_channel_ids", cfg["allowed_channel_ids"]) if str(x).strip()]
    disabled_cmds = [str(x).strip().lower() for x in updates.get("disabled_commands", cfg["disabled_commands"]) if str(x).strip().lower() in ALL_BOT_COMMANDS]

    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                """
                UPDATE guild_configs
                SET guild_name = ?, mode = ?, owner_restricted = ?, default_format = ?,
                    allowed_role_ids_json = ?, allowed_channel_ids_json = ?, disabled_commands_json = ?,
                    updated_by = ?, updated_at = ?
                WHERE guild_id = ?
                """,
                (
                    guild_name, mode, owner_restricted, default_format,
                    json.dumps(allowed_roles), json.dumps(allowed_chans), json.dumps(disabled_cmds),
                    str(actor_id or ""), _now_iso(), str(guild_id),
                ),
            )
            conn.commit()
        finally:
            conn.close()
    log_audit("guild_admin", actor_id or "unknown", guild_id, "guild_config_update", "ok", {"mode": mode, "owner_restricted": bool(owner_restricted)})
    return get_guild_config(guild_id)


def record_guild_usage(guild_id):
    if not guild_id:
        return
    get_guild_config(guild_id)
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("UPDATE guild_configs SET usage_count = usage_count + 1, updated_at = ? WHERE guild_id = ?", (_now_iso(), str(guild_id)))
            conn.commit()
        finally:
            conn.close()


# ==========================================================================
# ONE-TIME PASSKEY ACCESS VERIFICATION (NEVER STORES OR LOGS PLAINTEXT!)
# ==========================================================================

def _normalize_passkey(value):
    return str(value or "").strip().upper()


def _hash_passkey_for_storage(normalized_key):
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", normalized_key.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def _constant_time_passkey_match(submitted_norm, configured_norm):
    """Compare SHA-256 digests in constant time to prevent timing side-channels."""
    if not configured_norm or not submitted_norm:
        return False
    a = hashlib.sha256(submitted_norm.encode("utf-8")).digest()
    b = hashlib.sha256(configured_norm.encode("utf-8")).digest()
    return hmac.compare_digest(a, b)


def get_verification_status(discord_user_id):
    did = str(discord_user_id or "").strip()
    if not did:
        raise ValueError("discord_user_id is required.")
    now_dt = datetime.now(timezone.utc)
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT is_verified, verified_at, verification_method, failed_attempts, lockout_until FROM discord_access_verifications WHERE discord_user_id = ?",
                (did,),
            ).fetchone()
        finally:
            conn.close()
    if not row:
        return {
            "discord_user_id": did,
            "is_verified": False,
            "verified_at": None,
            "verification_method": "",
            "failed_attempts": 0,
            "locked_out": False,
            "retry_after": 0,
        }
    locked_out = False
    retry_after = 0
    if row["lockout_until"]:
        try:
            exp = datetime.fromisoformat(str(row["lockout_until"]).replace("Z", "+00:00"))
            if now_dt < exp:
                locked_out = True
                retry_after = max(1, int((exp - now_dt).total_seconds()))
        except ValueError:
            pass
    return {
        "discord_user_id": did,
        "is_verified": bool(row["is_verified"]),
        "verified_at": row["verified_at"],
        "verification_method": row["verification_method"] or "",
        "failed_attempts": int(row["failed_attempts"] or 0),
        "locked_out": locked_out,
        "retry_after": retry_after,
    }


def is_discord_user_verified(discord_user_id):
    did = str(discord_user_id or "").strip()
    if not did:
        return False
    return bool(get_verification_status(did)["is_verified"])


def verify_discord_passkey(discord_user_id, submitted_passkey, discord_username="", guild_id=""):
    """
    One-time case-insensitive passkey check backed by POKEMONPILOT_ACCESS_PASSKEY env var.
    NEVER logs, returns, or stores the submitted or configured passkey.
    Returns (ok: bool, status_code: int, payload: dict).
    """
    did = str(discord_user_id or "").strip()
    if not did:
        return False, 400, {"error": "discord_user_id is required."}

    # Ensure Discord identity record exists without altering linked website accounts
    get_or_create_discord_user(did, discord_username=discord_username)

    cur_status = get_verification_status(did)
    if cur_status["is_verified"]:
        return True, 200, {
            "verified": True,
            "already_verified": True,
            "verified_at": cur_status["verified_at"],
            "verification_method": cur_status["verification_method"],
            "message": "Your Discord account is already verified! You do not need to enter a passkey again.",
        }

    if cur_status["locked_out"]:
        log_audit("discord_user", did, guild_id, "passkey_verify", "locked", {"retry_after": cur_status["retry_after"]})
        return False, 429, {
            "verified": False,
            "locked_out": True,
            "retry_after": cur_status["retry_after"],
            "error": f"Too many failed attempts. Please wait {cur_status['retry_after']}s before trying again.",
        }

    configured_raw = os.environ.get("POKEMONPILOT_ACCESS_PASSKEY", "")
    configured_norm = _normalize_passkey(configured_raw)
    if not configured_norm:
        log_audit("discord_user", did, guild_id, "passkey_verify", "unconfigured", {})
        return False, 503, {
            "verified": False,
            "error": "Access verification is not configured on the server yet. Ask the bot owner to set POKEMONPILOT_ACCESS_PASSKEY.",
        }

    submitted_norm = _normalize_passkey(submitted_passkey)
    matched = _constant_time_passkey_match(submitted_norm, configured_norm)
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()

    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT failed_attempts FROM discord_access_verifications WHERE discord_user_id = ?",
                (did,),
            ).fetchone()
            if matched:
                digest = _hash_passkey_for_storage(configured_norm)
                conn.execute(
                    """
                    INSERT INTO discord_access_verifications
                        (discord_user_id, is_verified, verified_at, verification_method, failed_attempts, lockout_until, passkey_digest, updated_at)
                    VALUES (?, 1, ?, 'passkey', 0, NULL, ?, ?)
                    ON CONFLICT(discord_user_id) DO UPDATE SET
                        is_verified = 1,
                        verified_at = COALESCE(discord_access_verifications.verified_at, excluded.verified_at),
                        verification_method = 'passkey',
                        failed_attempts = 0,
                        lockout_until = NULL,
                        passkey_digest = excluded.passkey_digest,
                        updated_at = excluded.updated_at
                    """,
                    (did, now_iso, digest, now_iso),
                )
                conn.commit()
                result_code = 200
                payload = {
                    "verified": True,
                    "already_verified": False,
                    "verified_at": now_iso,
                    "verification_method": "passkey",
                    "message": "Access verified! Your PokémonPilot bot access is now permanently activated.",
                }
                audit_status = "ok"
                audit_details = {"method": "passkey"}
            else:
                attempts = int(row["failed_attempts"] if row else 0) + 1
                lock_iso = None
                locked = False
                if attempts >= MAX_VERIFY_ATTEMPTS:
                    lock_dt = now_dt + timedelta(seconds=VERIFY_LOCKOUT_SECONDS)
                    lock_iso = lock_dt.isoformat()
                    locked = True
                conn.execute(
                    """
                    INSERT INTO discord_access_verifications
                        (discord_user_id, is_verified, verified_at, verification_method, failed_attempts, lockout_until, passkey_digest, updated_at)
                    VALUES (?, 0, NULL, '', ?, ?, '', ?)
                    ON CONFLICT(discord_user_id) DO UPDATE SET
                        failed_attempts = excluded.failed_attempts,
                        lockout_until = excluded.lockout_until,
                        updated_at = excluded.updated_at
                    """,
                    (did, attempts, lock_iso, now_iso),
                )
                conn.commit()
                if locked:
                    result_code = 429
                    payload = {
                        "verified": False,
                        "locked_out": True,
                        "retry_after": VERIFY_LOCKOUT_SECONDS,
                        "error": f"Too many incorrect attempts. Verification locked for {VERIFY_LOCKOUT_SECONDS // 60} minutes.",
                    }
                    audit_status = "locked"
                else:
                    remaining = max(0, MAX_VERIFY_ATTEMPTS - attempts)
                    result_code = 403
                    payload = {
                        "verified": False,
                        "remaining_attempts": remaining,
                        "error": f"Invalid passkey. Please try again ({remaining} attempt{'s' if remaining != 1 else ''} left before temporary lockout).",
                    }
                    audit_status = "denied"
                audit_details = {"failed_attempts": attempts, "locked": locked}
        finally:
            conn.close()

    log_audit("discord_user", did, guild_id, "passkey_verify", audit_status, audit_details)
    return matched, result_code, payload
