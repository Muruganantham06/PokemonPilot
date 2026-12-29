import json
import sqlite3
import threading
from datetime import datetime, timezone

import engine.history_store as history_store
from engine.generator_service import _sprite_slug

_LOCK = threading.Lock()


def _normalize_format(format_id):
    fmt = str(format_id or "gen9ou").strip().lower()
    if fmt == "nationaldex":
        return "gen9nationaldex"
    return fmt


def _normalize_tags(raw_tags):
    if isinstance(raw_tags, list):
        parts = [str(t or "").strip().lower() for t in raw_tags]
    else:
        parts = [t.strip().lower() for t in str(raw_tags or "").split(",")]
    seen = []
    for p in parts:
        cleaned = p[:24]
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return ",".join(seen[:8])


def _tags_list(tags_str):
    return [t for t in str(tags_str or "").split(",") if t]


def _connect():
    history_store.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(history_store.DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS saved_teams (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            format TEXT NOT NULL,
            notes TEXT DEFAULT '',
            tags TEXT NOT NULL DEFAULT '',
            is_favorite INTEGER NOT NULL DEFAULT 0,
            team_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(saved_teams)").fetchall()}
    if "tags" not in cols:
        conn.execute("ALTER TABLE saved_teams ADD COLUMN tags TEXT NOT NULL DEFAULT ''")
    if "is_favorite" not in cols:
        conn.execute("ALTER TABLE saved_teams ADD COLUMN is_favorite INTEGER NOT NULL DEFAULT 0")
    conn.commit()
    return conn


def _preview_list(team):
    out = []
    for p in (team or [])[:6]:
        if isinstance(p, dict):
            sp = p.get("name") or p.get("species") or ""
            if sp:
                out.append({"name": sp, "sprite": p.get("sprite") or _sprite_slug(sp)})
    return out


def _row_to_dict(row, include_team=False):
    team = json.loads(row["team_json"] or "[]")
    tags_str = row["tags"] if "tags" in row.keys() else ""
    fav_val = row["is_favorite"] if "is_favorite" in row.keys() else 0
    item = {
        "id": row["id"],
        "name": row["name"],
        "format": row["format"],
        "notes": row["notes"] or "",
        "tags": _tags_list(tags_str),
        "is_favorite": bool(fav_val),
        "count": len(team),
        "preview": _preview_list(team),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if include_team:
        item["team"] = team
    return item


def save_team(name, format_id, team, notes="", team_id=None, tags="", is_favorite=False):
    clean_name = str(name or "").strip()[:80]
    if not clean_name:
        raise ValueError("Team name is required.")
    if not isinstance(team, list) or not (1 <= len(team) <= 6):
        raise ValueError("Team must contain between 1 and 6 Pokémon.")

    fmt = _normalize_format(format_id)
    clean_tags = _normalize_tags(tags)
    fav_int = 1 if is_favorite else 0
    now = datetime.now(timezone.utc).isoformat()
    payload = json.dumps(team)

    with _LOCK:
        conn = _connect()
        try:
            if team_id is not None:
                cur = conn.execute(
                    """
                    UPDATE saved_teams
                    SET name = ?, format = ?, notes = ?, tags = ?, is_favorite = ?, team_json = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (clean_name, fmt, str(notes or "")[:300], clean_tags, fav_int, payload, now, int(team_id)),
                )
                if cur.rowcount == 0:
                    raise ValueError("Saved team not found.")
                conn.commit()
                tid = int(team_id)
            else:
                cur = conn.execute(
                    """
                    INSERT INTO saved_teams (name, format, notes, tags, is_favorite, team_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (clean_name, fmt, str(notes or "")[:300], clean_tags, fav_int, payload, now, now),
                )
                conn.commit()
                tid = int(cur.lastrowid)
        finally:
            conn.close()
    return get_team(tid)


def list_teams(format_id=None, query=None, tag=None, favorites_only=False):
    fmt = _normalize_format(format_id) if format_id else None
    q = str(query or "").strip().lower()
    tag_filter = str(tag or "").strip().lower()

    with _LOCK:
        conn = _connect()
        try:
            if fmt:
                rows = conn.execute(
                    "SELECT * FROM saved_teams WHERE format = ? ORDER BY is_favorite DESC, updated_at DESC, id DESC",
                    (fmt,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM saved_teams ORDER BY is_favorite DESC, updated_at DESC, id DESC"
                ).fetchall()
            out = []
            for r in rows:
                item = _row_to_dict(r, include_team=False)
                if favorites_only and not item["is_favorite"]:
                    continue
                if tag_filter and tag_filter not in item["tags"]:
                    continue
                if q:
                    haystack = " ".join([
                        item["name"],
                        item["notes"],
                        " ".join(item["tags"]),
                        " ".join(p["name"] for p in item["preview"]),
                    ]).lower()
                    if q not in haystack:
                        continue
                out.append(item)
            return out
        finally:
            conn.close()


def get_team(team_id):
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM saved_teams WHERE id = ?", (int(team_id),)).fetchone()
            if not row:
                return None
            return _row_to_dict(row, include_team=True)
        finally:
            conn.close()


def update_team_meta(team_id, name=None, notes=None, tags=None, is_favorite=None):
    existing = get_team(team_id)
    if not existing:
        return None
    new_name = existing["name"] if name is None else str(name or "").strip()[:80]
    if not new_name:
        raise ValueError("New team name is required.")
    new_notes = existing["notes"] if notes is None else str(notes or "")[:300]
    new_tags = _normalize_tags(existing["tags"] if tags is None else tags)
    new_fav = int(existing["is_favorite"] if is_favorite is None else bool(is_favorite))
    now = datetime.now(timezone.utc).isoformat()

    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                """
                UPDATE saved_teams
                SET name = ?, notes = ?, tags = ?, is_favorite = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_name, new_notes, new_tags, new_fav, now, int(team_id)),
            )
            if cur.rowcount == 0:
                return None
            conn.commit()
        finally:
            conn.close()
    return get_team(team_id)


def rename_team(team_id, new_name):
    clean_name = str(new_name or "").strip()[:80]
    if not clean_name:
        raise ValueError("New team name is required.")
    return update_team_meta(team_id, name=clean_name)


def delete_team(team_id):
    existing = get_team(team_id)
    if not existing:
        return None
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("DELETE FROM saved_teams WHERE id = ?", (int(team_id),))
            conn.commit()
        finally:
            conn.close()
    return existing


def export_library(format_id=None):
    fmt = _normalize_format(format_id) if format_id else None
    with _LOCK:
        conn = _connect()
        try:
            if fmt:
                rows = conn.execute(
                    "SELECT * FROM saved_teams WHERE format = ? ORDER BY is_favorite DESC, id ASC",
                    (fmt,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM saved_teams ORDER BY is_favorite DESC, id ASC"
                ).fetchall()
            teams = [_row_to_dict(r, include_team=True) for r in rows]
        finally:
            conn.close()
    return {
        "app": "PokemonPilot",
        "version": 1,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "count": len(teams),
        "teams": teams,
    }


def import_library(payload):
    raw_teams = payload.get("teams") if isinstance(payload, dict) else (payload if isinstance(payload, list) else None)
    if not isinstance(raw_teams, list):
        raise ValueError("Backup JSON must contain a 'teams' list.")
    imported = []
    skipped = 0
    errors = []
    for idx, entry in enumerate(raw_teams[:100]):
        if not isinstance(entry, dict):
            skipped += 1
            errors.append(f"Item #{idx + 1}: not an object")
            continue
        try:
            saved = save_team(
                name=entry.get("name", ""),
                format_id=entry.get("format", "gen9ou"),
                team=entry.get("team", []),
                notes=entry.get("notes", ""),
                tags=entry.get("tags", ""),
                is_favorite=bool(entry.get("is_favorite", False)),
            )
            imported.append(saved)
        except ValueError as err:
            skipped += 1
            errors.append(f"Item #{idx + 1}: {err}")
    return {"imported": len(imported), "skipped": skipped, "errors": errors[:10]}
