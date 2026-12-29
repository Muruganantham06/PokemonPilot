import json
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

import engine.history_store as history_store
from engine.battle_assistant import (
    _get_moves_index,
    _parse_hp_pct,
    analyze_battle_state,
    parse_showdown_log,
)
from engine.damage_engine import calculate_moves as smogon_calculate_moves
from engine.data_engine import parse_showdown_team_paste
from engine.generator_service import _get_dex_index, _normalize_key, _sprite_slug
from engine.post_battle_coach import generate_coaching_report
from engine.win_probability import estimate_win_probability

_LOCK = threading.Lock()
_SESSIONS: Dict[str, dict] = {}
_BATTLE_TO_TAB: Dict[str, str] = {}

SUPPORTED_FORMATS = [
    {"id": "gen9ou", "label": "Gen 9 OU", "gen": 9, "engine_format": "gen9ou", "game_type": "singles"},
    {"id": "gen9ubers", "label": "Gen 9 Ubers", "gen": 9, "engine_format": "gen9ou", "game_type": "singles"},
    {"id": "gen9uu", "label": "Gen 9 UU", "gen": 9, "engine_format": "gen9ou", "game_type": "singles"},
    {"id": "gen9ru", "label": "Gen 9 RU", "gen": 9, "engine_format": "gen9ou", "game_type": "singles"},
    {"id": "gen9nu", "label": "Gen 9 NU", "gen": 9, "engine_format": "gen9ou", "game_type": "singles"},
    {"id": "gen9pu", "label": "Gen 9 PU", "gen": 9, "engine_format": "gen9ou", "game_type": "singles"},
    {"id": "gen9lc", "label": "Gen 9 LC", "gen": 9, "engine_format": "gen9ou", "game_type": "singles"},
    {"id": "gen9nationaldex", "label": "National Dex OU", "gen": 9, "engine_format": "gen9nationaldex", "game_type": "singles"},
    {"id": "gen9doublesou", "label": "Gen 9 Doubles OU", "gen": 9, "engine_format": "gen9ou", "game_type": "doubles"},
    {"id": "gen9doublesuu", "label": "Gen 9 Doubles UU", "gen": 9, "engine_format": "gen9ou", "game_type": "doubles"},
    {"id": "gen9doublesubers", "label": "Gen 9 Doubles Ubers", "gen": 9, "engine_format": "gen9ou", "game_type": "doubles"},
    {"id": "gen9nationaldexdoubles", "label": "Gen 9 National Dex Doubles", "gen": 9, "engine_format": "gen9nationaldex", "game_type": "doubles"},
    {"id": "gen9championsou", "label": "[Champions] OU", "gen": 9, "engine_format": "gen9ou", "game_type": "singles"},
    {"id": "gen9championsvgc2026regma", "label": "[Champions] VGC 2026 Reg M-A", "gen": 9, "engine_format": "gen9ou", "game_type": "doubles"},
    {"id": "gen9championsvgc2026regmb", "label": "[Champions] VGC 2026 Reg M-B", "gen": 9, "engine_format": "gen9ou", "game_type": "doubles"},
    {"id": "gen8ou", "label": "Gen 8 OU", "gen": 8, "engine_format": "gen9ou", "game_type": "singles"},
    {"id": "gen7ou", "label": "Gen 7 OU", "gen": 7, "engine_format": "gen9ou", "game_type": "singles"},
    {"id": "gen6ou", "label": "Gen 6 OU", "gen": 6, "engine_format": "gen9ou", "game_type": "singles"},
]

