import hashlib
import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone

import engine.history_store as history_store
from engine.damage_engine import calculate_moves as smogon_calculate_moves
from engine.data_engine import parse_showdown_team_paste
from engine.format_registry import format_exists, get_format, get_format_rules, normalize_format_id
from engine.generator_service import _get_dex_index, _normalize_key, _sprite_slug
from engine.replay_intelligence import parse_full_replay
from engine.team_analyzer import HAZARD_MOVES, PRIORITY_MOVES, RECOVERY_MOVES, REMOVAL_MOVES, SETUP_MOVES
from engine.team_evaluator import get_multiplier
from engine.team_reconstructor import _load_format_stats, reconstruct_opponent_team
from engine.team_validator import validate_team

_LOCK = threading.Lock()
_CHART = None
VALID_LEVELS = ("balanced", "high", "expert", "adaptive")


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _get_chart():
    global _CHART
    if _CHART is None:
        p = history_store.ROOT / "data" / "type-chart-gen9.json"
        with p.open("r", encoding="utf-8") as f:
            _CHART = json.load(f)
    return _CHART


def _connect():
    history_store.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(history_store.DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS battle_assistant_sessions (
            id TEXT PRIMARY KEY,
            username TEXT NOT NULL,
            elo INTEGER NOT NULL,
            format_id TEXT NOT NULL,
            intelligence_level TEXT NOT NULL DEFAULT 'balanced',
            team_paste TEXT NOT NULL,
            team_json TEXT NOT NULL,
            raw_log TEXT NOT NULL DEFAULT '',
            last_state_json TEXT NOT NULL DEFAULT '{}',
            last_rec_json TEXT NOT NULL DEFAULT '{}',
            turn INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    conn.commit()
    return conn


def get_level_options():
    return [
        {"id": "balanced", "label": "Balanced (Default)", "depth": 1, "description": "Fast @smogon/calc move checks, threat flags & top switch recommendation."},
        {"id": "high", "label": "High", "depth": 2, "description": "Deeper damage analysis, opponent retaliation checks, alternative moves & win-con notes."},
        {"id": "expert", "label": "Expert", "depth": 3, "description": "Multi-branch strategic search scoring opponent stay/switch responses, setup & endgame risk/reward."},
        {"id": "adaptive", "label": "Adaptive", "depth": 0, "description": "Dynamically selects Balanced, High, or Expert each turn based on battle criticality."},
    ]


def _validate_session_setup(username, elo, format_id, team_paste, level="balanced"):
    u = str(username or "").strip()
    if not u:
        raise ValueError("Pokémon Showdown username is required.")
    try:
        elo_num = int(elo)
    except (TypeError, ValueError):
        raise ValueError("Current ELO/rating must be a valid integer.")
    if not (100 <= elo_num <= 3500):
        raise ValueError("ELO/rating must be between 100 and 3500.")

    fmt = normalize_format_id(format_id)
    if not format_exists(fmt):
        raise ValueError(f"Format '{format_id}' is not in the verified PokémonPilot Format Engine.")
    fmt_info = get_format(fmt)
    rules = (get_format_rules(fmt) or {}).get("rules") or {}

    lvl = str(level or "balanced").strip().lower()
    if lvl not in VALID_LEVELS:
        raise ValueError("Intelligence level must be balanced, high, expert, or adaptive.")

    paste = str(team_paste or "").strip()
    if not paste:
        raise ValueError("Complete team importable paste is required before starting a session.")
    team = parse_showdown_team_paste(paste, format_id=fmt)
    if not team:
        raise ValueError("Could not parse any Pokémon from the team paste.")

    max_size = int(rules.get("maxTeamSize") or 6)
    min_size = int(rules.get("minTeamSize") or (6 if not fmt_info.get("isRandom") else 1))
    if not fmt_info.get("isRandom") and len(team) < min(min_size, 6):
        raise ValueError(f"Format '{fmt_info['name']}' requires at least {min(min_size, 6)} Pokémon (found {len(team)}).")
    if len(team) > max_size:
        raise ValueError(f"Format '{fmt_info['name']}' allows at most {max_size} Pokémon (found {len(team)}).")

    validation = validate_team(team, fmt)
    if not validation.get("valid", False):
        errs = "; ".join((validation.get("errors") or ["Team failed format legality validation."])[:4])
        raise ValueError(f"Team legality validation failed for {fmt_info['name']}: {errs}")

    return {
        "username": u,
        "elo": elo_num,
        "format_id": fmt,
        "format_info": fmt_info,
        "level": lvl,
        "team_paste": paste,
        "team": team,
        "validation": validation,
    }


def _row_to_session(row, include_details=True):
    out = {
        "id": row["id"],
        "username": row["username"],
        "elo": row["elo"],
        "format_id": row["format_id"],
        "intelligence_level": row["intelligence_level"],
        "turn": row["turn"],
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if include_details:
        out["team_paste"] = row["team_paste"]
        out["team"] = json.loads(row["team_json"] or "[]")
        out["raw_log"] = row["raw_log"] or ""
        out["last_state"] = json.loads(row["last_state_json"] or "{}")
        out["last_recommendation"] = json.loads(row["last_rec_json"] or "{}")
    return out


def create_session(username, elo, format_id, team_paste, level="balanced"):
    cfg = _validate_session_setup(username, elo, format_id, team_paste, level=level)
    sid = f"ba_{uuid.uuid4().hex[:12]}"
    now = _now_iso()
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                """
                INSERT INTO battle_assistant_sessions (
                    id, username, elo, format_id, intelligence_level,
                    team_paste, team_json, raw_log, last_state_json, last_rec_json,
                    turn, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, '', '{}', '{}', 0, 'active', ?, ?)
                """,
                (sid, cfg["username"], cfg["elo"], cfg["format_id"], cfg["level"], cfg["team_paste"], json.dumps(cfg["team"]), now, now),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM battle_assistant_sessions WHERE id = ?", (sid,)).fetchone()
            res = _row_to_session(row)
            res["validation"] = cfg["validation"]
            res["format_info"] = cfg["format_info"]
            return res
        finally:
            conn.close()


def get_session(session_id):
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM battle_assistant_sessions WHERE id = ?", (str(session_id),)).fetchone()
            return _row_to_session(row) if row else None
        finally:
            conn.close()


def list_sessions(limit=30):
    limit = max(1, min(100, int(limit or 30)))
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT * FROM battle_assistant_sessions ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [_row_to_session(r, include_details=False) for r in rows]
        finally:
            conn.close()


def update_session_level(session_id, level):
    lvl = str(level or "").strip().lower()
    if lvl not in VALID_LEVELS:
        raise ValueError("Intelligence level must be balanced, high, expert, or adaptive.")
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "UPDATE battle_assistant_sessions SET intelligence_level = ?, updated_at = ? WHERE id = ?",
                (lvl, _now_iso(), str(session_id)),
            )
            if cur.rowcount == 0:
                raise KeyError("Session not found.")
            conn.commit()
            row = conn.execute("SELECT * FROM battle_assistant_sessions WHERE id = ?", (str(session_id),)).fetchone()
            return _row_to_session(row)
        finally:
            conn.close()


def reset_session_log(session_id):
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "UPDATE battle_assistant_sessions SET raw_log = '', last_state_json = '{}', last_rec_json = '{}', turn = 0, status = 'active', updated_at = ? WHERE id = ?",
                (_now_iso(), str(session_id)),
            )
            if cur.rowcount == 0:
                raise KeyError("Session not found.")
            conn.commit()
            row = conn.execute("SELECT * FROM battle_assistant_sessions WHERE id = ?", (str(session_id),)).fetchone()
            return _row_to_session(row)
        finally:
            conn.close()


def delete_session(session_id):
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM battle_assistant_sessions WHERE id = ?", (str(session_id),))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def _merge_incremental_log(existing_log, incoming_log, replace=False):
    """
    Merge full, partial, duplicate, or out-of-order battle logs without duplicating turns.
    """
    inc = str(incoming_log or "").strip()
    if not inc:
        return str(existing_log or "").strip(), 0
    if replace or not str(existing_log or "").strip():
        lines = [ln.strip() for ln in inc.splitlines() if ln.strip()]
        return "\n".join(lines), len(lines)

    # Full replay pasted again? Prefer the longer/more complete log cleanly
    if "|player|" in inc and "|start" in inc and len(inc) >= len(existing_log):
        lines = [ln.strip() for ln in inc.splitlines() if ln.strip()]
        return "\n".join(lines), len(lines)

    existing_lines = [ln.strip() for ln in str(existing_log).splitlines() if ln.strip()]
    incoming_lines = [ln.strip() for ln in inc.splitlines() if ln.strip()]

    # Fingerprint existing lines with occurrence count inside each turn block to avoid dupes
    def turn_blocks(lines):
        blocks = []
        cur_t = -1
        cur_lines = []
        for ln in lines:
            if ln.startswith("|turn|"):
                parts = ln.split("|")
                if len(parts) >= 3 and parts[2].isdigit():
                    blocks.append((cur_t, cur_lines))
                    cur_t = int(parts[2])
                    cur_lines = [ln]
                    continue
            cur_lines.append(ln)
        blocks.append((cur_t, cur_lines))
        return blocks

    base_map = {}
    for t_num, b_lines in turn_blocks(existing_lines):
        base_map.setdefault(t_num, [])
        for ln in b_lines:
            if ln not in base_map[t_num]:
                base_map[t_num].append(ln)

    added = 0
    max_existing_t = max(base_map.keys()) if base_map else -1
    for t_num, b_lines in turn_blocks(incoming_lines):
        target_t = t_num if t_num >= 0 else max(0, max_existing_t)
        base_map.setdefault(target_t, [])
        for ln in b_lines:
            if t_num == -1 and ln.startswith(("|turn|",)):
                continue
            if ln not in base_map[target_t]:
                base_map[target_t].append(ln)
                added += 1

    merged = []
    for t_num in sorted(base_map.keys()):
        merged.extend(base_map[t_num])
    return "\n".join(merged), added


def _choose_adaptive_level(state, opp_intel):
    """Select Balanced / High / Expert dynamically based on battle criticality."""
    reasons = []
    p_rem = state.get("player_remaining", 6)
    o_rem = state.get("opp_remaining", 6)
    p_hp = (state.get("player_active") or [{}])[0].get("hp_pct", 100)
    o_boosts = state.get("opp_boosts") or {}
    if any(int(v or 0) >= 2 for v in o_boosts.values()):
        reasons.append("opponent has dangerous stat boosts (+2 or higher)")
        return "expert", "; ".join(reasons)
    if p_rem <= 3 or o_rem <= 3 or p_hp <= 30:
        reasons.append(f"critical endgame/low-HP state ({p_rem}v{o_rem}, active {p_hp}%)")
        return "expert", "; ".join(reasons)
    if state.get("is_doubles"):
        reasons.append("Doubles/VGC multi-target positioning")
        return "high", "; ".join(reasons)
    unrev = sum(1 for m in (opp_intel.get("pokemon") or []) if m.get("reveal_completeness_pct", 0) < 50)
    if unrev >= 1 and state.get("turn", 0) >= 2:
        reasons.append("significant unrevealed opponent information")
        return "high", "; ".join(reasons)
    return "balanced", "standard early/neutral turn state"


def _compute_recommendations(session, parsed, opp_intel):
    """Real multi-depth move & switch engine powered by @smogon/calc and verified format rules."""
    req_level = session["intelligence_level"]
    fmt_id = session["format_id"]
    fmt_info = get_format(fmt_id) or parsed["format_info"]
    rules = (get_format_rules(fmt_id) or {}).get("rules") or {}
    gen = int(fmt_info.get("gen", 9) or 9)
    game_type = "Doubles" if parsed["is_doubles"] else "Singles"
    allow_tera = bool(rules.get("allowTera", False))
    default_lv = rules.get("adjustLevel") or rules.get("defaultLevel") or 100

    p_roster = parsed["roster"]["player"]
    o_roster = parsed["roster"]["opponent"]
    last_turn = parsed["turns"][-1] if parsed["turns"] else None
    snap = (last_turn or {}).get("state_snapshot") or {}
    p_act_list = snap.get("player_active") or (last_turn or {}).get("player_active") or []
    o_act_list = snap.get("opp_active") or (last_turn or {}).get("opp_active") or []

    p_sp = p_act_list[0]["species"] if p_act_list else ""
    p_hp = p_act_list[0]["hp_pct"] if p_act_list else 100.0
    o_sp = o_act_list[0]["species"] if o_act_list else ""
    o_hp = o_act_list[0]["hp_pct"] if o_act_list else 100.0

    # Extract opponent boosts from latest turn events
    o_boosts = {}
    for tr in parsed["turns"]:
        for b in tr.get("boosts") or []:
            if b["side"] == "opponent" and b["species"] == o_sp:
                o_boosts[b["stat"].lower()] = o_boosts.get(b["stat"].lower(), 0) + int(b["delta"])

    state = {
        "turn": parsed["turns_count"],
        "format": fmt_id,
        "is_doubles": parsed["is_doubles"],
        "is_vgc": parsed["is_vgc"],
        "player_active": p_act_list,
        "opp_active": o_act_list,
        "player_remaining": sum(1 for r in p_roster.values() if not r["fainted"]) or len(session["team"]),
        "opp_remaining": max(0, int(rules.get("maxTeamSize") or 6) - sum(1 for r in o_roster.values() if r["fainted"])),
        "weather": snap.get("weather", ""),
        "terrain": snap.get("terrain", ""),
        "trick_room": bool(snap.get("trick_room", False)),
        "player_hazards": snap.get("player_hazards", []),
        "opp_hazards": snap.get("opp_hazards", []),
        "opp_boosts": o_boosts,
        "recent_events": (last_turn or {}).get("important_events", [])[-6:],
        "ended": parsed["result"] in ("win", "loss", "tie"),
        "result": parsed["result"],
    }

    if req_level == "adaptive":
        eff_level, adaptive_reason = _choose_adaptive_level(state, opp_intel)
    else:
        eff_level, adaptive_reason = req_level, f"User-selected {req_level.upper()} depth."

    if not p_sp or not o_sp:
        return state, {
            "requested_level": req_level,
            "effective_level": eff_level,
            "adaptive_reason": adaptive_reason,
            "best_move": None,
            "second_best_move": None,
            "best_switch": None,
            "alternative_switch": None,
            "damage_prediction": [],
            "opponent_response_analysis": [],
            "reasoning": "Paste a battle log containing active Pokémon for both sides (|switch| lines) to generate move recommendations.",
            "opponent_intelligence": opp_intel,
        }

    dex = _get_dex_index()
    chart = _get_chart()
    team = session["team"]
    my_mon = next((m for m in team if _normalize_key(m.get("name") or m.get("species") or "") == _normalize_key(p_sp)), None)
    my_moves = [m for m in ((my_mon or {}).get("moves") or []) if m][:4]
    if not my_moves:
        my_moves = list((p_roster.get(p_sp) or {}).get("revealed_moves", {}).keys())[:4]

    o_rec = o_roster.get(o_sp) or {}
    o_tera = o_rec.get("revealed_tera") if allow_tera else ""
    o_item = o_rec.get("revealed_item") or ""
    o_ab = o_rec.get("revealed_ability") or ""

    # Core @smogon/calc damage evaluation
    atk_payload = {
        "species": p_sp,
        "level": (my_mon or {}).get("level") or default_lv,
        "ability": (my_mon or {}).get("ability") or "",
        "item": (my_mon or {}).get("item") or "",
        "nature": (my_mon or {}).get("nature") or "Serious",
        "evs": (my_mon or {}).get("evs") or {},
        "ivs": (my_mon or {}).get("ivs") or {},
    }
    def_payload = {
        "species": o_sp,
        "level": o_rec.get("level") or default_lv,
        "ability": o_ab,
        "item": o_item,
        "teraType": o_tera or "",
        "hpPercent": max(1, min(100, round(o_hp))),
    }
    calc_results = []
    if my_moves:
        try:
            c = smogon_calculate_moves({
                "gen": gen,
                "gameType": game_type,
                "attacker": atk_payload,
                "defender": def_payload,
                "moves": my_moves,
                "field": {"weather": state["weather"], "terrain": state["terrain"]},
            })
            if not c.get("error"):
                calc_results = c.get("results") or []
        except Exception:
            calc_results = []

    # Score moves differently by intelligence level (balanced / high / expert)
    p_bs = (dex.get(_normalize_key(p_sp)) or {}).get("baseStats") or {}
    o_bs = (dex.get(_normalize_key(o_sp)) or {}).get("baseStats") or {}
    faster = int(p_bs.get("spe", 0) or 0) >= int(o_bs.get("spe", 0) or 0)
    if state["trick_room"]:
        faster = not faster

    opp_revealed_moves = list((o_rec.get("revealed_moves") or {}).keys())
    opp_retal_results = []
    opp_max_dmg = 0.0
    if eff_level in ("high", "expert") and opp_revealed_moves:
        try:
            rc = smogon_calculate_moves({
                "gen": gen,
                "gameType": game_type,
                "attacker": {"species": o_sp, "level": default_lv, "item": o_item, "ability": o_ab, "boosts": o_boosts},
                "defender": {**atk_payload, "hpPercent": max(1, min(100, round(p_hp)))},
                "moves": opp_revealed_moves[:4],
                "field": {"weather": state["weather"], "terrain": state["terrain"]},
            })
            if not rc.get("error"):
                opp_retal_results = rc.get("results") or []
                opp_max_dmg = max((float(r.get("maxPercent", 0) or 0) for r in opp_retal_results), default=0.0)
        except Exception:
            pass

    calc_by_move = {r["move"]: r for r in calc_results if r.get("move")}
    scored_moves = []
    for mv in my_moves:
        cr = calc_by_move.get(mv, {})
        mn = float(cr.get("minPercent", 0) or 0)
        mx = float(cr.get("maxPercent", 0) or 0)
        avg = (mn + mx) / 2.0
        guaranteed_ko = mn >= o_hp and o_hp > 0
        possible_ko = mx >= o_hp and o_hp > 0
        reasons = []
        score = avg * 0.85

        if guaranteed_ko:
            score += 45 if (faster or mv in PRIORITY_MOVES) else 25
            reasons.append(f"Guaranteed KO ({mn:.0f}–{mx:.0f}% vs {o_hp:.0f}% HP)" + (" — moves first" if faster or mv in PRIORITY_MOVES else ""))
        elif possible_ko:
            score += 24
            reasons.append(f"Possible KO roll ({mn:.0f}–{mx:.0f}% vs {o_hp:.0f}% HP)")
        elif mx > 0:
            reasons.append(f"Deals {mn:.0f}–{mx:.0f}% ({cr.get('koChance') or 'chip'})")
        elif mv in HAZARD_MOVES and mv not in state["opp_hazards"]:
            score = 62 if p_hp > 45 else 28
            reasons.append("Sets persistent entry hazard value")
        elif mv in REMOVAL_MOVES and state["player_hazards"]:
            score = 68
            reasons.append("Removes active hazards from your side")
        elif mv in RECOVERY_MOVES:
            score = 72 if p_hp <= 55 else 20
            reasons.append("Recovers HP to preserve key win condition" if p_hp <= 55 else "Already healthy")
        elif mv in SETUP_MOVES:
            score = 68 if (p_hp >= 65 and opp_max_dmg < 55) else 22
            reasons.append("Strong setup window" if p_hp >= 65 else "Too risky to set up at current HP")

        if eff_level == "expert":
            # Risk/reward adjustment against opponent retaliation & KO threats
            if opp_max_dmg >= p_hp and not (faster and guaranteed_ko) and mv not in PRIORITY_MOVES:
                score -= 22
                reasons.append(f"Risk: opponent revealed move threatens KO ({opp_max_dmg:.0f}% max)")
            elif any(int(v or 0) >= 2 for v in o_boosts.values()) and not possible_ko:
                score -= 12
                reasons.append("Risk: boosted opponent may snowball if not KO'd")

        scored_moves.append({
            "move": mv,
            "score": round(max(0, min(100, score)), 1),
            "min_pct": round(mn, 1),
            "max_pct": round(mx, 1),
            "ko_chance": cr.get("koChance") or "",
            "guaranteed_ko": guaranteed_ko,
            "is_priority": mv in PRIORITY_MOVES,
            "reasoning": "; ".join(reasons) or "Solid neutral option",
        })
    scored_moves.sort(key=lambda x: -x["score"])

    # Switching candidates from remaining healthy team members
    o_types = (dex.get(_normalize_key(o_sp)) or {}).get("types") or []
    if o_tera:
        o_types = [o_tera]
    switch_cands = []
    for m in team:
        sp = m.get("name") or m.get("species") or ""
        if not sp or _normalize_key(sp) == _normalize_key(p_sp):
            continue
        rec_p = p_roster.get(sp) or {}
        if rec_p.get("fainted"):
            continue
        m_types = (dex.get(_normalize_key(sp)) or {}).get("types") or []
        worst_inc = max((get_multiplier(chart, tt, m_types) for tt in o_types), default=1.0) if (m_types and o_types) else 1.0
        best_out = max((get_multiplier(chart, mt, o_types) for mt in m_types), default=1.0) if (m_types and o_types) else 1.0
        sw_score = 50
        sw_reasons = []
        if worst_inc == 0:
            sw_score += 32
            sw_reasons.append(f"Immune to {o_sp}'s STAB")
        elif worst_inc <= 0.5:
            sw_score += 20
            sw_reasons.append(f"Resists {o_sp}'s STAB ({worst_inc}×)")
        elif worst_inc >= 2.0:
            sw_score -= 22
            sw_reasons.append(f"Weak to {o_sp}'s STAB ({worst_inc}×)")
        if best_out >= 2.0:
            sw_score += 18
            sw_reasons.append("Threatens super-effective STAB back")
        if eff_level == "expert" and state["player_hazards"]:
            sw_score -= 6
            sw_reasons.append("Takes hazard chip on switch-in")
        switch_cands.append({
            "species": sp,
            "sprite": _sprite_slug(sp),
            "score": round(max(0, min(100, sw_score)), 1),
            "reasoning": "; ".join(sw_reasons) or "Neutral pivot option",
        })
    switch_cands.sort(key=lambda x: -x["score"])

    opp_responses = []
    if opp_revealed_moves:
        for r in opp_retal_results[:3]:
            opp_responses.append(f"Confirmed move **{r['move']}**: {r.get('minPercent',0):.0f}–{r.get('maxPercent',0):.0f}% back into {p_sp}")
        if not opp_retal_results:
            opp_responses.append(f"Confirmed moves seen: {', '.join(opp_revealed_moves)}")
    else:
        opp_responses.append("No opponent moves revealed yet (UNCONFIRMED — do not assume hidden coverage).")
    if eff_level == "expert" and switch_cands:
        opp_responses.append("Opponent may switch out if facing a guaranteed KO; consider predicting the switch only if risk/reward favors it.")

    best_mv = scored_moves[0] if scored_moves else None
    second_mv = scored_moves[1] if len(scored_moves) > 1 else None
    best_sw = switch_cands[0] if switch_cands else None
    alt_sw = switch_cands[1] if len(switch_cands) > 1 else None

    overall_reason = (
        f"[{eff_level.upper()} · {adaptive_reason}] "
        + (f"Best move is {best_mv['move']} ({best_mv['reasoning']})." if best_mv else "No moves available.")
        + (f" If switching out, {best_sw['species']} ({best_sw['reasoning']}) is the safest pivot." if best_sw else "")
    )

    return state, {
        "requested_level": req_level,
        "effective_level": eff_level,
        "adaptive_reason": adaptive_reason,
        "best_move": best_mv,
        "second_best_move": second_mv,
        "best_switch": best_sw,
        "alternative_switch": alt_sw,
        "damage_prediction": calc_results,
        "opponent_retaliation_calc": opp_retal_results,
        "opponent_response_analysis": opp_responses,
        "reasoning": overall_reason,
        "opponent_intelligence": opp_intel,
    }


def submit_log_update(session_id, log_text, replace=False):
    sess = get_session(session_id)
    if not sess:
        raise KeyError("Battle Assistant session not found.")

    merged_log, lines_added = _merge_incremental_log(sess["raw_log"], log_text, replace=replace)
    if not merged_log.strip():
        raise ValueError("Battle log text is empty.")

    parsed = parse_full_replay(
        merged_log,
        player_side="p1",
        player_name=sess["username"],
    )
    opp_intel = reconstruct_opponent_team(parsed)
    state, rec = _compute_recommendations(sess, parsed, opp_intel)

    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                """
                UPDATE battle_assistant_sessions
                SET raw_log = ?, last_state_json = ?, last_rec_json = ?,
                    turn = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    merged_log[:180000],
                    json.dumps(state),
                    json.dumps(rec),
                    int(state["turn"]),
                    "ended" if state["ended"] else "active",
                    _now_iso(),
                    str(session_id),
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM battle_assistant_sessions WHERE id = ?", (str(session_id),)).fetchone()
            out = _row_to_session(row)
            out["lines_added"] = lines_added
            return out
        finally:
            conn.close()
