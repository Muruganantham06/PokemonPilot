"""Online PvP Arena account store, scrypt password hashing, sessions, Elo ratings & match history."""

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import engine.history_store as history_store

_LOCK = threading.Lock()
_AUTH_RL = defaultdict(deque)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,20}$")
SESSION_DAYS = 14
RANK_TIERS = (
    (1800, "Grandmaster"),
    (1600, "Master"),
    (1450, "Diamond"),
    (1300, "Platinum"),
    (1180, "Gold"),
    (1080, "Silver"),
    (0, "Bronze"),
)


def _now_dt():
    return datetime.now(timezone.utc)


def _now_iso():
    return _now_dt().isoformat()


def _rank_for_rating(rating):
    r = int(rating or 1000)
    for floor, label in RANK_TIERS:
        if r >= floor:
            return label
    return "Bronze"


def _connect():
    history_store.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(history_store.DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS pvp_accounts (
            id TEXT PRIMARY KEY,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            email TEXT DEFAULT '',
            password_hash TEXT NOT NULL,
            rating INTEGER NOT NULL DEFAULT 1000,
            peak_rating INTEGER NOT NULL DEFAULT 1000,
            wins INTEGER NOT NULL DEFAULT 0,
            losses INTEGER NOT NULL DEFAULT 0,
            ties INTEGER NOT NULL DEFAULT 0,
            streak INTEGER NOT NULL DEFAULT 0,
            matches_played INTEGER NOT NULL DEFAULT 0,
            recent_results_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            last_login_at TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS pvp_sessions (
            token_hash TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (account_id) REFERENCES pvp_accounts(id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS pvp_reset_tokens (
            token_hash TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            used INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (account_id) REFERENCES pvp_accounts(id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS pvp_matches (
            match_id TEXT PRIMARY KEY,
            format TEXT NOT NULL,
            mode TEXT NOT NULL DEFAULT 'ranked',
            p1_account_id TEXT NOT NULL,
            p1_username TEXT NOT NULL,
            p1_rating_before INTEGER NOT NULL,
            p1_rating_after INTEGER NOT NULL,
            p2_account_id TEXT NOT NULL,
            p2_username TEXT NOT NULL,
            p2_rating_before INTEGER NOT NULL,
            p2_rating_after INTEGER NOT NULL,
            winner_side TEXT DEFAULT '',
            winner_username TEXT DEFAULT '',
            result_reason TEXT DEFAULT 'battle',
            turns INTEGER NOT NULL DEFAULT 0,
            duration_sec INTEGER NOT NULL DEFAULT 0,
            battle_log_json TEXT NOT NULL DEFAULT '[]',
            raw_protocol TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS pvp_user_teams (
            team_id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            name TEXT NOT NULL,
            format TEXT NOT NULL DEFAULT 'gen9ou',
            team_json TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (account_id) REFERENCES pvp_accounts(id)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pvp_user_teams_acc ON pvp_user_teams(account_id)")
    conn.commit()
    return conn


def hash_password(password):
    """Memory-hard scrypt password hash (zero native wheels, works on Windows & Render Docker)."""
    pw = str(password or "").encode("utf-8")
    salt = secrets.token_bytes(16)
    n, r, p = 16384, 8, 1
    dk = hashlib.scrypt(pw, salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${dk.hex()}"


def verify_password(password, stored_hash):
    try:
        scheme, n_s, r_s, p_s, salt_hex, dk_hex = str(stored_hash or "").split("$")
        if scheme != "scrypt":
            return False
        dk = hashlib.scrypt(
            str(password or "").encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=32,
        )
        return hmac.compare_digest(dk.hex(), dk_hex)
    except Exception:
        return False


def _token_hash(token):
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


def check_auth_rate_limit(key, limit=12, window=60.0):
    now = time.monotonic()
    with _LOCK:
        dq = _AUTH_RL[str(key or "anon")]
        cutoff = now - window
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if len(dq) >= limit:
            return False, max(1, int(window - (now - dq[0])))
        dq.append(now)
        return True, 0


def reset_auth_rate_limits():
    with _LOCK:
        _AUTH_RL.clear()


def _public_account(row):
    mp = int(row["matches_played"] or 0)
    wins = int(row["wins"] or 0)
    rating = int(row["rating"] or 1000)
    return {
        "id": row["id"],
        "username": row["username"],
        "rating": rating,
        "peak_rating": int(row["peak_rating"] or rating),
        "rank": _rank_for_rating(rating),
        "wins": wins,
        "losses": int(row["losses"] or 0),
        "ties": int(row["ties"] or 0),
        "streak": int(row["streak"] or 0),
        "matches_played": mp,
        "win_rate": round((wins / mp) * 100, 1) if mp else 0.0,
        "recent_results": json.loads(row["recent_results_json"] or "[]"),
        "created_at": row["created_at"],
        "last_login_at": row["last_login_at"],
    }


def _issue_session(conn, account_id):
    raw_token = secrets.token_urlsafe(32)
    now_dt = _now_dt()
    exp_dt = now_dt + timedelta(days=SESSION_DAYS)
    conn.execute(
        "INSERT INTO pvp_sessions (token_hash, account_id, created_at, expires_at, revoked) VALUES (?, ?, ?, ?, 0)",
        (_token_hash(raw_token), account_id, now_dt.isoformat(), exp_dt.isoformat()),
    )
    return raw_token, exp_dt.isoformat()


def register_account(username, password, confirm_password="", email=""):
    uname = str(username or "").strip()
    if not USERNAME_RE.match(uname):
        raise ValueError("Username must be 3–20 characters (letters, numbers, _, ., -).")
    pw = str(password or "")
    if len(pw) < 6:
        raise ValueError("Password must be at least 6 characters.")
    if confirm_password and pw != str(confirm_password):
        raise ValueError("Passwords do not match.")

    aid = f"pvp_{uuid.uuid4().hex}"
    now = _now_iso()
    pw_hash = hash_password(pw)
    with _LOCK:
        conn = _connect()
        try:
            exists = conn.execute("SELECT id FROM pvp_accounts WHERE username = ? COLLATE NOCASE", (uname,)).fetchone()
            if exists:
                raise ValueError("That Arena username is already taken.")
            conn.execute(
                """
                INSERT INTO pvp_accounts (id, username, email, password_hash, rating, peak_rating, created_at, last_login_at)
                VALUES (?, ?, ?, ?, 1000, 1000, ?, ?)
                """,
                (aid, uname, str(email or "").strip()[:120], pw_hash, now, now),
            )
            token, exp = _issue_session(conn, aid)
            conn.commit()
            row = conn.execute("SELECT * FROM pvp_accounts WHERE id = ?", (aid,)).fetchone()
            return {"account": _public_account(row), "token": token, "expires_at": exp}
        finally:
            conn.close()


def login_account(username, password):
    uname = str(username or "").strip()
    pw = str(password or "")
    if not uname or not pw:
        raise ValueError("Username and password are required.")
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM pvp_accounts WHERE username = ? COLLATE NOCASE", (uname,)).fetchone()
            if not row or not verify_password(pw, row["password_hash"]):
                raise ValueError("Invalid username or password.")
            now = _now_iso()
            conn.execute("UPDATE pvp_accounts SET last_login_at = ? WHERE id = ?", (now, row["id"]))
            token, exp = _issue_session(conn, row["id"])
            conn.commit()
            row = conn.execute("SELECT * FROM pvp_accounts WHERE id = ?", (row["id"],)).fetchone()
            return {"account": _public_account(row), "token": token, "expires_at": exp}
        finally:
            conn.close()


def get_account_by_token(token):
    if not token:
        return None
    th = _token_hash(token)
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute(
                """
                SELECT a.*, s.expires_at, s.revoked
                FROM pvp_sessions s
                JOIN pvp_accounts a ON a.id = s.account_id
                WHERE s.token_hash = ?
                """,
                (th,),
            ).fetchone()
            if not row or row["revoked"]:
                return None
            exp = datetime.fromisoformat(str(row["expires_at"]).replace("Z", "+00:00"))
            if _now_dt() > exp:
                return None
            return _public_account(row)
        finally:
            conn.close()


def logout_token(token):
    if not token:
        return
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("UPDATE pvp_sessions SET revoked = 1 WHERE token_hash = ?", (_token_hash(token),))
            conn.commit()
        finally:
            conn.close()


def create_password_reset_token(username):
    uname = str(username or "").strip()
    if not uname:
        raise ValueError("Username is required.")
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT id, email FROM pvp_accounts WHERE username = ? COLLATE NOCASE", (uname,)).fetchone()
            if not row:
                # Never reveal account existence in production; return honest generic notice
                return {"requested": True, "message": "If that Arena account exists, a reset token has been generated."}
            raw = secrets.token_urlsafe(18)
            exp = (_now_dt() + timedelta(minutes=20)).isoformat()
            conn.execute(
                "INSERT INTO pvp_reset_tokens (token_hash, account_id, expires_at, used) VALUES (?, ?, ?, 0)",
                (_token_hash(raw), row["id"], exp),
            )
            conn.commit()
            out = {
                "requested": True,
                "expires_at": exp,
                "message": "Reset token generated (valid 20 minutes).",
            }
            # In local dev/testing without SMTP configured, return token only if explicitly enabled
            if os.environ.get("POKEMONPILOT_ALLOW_DEV_RESET_TOKEN", "0") == "1":
                out["dev_reset_token"] = raw
            return out
        finally:
            conn.close()


def confirm_password_reset(reset_token, new_password):
    pw = str(new_password or "")
    if len(pw) < 6:
        raise ValueError("New password must be at least 6 characters.")
    th = _token_hash(reset_token)
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM pvp_reset_tokens WHERE token_hash = ?", (th,)).fetchone()
            if not row or row["used"]:
                raise ValueError("Invalid or already-used reset token.")
            exp = datetime.fromisoformat(str(row["expires_at"]).replace("Z", "+00:00"))
            if _now_dt() > exp:
                raise ValueError("Reset token has expired.")
            conn.execute("UPDATE pvp_accounts SET password_hash = ? WHERE id = ?", (hash_password(pw), row["account_id"]))
            conn.execute("UPDATE pvp_reset_tokens SET used = 1 WHERE token_hash = ?", (th,))
            conn.execute("UPDATE pvp_sessions SET revoked = 1 WHERE account_id = ?", (row["account_id"],))
            conn.commit()
            return {"reset": True, "message": "Password updated! Please log in with your new password."}
        finally:
            conn.close()


def calculate_elo(rating_a, rating_b, score_a, games_a=0, games_b=0):
    """Standard Elo update (K=32 provisional <30 matches, K=24 established, floor 100)."""
    exp_a = 1.0 / (1.0 + 10 ** ((rating_b - rating_a) / 400.0))
    exp_b = 1.0 - exp_a
    ka = 32 if games_a < 30 else 24
    kb = 32 if games_b < 30 else 24
    new_a = max(100, int(round(rating_a + ka * (score_a - exp_a))))
    new_b = max(100, int(round(rating_b + kb * ((1.0 - score_a) - exp_b))))
    return new_a, new_b


def record_completed_match(
    match_id,
    format_id,
    mode,
    p1_account_id,
    p2_account_id,
    winner_side,
    result_reason="battle",
    turns=0,
    duration_sec=0,
    battle_log=None,
    raw_protocol="",
):
    """Persist a completed PvP match and update Elo ratings atomically (ranked only)."""
    now = _now_iso()
    with _LOCK:
        conn = _connect()
        try:
            existing = conn.execute("SELECT match_id FROM pvp_matches WHERE match_id = ?", (match_id,)).fetchone()
            if existing:
                return None
            r1 = conn.execute("SELECT * FROM pvp_accounts WHERE id = ?", (p1_account_id,)).fetchone()
            r2 = conn.execute("SELECT * FROM pvp_accounts WHERE id = ?", (p2_account_id,)).fetchone()
            if not r1 or not r2:
                return None

            p1_before = int(r1["rating"])
            p2_before = int(r2["rating"])
            if winner_side == "p1":
                s1 = 1.0
                w_name = r1["username"]
            elif winner_side == "p2":
                s1 = 0.0
                w_name = r2["username"]
            else:
                s1 = 0.5
                w_name = "Tie"

            if mode == "ranked" and result_reason != "aborted":
                p1_after, p2_after = calculate_elo(p1_before, p2_before, s1, r1["matches_played"], r2["matches_played"])
            else:
                p1_after, p2_after = p1_before, p2_before

            for row, is_p1, after_r in ((r1, True, p1_after), (r2, False, p2_after)):
                won = (winner_side == "p1" and is_p1) or (winner_side == "p2" and not is_p1)
                tied = winner_side not in ("p1", "p2")
                wins = int(row["wins"]) + (1 if won else 0)
                losses = int(row["losses"]) + (1 if (not won and not tied) else 0)
                ties = int(row["ties"]) + (1 if tied else 0)
                streak = (int(row["streak"]) + 1 if int(row["streak"]) >= 0 else 1) if won else (0 if tied else (int(row["streak"]) - 1 if int(row["streak"]) <= 0 else -1))
                peak = max(int(row["peak_rating"]), after_r)
                mp = int(row["matches_played"]) + 1
                rec = json.loads(row["recent_results_json"] or "[]")
                rec.insert(0, "W" if won else ("T" if tied else "L"))
                rec = rec[:10]
                conn.execute(
                    """
                    UPDATE pvp_accounts
                    SET rating = ?, peak_rating = ?, wins = ?, losses = ?, ties = ?, streak = ?, matches_played = ?, recent_results_json = ?
                    WHERE id = ?
                    """,
                    (after_r, peak, wins, losses, ties, streak, mp, json.dumps(rec), row["id"]),
                )

            conn.execute(
                """
                INSERT INTO pvp_matches (
                    match_id, format, mode, p1_account_id, p1_username, p1_rating_before, p1_rating_after,
                    p2_account_id, p2_username, p2_rating_before, p2_rating_after,
                    winner_side, winner_username, result_reason, turns, duration_sec,
                    battle_log_json, raw_protocol, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    match_id, format_id, mode,
                    r1["id"], r1["username"], p1_before, p1_after,
                    r2["id"], r2["username"], p2_before, p2_after,
                    winner_side or "tie", w_name, result_reason,
                    int(turns or 0), int(duration_sec or 0),
                    json.dumps(battle_log or []), str(raw_protocol or ""), now,
                ),
            )
            conn.commit()
            return {
                "match_id": match_id,
                "p1_rating_before": p1_before,
                "p1_rating_after": p1_after,
                "p1_delta": p1_after - p1_before,
                "p2_rating_before": p2_before,
                "p2_rating_after": p2_after,
                "p2_delta": p2_after - p2_before,
                "winner_side": winner_side or "tie",
                "winner_username": w_name,
            }
        finally:
            conn.close()


def get_leaderboard(limit=25):
    limit = max(1, min(100, int(limit or 25)))
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT * FROM pvp_accounts ORDER BY rating DESC, wins DESC, username ASC LIMIT ?",
                (limit,),
            ).fetchall()
            out = []
            for idx, r in enumerate(rows, start=1):
                pub = _public_account(r)
                pub["position"] = idx
                out.append(pub)
            return out
        finally:
            conn.close()


def get_profile(username):
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM pvp_accounts WHERE username = ? COLLATE NOCASE", (str(username or "").strip(),)).fetchone()
            return _public_account(row) if row else None
        finally:
            conn.close()


def list_matches_for_account(account_id, limit=30):
    limit = max(1, min(100, int(limit or 30)))
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                """
                SELECT match_id, format, mode, p1_account_id, p1_username, p1_rating_before, p1_rating_after,
                       p2_account_id, p2_username, p2_rating_before, p2_rating_after,
                       winner_side, winner_username, result_reason, turns, duration_sec, created_at
                FROM pvp_matches
                WHERE p1_account_id = ? OR p2_account_id = ?
                ORDER BY created_at DESC LIMIT ?
                """,
                (account_id, account_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def get_match_replay(match_id):
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM pvp_matches WHERE match_id = ?", (match_id,)).fetchone()
            if not row:
                return None
            out = dict(row)
            out["battle_log"] = json.loads(out.pop("battle_log_json", "[]") or "[]")
            return out
        finally:
            conn.close()


# ======================== PER-USER UNLIMITED DB TEAM STORAGE ========================

def list_user_teams(account_id):
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT team_id, account_id, name, format, team_json, notes, created_at, updated_at FROM pvp_user_teams WHERE account_id = ? ORDER BY updated_at DESC",
                (account_id,),
            ).fetchall()
            out = []
            for r in rows:
                out.append({
                    "id": r["team_id"],
                    "name": r["name"],
                    "format": r["format"],
                    "team": json.loads(r["team_json"] or "[]"),
                    "notes": r["notes"],
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                })
            return out
        finally:
            conn.close()


def save_user_team(account_id, name, format_id, team, notes="", team_id=None):
    if not isinstance(team, list) or not team:
        raise ValueError("Team must contain at least 1 Pokémon.")
    clean_name = str(name or "Untitled Team").strip()[:80] or "Untitled Team"
    clean_fmt = str(format_id or "gen9ou").strip().lower()
    now = _now_iso()
    tid = str(team_id or "").strip() or uuid.uuid4().hex[:12]
    with _LOCK:
        conn = _connect()
        try:
            existing = conn.execute(
                "SELECT team_id, created_at FROM pvp_user_teams WHERE team_id = ? AND account_id = ?",
                (tid, account_id),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE pvp_user_teams SET name=?, format=?, team_json=?, notes=?, updated_at=? WHERE team_id=? AND account_id=?",
                    (clean_name, clean_fmt, json.dumps(team), str(notes or "")[:500], now, tid, account_id),
                )
                created = existing["created_at"]
            else:
                conn.execute(
                    "INSERT INTO pvp_user_teams (team_id, account_id, name, format, team_json, notes, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (tid, account_id, clean_name, clean_fmt, json.dumps(team), str(notes or "")[:500], now, now),
                )
                created = now
            conn.commit()
            return {
                "id": tid,
                "name": clean_name,
                "format": clean_fmt,
                "team": team,
                "notes": str(notes or "")[:500],
                "created_at": created,
                "updated_at": now,
            }
        finally:
            conn.close()


def delete_user_team(account_id, team_id):
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "DELETE FROM pvp_user_teams WHERE team_id = ? AND account_id = ?",
                (str(team_id), account_id),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def clear_user_data(account_id):
    """Delete all stored teams for a user account cleanly when user clicks Clear Data."""
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM pvp_user_teams WHERE account_id = ?", (account_id,))
            conn.commit()
            return {"deleted_teams": cur.rowcount}
        finally:
            conn.close()