FORMAT_MAP = {f["id"]: f for f in SUPPORTED_FORMATS}
ALLOWED_DISPLAY_MODES = ("overlay", "notifications", "both")
STALE_SECONDS = 90


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _connect():
    history_store.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(history_store.DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS live_coach_config (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            username TEXT NOT NULL DEFAULT '',
            format_id TEXT NOT NULL DEFAULT 'gen9ou',
            generation INTEGER NOT NULL DEFAULT 9,
            display_mode TEXT NOT NULL DEFAULT 'both',
            overlay_enabled INTEGER NOT NULL DEFAULT 1,
            notifications_enabled INTEGER NOT NULL DEFAULT 1,
            spectators_off_ack INTEGER NOT NULL DEFAULT 0,
            authorized_tab_ack INTEGER NOT NULL DEFAULT 0,
            no_password_ack INTEGER NOT NULL DEFAULT 1,
            own_team_paste TEXT NOT NULL DEFAULT '',
            own_team_json TEXT NOT NULL DEFAULT '[]',
            opp_team_paste TEXT NOT NULL DEFAULT '',
            opp_team_json TEXT NOT NULL DEFAULT '[]',
            updated_at TEXT NOT NULL
        )
    """)
    conn.commit()
    return conn


def get_coach_options():
    return {
        "formats": SUPPORTED_FORMATS,
        "generations": list(range(9, 0, -1)),
        "display_modes": [
            {"id": "overlay", "label": "Floating Overlay"},
            {"id": "notifications", "label": "Browser Notifications"},
            {"id": "both", "label": "Both (Overlay + Notifications)"},
        ],
        "privacy_checklist": [
            {
                "id": "spectators_off_ack",
                "label": 'Turn OFF "Allow spectators" in Pokémon Showdown settings before starting your battle.',
            },
            {
                "id": "authorized_tab_ack",
                "label": "Only monitor your own authorized active battle tab (no external/public spectator feeds).",
            },
            {
                "id": "read_only_info",
                "label": "Read-only mode: PokémonPilot never clicks moves, switches, submits choices, or asks for your Showdown password.",
            },
        ],
    }


def _normalize_format_id(raw):
    low = str(raw or "gen9ou").strip().lower().replace(" ", "")
    if low == "nationaldex":
        return "gen9nationaldex"
    return low if low in FORMAT_MAP else "gen9ou"


def get_config():
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM live_coach_config WHERE id = 1").fetchone()
            if not row:
                return {
                    "username": "",
                    "format_id": "gen9ou",
                    "generation": 9,
                    "display_mode": "both",
                    "overlay_enabled": True,
                    "notifications_enabled": True,
                    "privacy": {
                        "spectators_off_ack": False,
                        "authorized_tab_ack": False,
                        "no_password_ack": True,
                    },
                    "own_team_paste": "",
                    "own_team": [],
                    "opp_team_paste": "",
                    "opp_team": [],
                    "updated_at": None,
                }
            return {
                "username": row["username"] or "",
                "format_id": row["format_id"] or "gen9ou",
                "generation": int(row["generation"] or 9),
                "display_mode": row["display_mode"] or "both",
                "overlay_enabled": bool(row["overlay_enabled"]),
                "notifications_enabled": bool(row["notifications_enabled"]),
                "privacy": {
                    "spectators_off_ack": bool(row["spectators_off_ack"]),
                    "authorized_tab_ack": bool(row["authorized_tab_ack"]),
                    "no_password_ack": bool(row["no_password_ack"]),
                },
                "own_team_paste": row["own_team_paste"] or "",
                "own_team": json.loads(row["own_team_json"] or "[]"),
                "opp_team_paste": row["opp_team_paste"] or "",
                "opp_team": json.loads(row["opp_team_json"] or "[]"),
                "updated_at": row["updated_at"],
            }
        finally:
            conn.close()


def save_config(payload):
    if not isinstance(payload, dict):
        raise ValueError("Configuration must be a JSON object.")

    # Hard privacy guarantee: never accept or store Showdown passwords
    for forbidden in ("password", "showdown_password", "passwd", "pwd"):
        if str(payload.get(forbidden) or "").strip():
            raise ValueError("Never provide your Pokémon Showdown password. Live Coach is strictly password-free.")

    username = str(payload.get("username") or "").strip()[:40]
    format_id = _normalize_format_id(payload.get("format_id") or payload.get("format") or "gen9ou")
    try:
        generation = max(1, min(9, int(payload.get("generation") or FORMAT_MAP[format_id]["gen"])))
    except (TypeError, ValueError):
        generation = FORMAT_MAP[format_id]["gen"]

    display_mode = str(payload.get("display_mode") or "both").strip().lower()
    if display_mode not in ALLOWED_DISPLAY_MODES:
        display_mode = "both"

    overlay_enabled = bool(payload.get("overlay_enabled", display_mode in ("overlay", "both")))
    notifications_enabled = bool(payload.get("notifications_enabled", display_mode in ("notifications", "both")))

    privacy = payload.get("privacy") if isinstance(payload.get("privacy"), dict) else {}
    spectators_off_ack = bool(payload.get("spectators_off_ack", privacy.get("spectators_off_ack", False)))
    authorized_tab_ack = bool(payload.get("authorized_tab_ack", privacy.get("authorized_tab_ack", False)))

    engine_fmt = FORMAT_MAP[format_id]["engine_format"]

    own_paste = str(payload.get("own_team_paste") or "").strip()
    own_team = payload.get("own_team")
    if own_paste:
        own_team = parse_showdown_team_paste(own_paste, format_id=engine_fmt)
        if not own_team:
            raise ValueError("No valid Pokémon found in your Showdown team paste.")
    elif isinstance(own_team, list):
        own_team = own_team[:6]
    else:
        own_team = []

    opp_paste = str(payload.get("opp_team_paste") or "").strip()
    opp_team = payload.get("opp_team")
    if opp_paste:
        opp_team = parse_showdown_team_paste(opp_paste, format_id=engine_fmt)
    elif isinstance(opp_team, list):
        opp_team = opp_team[:6]
    else:
        opp_team = []

    now = _now_iso()
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                """
                INSERT INTO live_coach_config (
                    id, username, format_id, generation, display_mode,
                    overlay_enabled, notifications_enabled,
                    spectators_off_ack, authorized_tab_ack, no_password_ack,
                    own_team_paste, own_team_json, opp_team_paste, opp_team_json, updated_at
                ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    username = excluded.username,
                    format_id = excluded.format_id,
                    generation = excluded.generation,
                    display_mode = excluded.display_mode,
                    overlay_enabled = excluded.overlay_enabled,
                    notifications_enabled = excluded.notifications_enabled,
                    spectators_off_ack = excluded.spectators_off_ack,
                    authorized_tab_ack = excluded.authorized_tab_ack,
                    no_password_ack = 1,
                    own_team_paste = excluded.own_team_paste,
                    own_team_json = excluded.own_team_json,
                    opp_team_paste = excluded.opp_team_paste,
                    opp_team_json = excluded.opp_team_json,
                    updated_at = excluded.updated_at
                """,
                (
                    username,
                    format_id,
                    generation,
                    display_mode,
                    1 if overlay_enabled else 0,
                    1 if notifications_enabled else 0,
                    1 if spectators_off_ack else 0,
                    1 if authorized_tab_ack else 0,
                    own_paste,
                    json.dumps(own_team),
                    opp_paste,
                    json.dumps(opp_team),
                    now,
                ),
            )
            conn.commit()
        finally:
            conn.close()
    return get_config()


def _detect_format_from_log(log_text):
    low = str(log_text or "").lower()
    m = re.search(r"\|tier\|\[gen\s*(\d)\]\s*([a-z0-9 ]+)", low)
    if not m:
        return None
    gen = m.group(1)
    tier = m.group(2).strip()
    if "national dex" in tier:
        return f"gen{gen}nationaldex"
    if "ubers" in tier:
        return f"gen{gen}ubers"
    if "uu" in tier:
        return f"gen{gen}uu"
    if "ru" in tier:
        return f"gen{gen}ru"
    if "nu" in tier:
        return f"gen{gen}nu"
    if "pu" in tier:
        return f"gen{gen}pu"
    if "lc" in tier:
        return f"gen{gen}lc"
    if "ou" in tier:
        return f"gen{gen}ou"
    return None


def _parse_extended_state(log_text, player_side="p1", username=""):
    """
    Extend battle_assistant.parse_showdown_log with boosts, statuses,
    remaining Pokémon counts, revealed opponent items/abilities, and battle completion.
    Strictly preserves unrevealed info as unknown/empty.
    """
    text = str(log_text or "")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    # Auto-detect user's side from |player| tags before parsing
    detected_side = None
    username_matched = False
    p1_name = ""
    p2_name = ""
    winner = None
    ended = False
    detected_format = _detect_format_from_log(text)

    for ln in lines:
        if ln.startswith("|player|"):
            parts = ln.split("|")
            if len(parts) >= 4:
                side, nm = parts[2].strip(), parts[3].strip()
                if side == "p1" and nm:
                    p1_name = nm
                elif side == "p2" and nm:
                    p2_name = nm
                if username and nm and nm.lower() == username.strip().lower():
                    detected_side = side
                    username_matched = True
        elif ln.startswith("|win|"):
            ended = True
            winner = ln.split("|", 2)[2].strip() if len(ln.split("|")) >= 3 else ""
        elif ln == "|tie" or ln.startswith("|tie|"):
            ended = True
            winner = "tie"

    side = detected_side or ("p2" if str(player_side).lower() == "p2" else "p1")
    opp_side = "p1" if side == "p2" else "p2"

    base = parse_showdown_log(text, player_side=side, known_player_name=username)

    statuses = {side: {}, opp_side: {}}
    boosts = {side: {}, opp_side: {}}
    fainted = {side: set(), opp_side: set()}
    revealed_items = {side: {}, opp_side: {}}
    revealed_abilities = {side: {}, opp_side: {}}
    revealed_tera = {side: {}, opp_side: {}}
    nick_to_species = {}
    recent_messages = []
    seen_team = {side: set(), opp_side: set()}
    active_slots = {}
    saw_doubles_slot = False
    is_doubles_tier = bool(re.search(r"doubles|vgc|2v2|triples", str(detected_format or base.get("format") or ""), re.I))

    dex_index = _get_dex_index()

    def canonical(sp):
        clean = str(sp or "").split(",")[0].strip()
        info = dex_index.get(_normalize_key(clean))
        return info["name"] if info else clean

    def _slot_key(ident):
        tok = str(ident or "").split(":", 1)[0].strip().lower()
        return tok if re.fullmatch(r"p[12][ab]", tok) else ""

    for ln in lines:
        if not ln.startswith("|"):
            continue
        parts = ln.split("|")
        tag = parts[1] if len(parts) > 1 else ""

        if tag in ("switch", "drag", "replace") and len(parts) >= 5:
            ident = parts[2]
            s = ident[:2]
            slot = _slot_key(ident)
            if slot.endswith("b"):
                saw_doubles_slot = True
            if s in (side, opp_side):
                sp = canonical(parts[3])
                seen_team[s].add(sp)
                nick = ident.split(":", 1)[1].strip() if ":" in ident else sp
                nick_to_species[f"{s}:{nick}"] = sp
                boosts[s][sp] = {}
                hp_tok = parts[4].strip()
                hp_val = _parse_hp_pct(hp_tok)
                st_val = ""
                if "fnt" in hp_tok.lower():
                    fainted[s].add(sp)
                    hp_val = 0
                else:
                    for st in ("brn", "par", "psn", "tox", "slp", "frz"):
                        if f" {st}" in hp_tok.lower():
                            statuses[s][sp] = st
                            st_val = st
                if slot:
                    active_slots[slot] = {
                        "slot": slot,
                        "side": "player" if s == side else "opponent",
                        "species": sp,
                        "hp_pct": hp_val,
                        "status": st_val,
                        "fainted": "fnt" in hp_tok.lower(),
                    }
                if tag == "switch" and base.get("turn", 0) > 0:
                    recent_messages.append(f"{'You' if s == side else 'Opponent'} sent out {sp}.")

        elif tag in ("-damage", "-heal") and len(parts) >= 4:
            slot = _slot_key(parts[2])
            if slot and slot in active_slots:
                hp_tok = parts[3].strip()
                active_slots[slot]["hp_pct"] = 0 if "fnt" in hp_tok.lower() else _parse_hp_pct(hp_tok)
                active_slots[slot]["fainted"] = "fnt" in hp_tok.lower()

        elif tag == "poke" and len(parts) >= 4:
            s = parts[2].strip()
            if s in (side, opp_side):
                seen_team[s].add(canonical(parts[3]))

        elif tag == "-status" and len(parts) >= 4:
            ident = parts[2]
            s = ident[:2]
            nick = ident.split(":", 1)[1].strip() if ":" in ident else ""
            sp = nick_to_species.get(f"{s}:{nick}", canonical(nick))
            if s in statuses:
                statuses[s][sp] = parts[3].strip().lower()
                recent_messages.append(f"{sp} was inflicted with {parts[3].strip()}.")

        elif tag == "-curestatus" and len(parts) >= 4:
            ident = parts[2]
            s = ident[:2]
            nick = ident.split(":", 1)[1].strip() if ":" in ident else ""
            sp = nick_to_species.get(f"{s}:{nick}", canonical(nick))
            if s in statuses:
                statuses[s].pop(sp, None)

        elif tag in ("-boost", "-unboost") and len(parts) >= 5:
            ident = parts[2]
            s = ident[:2]
            nick = ident.split(":", 1)[1].strip() if ":" in ident else ""
            sp = nick_to_species.get(f"{s}:{nick}", canonical(nick))
            stat = parts[3].strip().lower()
            try:
                amt = int(parts[4].strip())
            except ValueError:
                amt = 0
            if s in boosts and stat in ("atk", "def", "spa", "spd", "spe", "accuracy", "evasion"):
                cur = boosts[s].setdefault(sp, {})
                delta = amt if tag == "-boost" else -amt
                cur[stat] = max(-6, min(6, cur.get(stat, 0) + delta))
                if delta > 0 and s == opp_side and stat in ("atk", "spa", "spe"):
                    recent_messages.append(f"Opponent's {sp} boosted {stat.upper()} ({cur[stat]:+d})!")

        elif tag == "-clearboost" and len(parts) >= 3:
            ident = parts[2]
            s = ident[:2]
            nick = ident.split(":", 1)[1].strip() if ":" in ident else ""
            sp = nick_to_species.get(f"{s}:{nick}", canonical(nick))
            if s in boosts:
                boosts[s][sp] = {}

        elif tag == "faint" and len(parts) >= 3:
            ident = parts[2]
            s = ident[:2]
            slot = _slot_key(ident)
            nick = ident.split(":", 1)[1].strip() if ":" in ident else ""
            sp = nick_to_species.get(f"{s}:{nick}", canonical(nick))
            if slot and slot in active_slots:
                active_slots[slot]["hp_pct"] = 0
                active_slots[slot]["fainted"] = True
            if s in fainted:
                fainted[s].add(sp)
                recent_messages.append(f"{sp} fainted!")

        elif tag == "-item" and len(parts) >= 4:
            ident = parts[2]
            s = ident[:2]
            nick = ident.split(":", 1)[1].strip() if ":" in ident else ""
            sp = nick_to_species.get(f"{s}:{nick}", canonical(nick))
            if s in revealed_items:
                revealed_items[s][sp] = parts[3].strip()

        elif tag == "-enditem" and len(parts) >= 4:
            ident = parts[2]
            s = ident[:2]
            nick = ident.split(":", 1)[1].strip() if ":" in ident else ""
            sp = nick_to_species.get(f"{s}:{nick}", canonical(nick))
            if s in revealed_items:
                revealed_items[s][sp] = f"{parts[3].strip()} (consumed)"

        elif tag == "-ability" and len(parts) >= 4:
            ident = parts[2]
            s = ident[:2]
            nick = ident.split(":", 1)[1].strip() if ":" in ident else ""
            sp = nick_to_species.get(f"{s}:{nick}", canonical(nick))
            if s in revealed_abilities:
                revealed_abilities[s][sp] = parts[3].strip()

        elif tag == "-terastallize" and len(parts) >= 4:
            ident = parts[2]
            s = ident[:2]
            nick = ident.split(":", 1)[1].strip() if ":" in ident else ""
            sp = nick_to_species.get(f"{s}:{nick}", canonical(nick))
            if s in revealed_tera:
                revealed_tera[s][sp] = parts[3].strip()
                recent_messages.append(f"{sp} Terastallized into {parts[3].strip()}!")

        elif "[from] item:" in ln.lower():
            m = re.search(r"\|([p][12][a-z]?:[^|]+)\|.*\[from\] item:\s*([^|]+)", ln, re.I)
            if m:
                ident = m.group(1)
                s = ident[:2]
                nick = ident.split(":", 1)[1].strip() if ":" in ident else ""
                sp = nick_to_species.get(f"{s}:{nick}", canonical(nick))
                if s in revealed_items:
                    revealed_items[s][sp] = m.group(2).strip()

        elif "[from] ability:" in ln.lower():
            m = re.search(r"\|([p][12][a-z]?:[^|]+)\|.*\[from\] ability:\s*([^|]+)", ln, re.I)
            if m:
                ident = m.group(1)
                s = ident[:2]
                nick = ident.split(":", 1)[1].strip() if ":" in ident else ""
                sp = nick_to_species.get(f"{s}:{nick}", canonical(nick))
                if s in revealed_abilities:
                    revealed_abilities[s][sp] = m.group(2).strip()

    opp_act = base.get("opponent_active") or ""
    p_act = base.get("player_active") or ""

    return {
        "parsed": base,
        "player_side": side,
        "opp_side": opp_side,
        "p1_name": p1_name,
        "p2_name": p2_name,
        "username_matched": username_matched,
        "detected_format": detected_format or base.get("format"),
        "ended": ended,
        "winner": winner,
        "player_remaining": max(0, 6 - len(fainted[side])),
        "opp_remaining": max(0, 6 - len(fainted[opp_side])),
        "player_fainted": sorted(fainted[side]),
        "opp_fainted": sorted(fainted[opp_side]),
        "player_status": statuses[side].get(p_act, ""),
        "opp_status": statuses[opp_side].get(opp_act, ""),
        "player_boosts": boosts[side].get(p_act, {}),
        "opp_boosts": boosts[opp_side].get(opp_act, {}),
        "opp_revealed_items": revealed_items[opp_side],
        "opp_revealed_abilities": revealed_abilities[opp_side],
        "opp_revealed_tera": revealed_tera[opp_side],
        "player_seen_team": sorted(seen_team[side]),
        "opp_seen_team": sorted(seen_team[opp_side]),
        "recent_messages": recent_messages[-8:],
        "is_doubles": bool(saw_doubles_slot or is_doubles_tier),
        "active_slots": {
            "player": [active_slots[k] for k in (f"{side}a", f"{side}b") if k in active_slots],
            "opponent": [active_slots[k] for k in (f"{opp_side}a", f"{opp_side}b") if k in active_slots],
        },
    }


def _match_own_team(saved_team, seen_species):
    if not saved_team:
        return {"matched": False, "matched_count": 0, "total_seen": len(seen_species), "unmatched": list(seen_species)}
    saved_norm = {_normalize_key(p.get("name") or p.get("species") or "") for p in saved_team if isinstance(p, dict)}
    matched = [sp for sp in seen_species if _normalize_key(sp) in saved_norm]
    unmatched = [sp for sp in seen_species if _normalize_key(sp) not in saved_norm]
    return {
        "matched": len(matched) > 0 and len(unmatched) == 0,
        "matched_count": len(matched),
        "total_seen": len(seen_species),
        "unmatched": unmatched,
    }


def _is_stale(session):
    last_ts = session.get("last_updated_epoch") or 0
    if not last_ts or session.get("status") in ("stopped", "finished"):
        return False
    return (datetime.now(timezone.utc).timestamp() - last_ts) > STALE_SECONDS


def _session_summary(s):
    return {
        "tab_id": s["tab_id"],
        "battle_id": s["battle_id"],
        "status": "stale" if _is_stale(s) else s["status"],
        "connection_status": "disconnected" if _is_stale(s) else "connected",
        "format_id": s["format_id"],
        "format_verified": s["format_verified"],
        "username": s["username"],
        "username_matched": s["username_matched"],
        "player_side": s["player_side"],
        "team_match": s["team_match"],
        "turn": s["last_state"].get("turn", 0) if s.get("last_state") else 0,
        "player_active": s["last_state"].get("player_active", "") if s.get("last_state") else "",
        "opp_active": s["last_state"].get("opp_active", "") if s.get("last_state") else "",
        "last_updated": s["last_updated"],
        "ended": s["ended"],
        "winner": s["winner"],
        "has_report": s.get("report") is not None,
        "recommendation": s.get("last_recommendation"),
        "win_probability": s.get("last_win_prob"),
        "read_only": True,
    }


def list_sessions():
    with _LOCK:
        items = [_session_summary(s) for s in _SESSIONS.values()]
    items.sort(key=lambda x: x.get("last_updated") or "", reverse=True)
    return items


def register_session(payload):
    cfg = get_config()
    if not isinstance(payload, dict):
        raise ValueError("Payload must be a JSON object.")

    privacy_ack = cfg["privacy"]["spectators_off_ack"] and cfg["privacy"]["authorized_tab_ack"]
    if not privacy_ack and not bool(payload.get("skip_privacy_check_for_saved_only", False)):
        raise ValueError(
            'Complete the privacy checklist first (confirm "Allow spectators" is turned OFF and only monitor your authorized tab).'
        )

    tab_id = str(payload.get("tab_id") or uuid.uuid4().hex[:12]).strip()[:48]
    battle_id = str(payload.get("battle_id") or f"local-{tab_id}").strip()[:100]
    format_id = _normalize_format_id(payload.get("format_id") or payload.get("format") or cfg["format_id"])
    username = str(payload.get("username") or cfg["username"] or "").strip()

    with _LOCK:
        # Prevent duplicate monitoring of the same battle across multiple tabs
        existing_tab = _BATTLE_TO_TAB.get(battle_id)
        if existing_tab and existing_tab != tab_id and existing_tab in _SESSIONS:
            if _SESSIONS[existing_tab]["status"] in ("monitoring", "paused"):
                raise ValueError(
                    f"Battle '{battle_id}' is already being monitored in another tab ({existing_tab}). Duplicate monitoring blocked."
                )

        now = _now_iso()
        session = {
            "tab_id": tab_id,
            "battle_id": battle_id,
            "status": "monitoring",
            "username": username,
            "username_matched": False,
            "player_side": "p1",
            "format_id": format_id,
            "format_verified": True,
            "own_team": payload.get("own_team") if isinstance(payload.get("own_team"), list) else cfg["own_team"],
            "opp_team_known": payload.get("opp_team") if isinstance(payload.get("opp_team"), list) else cfg["opp_team"],
            "team_match": {"matched": False, "matched_count": 0, "total_seen": 0, "unmatched": []},
            "last_state": None,
            "last_recommendation": None,
            "last_win_prob": None,
            "last_notif_keys": set(),
            "last_rec_label": "",
            "last_opp_active": "",
            "turn_history": [],
            "recorded_turns": set(),
            "ended": False,
            "winner": None,
            "report": None,
            "created_at": now,
            "last_updated": now,
            "last_updated_epoch": datetime.now(timezone.utc).timestamp(),
            "read_only": True,
        }
        _SESSIONS[tab_id] = session
        _BATTLE_TO_TAB[battle_id] = tab_id
        return _session_summary(session)


def control_session(tab_id, action):
    act = str(action or "").strip().lower()
    if act not in ("start", "pause", "resume", "stop"):
        raise ValueError("Action must be one of: start, pause, resume, stop.")
    with _LOCK:
        session = _SESSIONS.get(tab_id)
        if not session:
            return None
        if act == "pause" and session["status"] == "monitoring":
            session["status"] = "paused"
        elif act in ("resume", "start") and session["status"] in ("paused", "stopped"):
            session["status"] = "monitoring"
        elif act == "stop":
            session["status"] = "stopped"
            if _BATTLE_TO_TAB.get(session["battle_id"]) == tab_id:
                _BATTLE_TO_TAB.pop(session["battle_id"], None)
        session["last_updated"] = _now_iso()
        session["last_updated_epoch"] = datetime.now(timezone.utc).timestamp()
        return _session_summary(session)


def _compute_notifications(session, state, rec, opp_boosts):
    events = []
    turn = state.get("turn", 0)
    best = rec.get("best_action") or {}
    best_label = best.get("label", "")
    opp_act = state.get("opp_active", "")

    def emit(kind, title, message, dedup_key):
        if dedup_key not in session["last_notif_keys"]:
            session["last_notif_keys"].add(dedup_key)
            events.append({"kind": kind, "title": title, "message": message, "turn": turn})

    # 1. Recommended move changed
    if best_label and session["last_rec_label"] and best_label != session["last_rec_label"]:
        emit(
            "rec_changed",
            f"Turn {turn}: New Recommendation",
            f"Switch recommendation to {best_label} (score {best.get('score', 0)}/100).",
            f"rec:{turn}:{best_label}",
        )

    # 2. Opponent switched Pokémon
    if opp_act and session["last_opp_active"] and opp_act != session["last_opp_active"]:
        emit(
            "opp_switch",
            f"Opponent Switched In {opp_act}",
            f"Turn {turn}: Matchup updated vs {opp_act}. Best play: {best_label or 'Review overlay'}.",
            f"sw:{turn}:{opp_act}",
        )

    # 3. Immediate KO opportunity
    ko_note = str(best.get("ko_note") or "")
    if "guaranteed" in ko_note.lower() or "ohko" in ko_note.lower():
        emit(
            "ko_opportunity",
            f"KO Opportunity: {best_label}",
            f"{best_label} — {ko_note} vs {opp_act}.",
            f"ko:{turn}:{best_label}:{opp_act}",
        )

    # 4. Dangerous opponent setup
    if any(v >= 2 for k, v in (opp_boosts or {}).items() if k in ("atk", "spa", "spe")):
        boost_txt = ", ".join(f"{k.upper()} +{v}" for k, v in opp_boosts.items() if v > 0)
        emit(
            "opp_setup",
            f"Danger: {opp_act} Set Up!",
            f"{opp_act} is boosted ({boost_txt}). Consider switching, phazing, or revenging.",
            f"setup:{turn}:{opp_act}:{boost_txt}",
        )

    # 5. Important defensive switch opportunity
    if best.get("action_type") == "switch" and best.get("score", 0) >= 68:
        emit(
            "defensive_switch",
            f"Defensive Switch: {best_label}",
            "; ".join((best.get("reasons") or [])[:2]) or "Avoid incoming threat.",
            f"dsw:{turn}:{best_label}",
        )

    session["last_rec_label"] = best_label
    session["last_opp_active"] = opp_act
    return events


def observe_battle(tab_id, payload):
    with _LOCK:
        session = _SESSIONS.get(tab_id)
        if not session:
            raise KeyError("Monitoring session not found.")
        if session["status"] == "paused":
            return {
                "session": _session_summary(session),
                "skipped": True,
                "reason": "Monitoring is paused.",
                "notifications": [],
            }
        if session["status"] == "stopped":
            return {
                "session": _session_summary(session),
                "skipped": True,
                "reason": "Monitoring is stopped.",
                "notifications": [],
            }

        battle_log = str(payload.get("battle_log") or "")
        ext = _parse_extended_state(
            battle_log,
            player_side=payload.get("player_side") or session["player_side"],
            username=payload.get("username") or session["username"],
        )
        parsed = ext["parsed"]

        if ext["username_matched"]:
            session["username_matched"] = True
            session["player_side"] = ext["player_side"]

        detected_fmt = ext["detected_format"]
        if detected_fmt:
            session["format_verified"] = (
                detected_fmt == session["format_id"]
                or FORMAT_MAP.get(detected_fmt, {}).get("engine_format") == FORMAT_MAP.get(session["format_id"], {}).get("engine_format")
            )

        # Apply explicit DOM overrides when provided by read-only content script
        player_active = str(payload.get("player_active") or parsed.get("player_active") or "").strip()
        opp_active = str(payload.get("opponent_active") or parsed.get("opponent_active") or "").strip()
        player_hp = _parse_hp_pct(payload["player_hp"]) if payload.get("player_hp") is not None else parsed.get("player_hp", 100)
        opp_hp = _parse_hp_pct(payload["opponent_hp"]) if payload.get("opponent_hp") is not None else parsed.get("opponent_hp", 100)
        player_moves_pp = payload.get("available_moves") if isinstance(payload.get("available_moves"), list) else []

        # Match own team against seen Pokémon
        seen_own = ext["player_seen_team"] + ([player_active] if player_active and player_active not in ext["player_seen_team"] else [])
        session["team_match"] = _match_own_team(session["own_team"], seen_own)

        # Build revealed-only opponent info (never fabricate hidden moves/items)
        opp_revealed_moves = parsed.get("opponent_revealed_moves", {}).get(opp_active, [])
        opp_revealed_item = ext["opp_revealed_items"].get(opp_active, "") or parsed.get("opponent_item", "")
        opp_revealed_ability = ext["opp_revealed_abilities"].get(opp_active, "")
        opp_revealed_tera = ext["opp_revealed_tera"].get(opp_active, "") or parsed.get("opponent_tera", "")

        state = {
            "turn": parsed.get("turn", 0),
            "player_active": player_active,
            "player_hp": player_hp,
            "player_status": ext["player_status"],
            "player_boosts": ext["player_boosts"],
            "player_remaining": ext["player_remaining"],
            "player_hazards": parsed.get("player_hazards", []),
            "available_moves": player_moves_pp,
            "opp_active": opp_active,
            "opp_hp": opp_hp,
            "opp_status": ext["opp_status"],
            "opp_boosts": ext["opp_boosts"],
            "opp_remaining": ext["opp_remaining"],
            "opp_hazards": parsed.get("opponent_hazards", []),
            "opp_revealed_moves": opp_revealed_moves,
            "opp_revealed_item": opp_revealed_item,
            "opp_revealed_ability": opp_revealed_ability,
            "opp_revealed_tera": opp_revealed_tera,
            "opp_seen_team": ext["opp_seen_team"],
            "weather": parsed.get("weather", ""),
            "terrain": parsed.get("terrain", ""),
            "recent_messages": ext["recent_messages"],
            "is_doubles": ext["is_doubles"] or FORMAT_MAP.get(session["format_id"], {}).get("game_type") == "doubles",
            "active_slots": ext["active_slots"],
            "ended": ext["ended"],
            "winner": ext["winner"],
        }

        own_team = session["own_team"] or []
        engine_fmt = FORMAT_MAP.get(session["format_id"], {}).get("engine_format", "gen9ou")

        # Run AI Recommendation Engine + exact Damage Calculator (when active matchup known)
        recommendation = None
        if player_active and opp_active:
            analysis_payload = {
                "format": engine_fmt,
                "battle_log": battle_log,
                "player_side": session["player_side"],
                "player_name": session["username"],
                "player_team": own_team,
                "player_active": player_active,
                "player_hp": player_hp,
                "opponent_active": opp_active,
                "opponent_hp": opp_hp,
                "opponent_item": opp_revealed_item,
                "opponent_tera": opp_revealed_tera,
                "auto_level": True,
                "level": "high",
            }
            analysis = analyze_battle_state(analysis_payload)
            if not analysis.get("error"):
                best = analysis.get("best_action")
                sugs = analysis.get("suggestions") or []
                alt = sugs[1] if len(sugs) > 1 else None

                # Exact multi-move damage roll enrichment via existing PokémonPilot Damage Calculator
                exact_calc = None
                my_mon = next(
                    (m for m in own_team if _normalize_key(m.get("name") or m.get("species") or "") == _normalize_key(player_active)),
                    None,
                )
                if my_mon and my_mon.get("moves"):
                    moves_clean = [m for m in my_mon["moves"] if str(m or "").strip()][:4]
                    if moves_clean:
                        opp_info = _get_dex_index().get(_normalize_key(opp_active), {})
                        opp_def = {
                            "species": opp_active,
                            "level": 100,
                            "ability": opp_revealed_ability or (list((opp_info.get("abilities") or {}).values())[0] if opp_info.get("abilities") else ""),
                            "item": opp_revealed_item if opp_revealed_item and "(consumed)" not in opp_revealed_item else "",
                            "teraType": "" if engine_fmt == "gen9nationaldex" else opp_revealed_tera,
                            "status": ext["opp_status"],
                            "hpPercent": opp_hp,
                            "boosts": ext["opp_boosts"],
                        }
                        atk_cfg = {
                            "species": player_active,
                            "level": my_mon.get("level", 100),
                            "ability": my_mon.get("ability", ""),
                            "item": my_mon.get("item", ""),
                            "nature": my_mon.get("nature", "Serious"),
                            "evs": my_mon.get("evs") or {},
                            "ivs": my_mon.get("ivs") or {},
                            "status": ext["player_status"],
                            "hpPercent": player_hp,
                            "boosts": ext["player_boosts"],
                        }
                        try:
                            calc_res = smogon_calculate_moves(
                                atk_cfg,
                                opp_def,
                                moves_clean,
                                generation=FORMAT_MAP.get(session["format_id"], {}).get("gen", 9),
                                field={"weather": state["weather"] or "None", "terrain": state["terrain"] or "None"},
                            )
                            if calc_res.get("results"):
                                exact_calc = calc_res["results"]
                                if best and best.get("action_type") == "move":
                                    match_c = next(
                                        (r for r in exact_calc if r.get("success") and _normalize_key(r.get("move")) == _normalize_key(best.get("label"))),
                                        None,
                                    )
                                    if match_c:
                                        best["damage_range"] = f"{match_c['damagePercentRange'][0]}–{match_c['damagePercentRange'][1]}%"
                                        best["ko_note"] = (
                                            "Immune" if (match_c.get("category") != "Status" and match_c.get("damageRange", [0, 0])[1] == 0)
                                            else "Guaranteed KO" if match_c.get("guaranteedKO")
                                            else f"{match_c.get('ohkoChance', 0)}% OHKO" if match_c.get("possibleKO")
                                            else match_c.get("koText") or ""
                                        )
                        except Exception:
                            exact_calc = None

                risks = []
                opp_d = analysis.get("opponent") or {}
                if opp_d.get("can_ko_player"):
                    risks.append(f"Opponent threatens KO with {opp_d.get('threat_move') or 'strongest attack'} (~{opp_d.get('max_incoming_pct', 0)}%).")
                if not (analysis.get("player") or {}).get("faster"):
                    risks.append(f"Likely slower than {opp_active} (watch speed order).")
                if not opp_revealed_item:
                    risks.append("Opponent held item unrevealed — damage ranges may shift.")
                if not opp_revealed_tera and engine_fmt != "gen9nationaldex":
                    risks.append("Opponent Tera Type unrevealed.")
                if len(opp_revealed_moves) < 4:
                    risks.append(f"{4 - len(opp_revealed_moves)} opponent move(s) still unrevealed.")

                recommendation = {
                    "best_action": best,
                    "alternative": alt,
                    "suggestions": sugs[:6],
                    "risks": risks[:4],
                    "damage_calcs": exact_calc,
                    "pattern": analysis.get("pattern"),
                    "speed_comparison": {
                        "player_speed": (analysis.get("player") or {}).get("speed"),
                        "opp_speed": opp_d.get("speed"),
                        "faster": (analysis.get("player") or {}).get("faster"),
                    },
                    "opponent_revealed_only": {
                        "moves": opp_revealed_moves,
                        "item": opp_revealed_item or "Unrevealed",
                        "ability": opp_revealed_ability or "Unrevealed",
                        "tera": opp_revealed_tera or ("N/A (NatDex)" if engine_fmt == "gen9nationaldex" else "Unrevealed"),
                    },
                    "read_only": True,
                }

        win_prob = estimate_win_probability(
            player_alive=state["player_remaining"],
            opp_alive=state["opp_remaining"],
            player_hp_avg=player_hp,
            opp_hp_avg=opp_hp,
            player_active=player_active,
            opp_active=opp_active,
            player_active_hp=player_hp,
            opp_active_hp=opp_hp,
            player_faster=bool((recommendation or {}).get("speed_comparison", {}).get("faster", False)),
            player_hazards=state["player_hazards"],
            opp_hazards=state["opp_hazards"],
            player_status=state["player_status"],
            opp_status=state["opp_status"],
            opp_revealed_count=max(1, len(state["opp_seen_team"])),
            turn=max(1, state["turn"]),
        )

        # Track turn snapshots for post-battle report (deduplicated per turn)
        turn_num = state["turn"] or 1
        if recommendation and recommendation.get("best_action") and turn_num not in session["recorded_turns"]:
            session["recorded_turns"].add(turn_num)
            best_act = recommendation["best_action"]
            session["turn_history"].append({
                "turn": turn_num,
                "player_active": player_active,
                "opp_active": opp_active,
                "chosen_choice": best_act.get("label", ""),
                "chosen_label": best_act.get("label", ""),
                "chosen_score": best_act.get("score", 60),
                "chosen_is_immune": "immune" in str(best_act.get("ko_note") or "").lower(),
                "best_choice": best_act.get("label", ""),
                "best_label": best_act.get("label", ""),
                "best_score": best_act.get("score", 60),
                "best_reason": (best_act.get("reasons") or ["Top strategic option"])[0],
            })

        notifications = _compute_notifications(session, state, recommendation or {}, state["opp_boosts"])

        session["last_state"] = state
        session["last_recommendation"] = recommendation
        session["last_win_prob"] = win_prob
        session["last_updated"] = _now_iso()
        session["last_updated_epoch"] = datetime.now(timezone.utc).timestamp()

        # Battle completion report
        if state["ended"] and not session["ended"]:
            session["ended"] = True
            session["winner"] = state["winner"]
            session["status"] = "finished"
            if _BATTLE_TO_TAB.get(session["battle_id"]) == tab_id:
                _BATTLE_TO_TAB.pop(session["battle_id"], None)
            won = (
                state["winner"] == "tie"
                or (session["username"] and state["winner"].lower() == session["username"].lower())
            )
            result_str = "tie" if state["winner"] == "tie" else ("win" if won else "loss")
            report = generate_coaching_report(session["turn_history"], result=result_str, bot_level="live_coach")
            report["winner"] = state["winner"]
            report["battle_id"] = session["battle_id"]
            report["format_id"] = session["format_id"]
            report["finished_at"] = session["last_updated"]
            session["report"] = report
            try:
                history_store.save_battle_record(
                    source="live_coach",
                    format_id=session["format_id"],
                    result=result_str,
                    turns=state["turn"],
                    performance_score=report.get("performance_score", 0),
                    bot_level="live_coach",
                    opponent_label=ext["p2_name"] if session["player_side"] == "p1" else ext["p1_name"] or "Showdown Opponent",
                    player_team=own_team,
                    opponent_team=state["opp_seen_team"],
                    coaching=report,
                )
            except Exception:
                pass

        return {
            "session": _session_summary(session),
            "state": state,
            "recommendation": recommendation,
            "win_probability": win_prob,
            "notifications": notifications,
            "report": session["report"],
            "read_only": True,
        }


def get_session_report(tab_id):
    with _LOCK:
        session = _SESSIONS.get(tab_id)
        if not session:
            return None
        return {
            "tab_id": tab_id,
            "battle_id": session["battle_id"],
            "status": session["status"],
            "ended": session["ended"],
            "winner": session["winner"],
            "report": session["report"],
        }


def clear_sessions_for_test():
    with _LOCK:
        _SESSIONS.clear()
        _BATTLE_TO_TAB.clear()
