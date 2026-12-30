import json
import re
from pathlib import Path

import requests

from engine.battle_assistant import _clean_species_name, _get_moves_index, _parse_hp_pct
from engine.damage_engine import calculate_moves as smogon_calculate_moves
from engine.format_registry import (
    get_format as reg_get_format,
    get_format_rules,
    list_formats as reg_list_formats,
    normalize_format_id as reg_norm_fmt,
)
from engine.generator_service import _get_dex_index, _normalize_key
from engine.post_battle_coach import generate_coaching_report
from engine.team_analyzer import (
    HAZARD_MOVES,
    PRIORITY_MOVES,
    RECOVERY_MOVES,
    REMOVAL_MOVES,
    SETUP_MOVES,
    STATUS_MOVES,
)
from engine.team_evaluator import get_multiplier

_CHART = None
_REPLAY_ID_RE = re.compile(r"^[A-Za-z0-9]+-\d+(?:-[A-Za-z0-9]+)?$")
_URL_ID_RE = re.compile(r"^https?://replay\.pokemonshowdown\.com/([A-Za-z0-9\-]+)(?:\.log|\.json)?(?:\?.*)?$", re.I)

_SCREEN_MOVES = {"Reflect", "Light Screen", "Aurora Veil"}
_WEATHER_MAP = {
    "raindance": "Rain",
    "sunnyday": "Sun",
    "sandstorm": "Sand",
    "snowscape": "Snow",
    "snow": "Snow",
    "hail": "Hail",
}
_TERRAIN_MAP = {
    "electricterrain": "Electric",
    "grassyterrain": "Grassy",
    "mistyterrain": "Misty",
    "psychicterrain": "Psychic",
}
_IMMUNITY_ABILITIES = {
    "levitate": "Ground",
    "earth eater": "Ground",
    "flash fire": "Fire",
    "well-baked body": "Fire",
    "water absorb": "Water",
    "storm drain": "Water",
    "dry skin": "Water",
    "volt absorb": "Electric",
    "lightning rod": "Electric",
    "motor drive": "Electric",
    "sap sipper": "Grass",
    "good as gold": "Status",
}
_STATUS_LABELS = {
    "brn": "Burn",
    "par": "Paralysis",
    "psn": "Poison",
    "tox": "Toxic",
    "slp": "Sleep",
    "frz": "Freeze",
}
_MAX_CALC_CHECKS = 12


def _get_chart():
    global _CHART
    if _CHART is None:
        path = Path(__file__).resolve().parent.parent / "data" / "type-chart-gen9.json"
        with path.open("r", encoding="utf-8") as f:
            _CHART = json.load(f)
    return _CHART


def extract_replay_id(url_or_id):
    """Safely extract and validate a Pokémon Showdown replay ID from URL or bare ID."""
    raw = str(url_or_id or "").strip()
    if not raw:
        raise ValueError("Replay URL or ID is empty.")
    m = _URL_ID_RE.match(raw)
    if m:
        return m.group(1)
    if raw.startswith(("http://", "https://")):
        raise ValueError("Only public https://replay.pokemonshowdown.com/ URLs are supported.")
    cleaned = re.sub(r"\.(log|json)$", "", raw, flags=re.I)
    if _REPLAY_ID_RE.match(cleaned):
        return cleaned
    raise ValueError("Invalid Pokémon Showdown replay URL or replay ID (expected e.g. gen9ou-1234567890).")


def fetch_replay_input(url_or_id):
    """Fetch raw log text from Pokémon Showdown by URL or Replay ID."""
    replay_id = extract_replay_id(url_or_id)
    log_url = f"https://replay.pokemonshowdown.com/{replay_id}.log"
    resp = requests.get(log_url, headers={"User-Agent": "PokemonPilot/1.0"}, timeout=15)
    resp.raise_for_status()
    if not resp.text or not resp.text.strip():
        raise ValueError(f"Replay '{replay_id}' returned an empty battle log.")
    return resp.text, replay_id, f"https://replay.pokemonshowdown.com/{replay_id}"


def detect_replay_format(log_text, replay_id=""):
    """Map |tier| tag or replay ID prefix to a verified PokémonPilot format entry."""
    tier_raw = ""
    gen_hint = 9
    for ln in str(log_text or "").splitlines():
        s = ln.strip()
        if s.startswith("|gen|"):
            parts = s.split("|")
            if len(parts) >= 3 and parts[2].isdigit():
                gen_hint = int(parts[2])
        elif s.startswith("|tier|"):
            parts = s.split("|", 2)
            if len(parts) >= 3:
                tier_raw = parts[2].strip()
                break

    candidates = []
    if replay_id and "-" in replay_id:
        candidates.append(reg_norm_fmt(replay_id.split("-", 1)[0]))
    if tier_raw:
        norm = re.sub(r"[^a-z0-9]", "", tier_raw.lower())
        candidates.append(norm)
        # Map "[Gen 9] National Dex" -> gen9nationaldex
        candidates.append(norm.replace("nationaldexou", "nationaldex"))

    for cand in candidates:
        if cand and reg_get_format(cand):
            info = reg_get_format(cand)
            return info["id"], tier_raw or info["name"], info

    # Fuzzy fallback against verified format names
    if tier_raw:
        low = tier_raw.lower()
        for fmt in reg_list_formats():
            if fmt["name"].lower() == low:
                return fmt["id"], tier_raw, fmt

    is_doubles = bool(re.search(r"doubles|vgc|2v2", f"{tier_raw} {replay_id}", re.I))
    fallback_id = "gen9doublesou" if is_doubles else ("gen9nationaldex" if "national dex" in tier_raw.lower() else "gen9ou")
    info = reg_get_format(fallback_id)
    if info:
        # Respect explicit gen hint if unmatched
        return fallback_id, tier_raw or info["name"], {**info, "gen": gen_hint}
    return fallback_id, tier_raw or fallback_id, {"id": fallback_id, "name": fallback_id, "gen": gen_hint, "gameType": "doubles" if is_doubles else "singles"}


def _parse_details(details_str, default_level=100):
    """Extract species, level, gender, shiny from Showdown details string (e.g. 'Great Tusk, L50, M, shiny')."""
    parts = [p.strip() for p in str(details_str or "").split(",") if p.strip()]
    species = _clean_species_name(parts[0]) if parts else ""
    level = default_level
    gender = ""
    shiny = False
    for tok in parts[1:]:
        if re.fullmatch(r"L\d{1,3}", tok):
            level = int(tok[1:])
        elif tok in ("M", "F"):
            gender = tok
        elif tok.lower() == "shiny":
            shiny = True
    return species, level, gender, shiny


def _slot_key(ident):
    tok = str(ident or "").split(":", 1)[0].strip().lower()
    return tok if re.fullmatch(r"p[12][ab]", tok) else ""


def _parse_hp_fraction(hp_tok):
    s = str(hp_tok or "").strip()
    if "fnt" in s.lower():
        return 0, 100, 0
    m = re.match(r"(\d+)/(\d+)", s)
    if m:
        cur, mx = int(m.group(1)), int(m.group(2))
        pct = round((cur / mx) * 100, 1) if mx > 0 else 0
        return cur, mx, pct
    pct = _parse_hp_pct(s)
    return pct, 100, pct


def _new_mon_record(species, level=None, gender="", shiny=False):
    return {
        "species": species,
        "level": level,
        "level_confidence": "CONFIRMED" if level is not None else "UNKNOWN",
        "gender": gender or None,
        "gender_confidence": "CONFIRMED" if gender else "UNKNOWN",
        "shiny": shiny,
        "revealed_moves": {},
        "revealed_ability": None,
        "ability_confidence": "UNKNOWN",
        "revealed_item": None,
        "item_consumed": False,
        "item_confidence": "UNKNOWN",
        "revealed_tera": None,
        "tera_confidence": "UNKNOWN",
        "fainted": False,
        "knockouts_scored": 0,
        "damage_dealt_pct": 0.0,
        "damage_taken_pct": 0.0,
        "turns_active": 0,
        "final_hp_pct": 100.0,
        "status": "",
    }


def _extract_source_clause(line):
    m = re.search(r"\[from\]\s*([^|]+)", line, re.I)
    return m.group(1).strip() if m else ""


def _calc_alternative_ko(attacker_sp, defender_sp, moves, format_info, weather="", terrain="", defender_hp_pct=100.0, defender_tera=""):
    """Verify actual KO / damage % using PokémonPilot's deterministic @smogon/calc engine."""
    if not attacker_sp or not defender_sp or not moves:
        return None
    try:
        rules = format_info.get("rules") or {}
        lv = rules.get("adjustLevel") or rules.get("defaultLevel") or 100
        res = smogon_calculate_moves({
            "gen": int(format_info.get("gen", 9) or 9),
            "gameType": "Doubles" if format_info.get("gameType") == "doubles" else "Singles",
            "attacker": {"species": attacker_sp, "level": lv},
            "defender": {
                "species": defender_sp,
                "level": lv,
                "hpPercent": max(1, min(100, round(defender_hp_pct))),
                "teraType": defender_tera if format_info.get("allowTera") else "",
            },
            "moves": moves[:4],
            "field": {
                "weather": weather or "",
                "terrain": terrain or "",
            },
        })
        if res.get("error"):
            return None
        return res.get("results") or []
    except Exception:
        return None


def parse_full_replay(log_text, player_side="p1", player_name="", replay_id="", replay_url=""):
    """Parse complete Pokémon Showdown replay protocol across Singles, Doubles, VGC, NatDex & Past Gens."""
    raw = str(log_text or "").strip()
    if not raw:
        raise ValueError("Replay log is empty.")

    dex = _get_dex_index()
    moves_index = _get_moves_index()
    fmt_id, tier_label, fmt_info = detect_replay_format(raw, replay_id=replay_id)
    rules = get_format_rules(fmt_id) or {}
    rule_flags = rules.get("rules") or fmt_info.get("rules") or {}
    default_level = rule_flags.get("adjustLevel") or rule_flags.get("defaultLevel") or 100
    is_doubles = fmt_info.get("gameType") == "doubles" or bool(re.search(r"doubles|vgc|2v2", tier_label, re.I))
    is_vgc = bool(fmt_info.get("isVGC") or "vgc" in tier_label.lower() or "vgc" in fmt_id.lower())

    def canonical(sp_raw):
        clean = _clean_species_name(sp_raw)
        info = dex.get(_normalize_key(clean))
        return info["name"] if info else clean

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    p_names = {"p1": "", "p2": ""}
    p_elos = {"p1": None, "p2": None}
    winner_name = ""
    is_tie = False
    has_protocol = False

    for ln in lines:
        if ln.startswith("|"):
            has_protocol = True
        if ln.startswith("|player|"):
            parts = ln.split("|")
            if len(parts) >= 4 and parts[2] in ("p1", "p2"):
                if parts[3].strip():
                    p_names[parts[2]] = parts[3].strip()
                if len(parts) >= 6 and parts[5].strip().isdigit():
                    p_elos[parts[2]] = int(parts[5].strip())
        elif ln.startswith("|win|"):
            parts = ln.split("|", 2)
            winner_name = parts[2].strip() if len(parts) >= 3 else ""
        elif ln == "|tie" or ln.startswith("|tie|"):
            is_tie = True
        elif ln.startswith("|gametype|") and "doubles" in ln.lower():
            is_doubles = True

    if not has_protocol:
        raise ValueError("Input does not look like a Pokémon Showdown replay log (missing protocol tags like |turn|, |move|, |switch|).")

    p_side = "p2" if str(player_side).lower() == "p2" else "p1"
    if player_name:
        for s, nm in p_names.items():
            if nm and nm.lower() == player_name.strip().lower():
                p_side = s
                break
    o_side = "p1" if p_side == "p2" else "p2"

    roster = {"p1": {}, "p2": {}}
    nick_to_sp = {}
    slot_active = {}  # p1a -> species
    slot_hp = {}      # p1a -> hp_pct
    hazards = {"p1": [], "p2": []}
    screens = {"p1": [], "p2": []}
    weather = ""
    terrain = ""
    trick_room = False

    # Turn-by-turn accumulation
    turns = []
    cur_turn = None
    speed_observations = []
    turn_move_order = []  # (side, species, move_name, priority)
    last_attacker = {}    # target_slot -> (atk_side, atk_species, move_name)
    revealed_up_to_turn = {"p1": {}, "p2": {}}

    def ensure_mon(side, sp, level=None, gender="", shiny=False):
        sp = canonical(sp)
        if not sp:
            return None
        if sp not in roster[side]:
            roster[side][sp] = _new_mon_record(sp, level=level, gender=gender, shiny=shiny)
        else:
            rec = roster[side][sp]
            if level is not None and rec["level"] is None:
                rec["level"] = level
                rec["level_confidence"] = "CONFIRMED"
            if gender and not rec["gender"]:
                rec["gender"] = gender
                rec["gender_confidence"] = "CONFIRMED"
            if shiny:
                rec["shiny"] = True
        return roster[side][sp]

    def active_list(side):
        keys = [f"{side}a", f"{side}b"] if is_doubles else [f"{side}a"]
        return [
            {"slot": k, "species": slot_active[k], "hp_pct": slot_hp.get(k, 100.0)}
            for k in keys if k in slot_active and slot_active[k]
        ]

    def start_turn(tnum):
        nonlocal cur_turn, turn_move_order
        if cur_turn is not None:
            finalize_turn()
        turn_move_order = []
        # Increment turns active
        for s in ("p1", "p2"):
            for k in (f"{s}a", f"{s}b"):
                sp = slot_active.get(k)
                if sp and sp in roster[s]:
                    roster[s][sp]["turns_active"] += 1
        cur_turn = {
            "turn": tnum,
            "player_active": active_list(p_side),
            "opp_active": active_list(o_side),
            "moves": [],
            "damage": [],
            "heals": [],
            "switches": [],
            "knockouts": [],
            "abilities_activated": [],
            "items_activated": [],
            "boosts": [],
            "statuses": [],
            "tera_activations": [],
            "field_events": [],
            "important_events": [],
            "known_opp_abilities_before": {
                sp: rec["revealed_ability"]
                for sp, rec in roster[o_side].items()
                if rec["revealed_ability"]
            },
            "known_opp_tera_before": {
                sp: rec["revealed_tera"]
                for sp, rec in roster[o_side].items()
                if rec["revealed_tera"]
            },
            "known_opp_items_before": {
                sp: rec["revealed_item"]
                for sp, rec in roster[o_side].items()
                if rec["revealed_item"]
            },
        }

    def finalize_turn():
        nonlocal cur_turn
        if cur_turn is None:
            return
        # Record mathematically valid speed observations (same priority, no Trick Room, no switch)
        if not trick_room and len(turn_move_order) >= 2:
            m1, m2 = turn_move_order[0], turn_move_order[1]
            if m1[0] != m2[0] and m1[3] == m2[3] == 0 and m1[1] and m2[1]:
                speed_observations.append({
                    "turn": cur_turn["turn"],
                    "faster_side": m1[0],
                    "faster_species": m1[1],
                    "slower_side": m2[0],
                    "slower_species": m2[1],
                    "moves": [m1[2], m2[2]],
                    "note": "Observed turn order with standard priority outside Trick Room (possible Choice Scarf/weather/ability modifiers noted).",
                })
        cur_turn["state_snapshot"] = {
            "weather": weather,
            "terrain": terrain,
            "trick_room": trick_room,
            "player_hazards": list(hazards[p_side]),
            "opp_hazards": list(hazards[o_side]),
            "player_screens": list(screens[p_side]),
            "opp_screens": list(screens[o_side]),
            "player_remaining": sum(1 for r in roster[p_side].values() if not r["fainted"]),
            "opp_remaining": sum(1 for r in roster[o_side].values() if not r["fainted"]),
            "player_active": active_list(p_side),
            "opp_active": active_list(o_side),
        }
        turns.append(cur_turn)
        cur_turn = None

    def resolve_sp(ident):
        s = ident[:2]
        nick = ident.split(":", 1)[1].strip() if ":" in ident else ""
        slot = _slot_key(ident)
        if f"{s}:{nick}" in nick_to_sp:
            return s, nick_to_sp[f"{s}:{nick}"]
        if slot in slot_active:
            return s, slot_active[slot]
        return s, canonical(nick)

    for ln in lines:
        if not ln.startswith("|"):
            continue
        parts = ln.split("|")
        tag = parts[1] if len(parts) > 1 else ""

        if tag == "turn" and len(parts) >= 3 and parts[2].isdigit():
            start_turn(int(parts[2]))

        elif tag == "poke" and len(parts) >= 4 and parts[2] in ("p1", "p2"):
            sp, lv, gen_d, sh = _parse_details(parts[3], default_level=default_level)
            ensure_mon(parts[2], sp, level=lv if "L" in parts[3] else None, gender=gen_d, shiny=sh)

        elif tag in ("switch", "drag", "replace") and len(parts) >= 5:
            ident = parts[2]
            side = ident[:2]
            if side not in ("p1", "p2"):
                continue
            slot = _slot_key(ident) or f"{side}a"
            sp, lv, gen_d, sh = _parse_details(parts[3], default_level=default_level)
            sp = canonical(sp)
            nick = ident.split(":", 1)[1].strip() if ":" in ident else sp
            nick_to_sp[f"{side}:{nick}"] = sp
            _, _, hp_pct = _parse_hp_fraction(parts[4])
            prev_sp = slot_active.get(slot, "")
            slot_active[slot] = sp
            slot_hp[slot] = hp_pct
            rec = ensure_mon(side, sp, level=lv, gender=gen_d, shiny=sh)
            if rec:
                rec["final_hp_pct"] = hp_pct
                for st in _STATUS_LABELS:
                    if f" {st}" in parts[4].lower():
                        rec["status"] = st
            if cur_turn is not None:
                cur_turn["switches"].append({
                    "side": "player" if side == p_side else "opponent",
                    "slot": slot,
                    "kind": tag,
                    "from_species": prev_sp,
                    "to_species": sp,
                    "hp_pct": hp_pct,
                })
                if side == p_side and not any(a["slot"] == slot for a in cur_turn["player_active"]):
                    cur_turn["player_active"] = active_list(p_side)
                if side == o_side and not any(a["slot"] == slot for a in cur_turn["opp_active"]):
                    cur_turn["opp_active"] = active_list(o_side)

        elif tag == "move" and len(parts) >= 4:
            ident = parts[2]
            side, sp = resolve_sp(ident)
            if side not in ("p1", "p2"):
                continue
            mv_name = parts[3].strip()
            target_ident = parts[4].strip() if len(parts) >= 5 else ""
            t_side, t_sp = resolve_sp(target_ident) if target_ident.startswith(("p1", "p2")) else ("", "")
            rec = ensure_mon(side, sp)
            if rec and mv_name:
                rec["revealed_moves"][mv_name] = rec["revealed_moves"].get(mv_name, 0) + 1
            mv_info = moves_index.get(_normalize_key(mv_name), {})
            prio = int(mv_info.get("priority", 0) or 0)
            if not any(m[0] == side and m[1] == sp for m in turn_move_order):
                turn_move_order.append((side, sp, mv_name, prio))
            if target_ident.startswith(("p1", "p2")):
                t_slot = _slot_key(target_ident) or f"{t_side}a"
                last_attacker[t_slot] = (side, sp, mv_name)
            if cur_turn is not None:
                cur_turn["moves"].append({
                    "side": "player" if side == p_side else "opponent",
                    "species": sp,
                    "move": mv_name,
                    "type": mv_info.get("type", ""),
                    "category": mv_info.get("category", ""),
                    "base_power": int(mv_info.get("basePower", 0) or 0),
                    "target_species": t_sp,
                    "flags": [],
                    "damage_pct": 0.0,
                })

        elif tag in ("-immune", "-supereffective", "-resisted", "-crit", "-miss", "-fail") and len(parts) >= 3:
            if cur_turn is not None and cur_turn["moves"]:
                flag = tag.lstrip("-")
                cur_turn["moves"][-1]["flags"].append(flag)
                if flag in ("immune", "crit", "supereffective"):
                    mv = cur_turn["moves"][-1]
                    lbl = {"immune": "NO EFFECT", "crit": "CRITICAL HIT", "supereffective": "Super Effective"}[flag]
                    cur_turn["important_events"].append(f"{mv['species']}'s {mv['move']}: {lbl}")

        elif tag == "-damage" and len(parts) >= 4:
            ident = parts[2]
            side, sp = resolve_sp(ident)
            slot = _slot_key(ident) or f"{side}a"
            prev_hp = slot_hp.get(slot, 100.0)
            _, _, new_hp = _parse_hp_fraction(parts[3])
            delta = round(max(0.0, prev_hp - new_hp), 1)
            slot_hp[slot] = new_hp
            src = _extract_source_clause(ln)
            rec = ensure_mon(side, sp)
            if rec:
                rec["damage_taken_pct"] = round(rec["damage_taken_pct"] + delta, 1)
                rec["final_hp_pct"] = new_hp
            atk_side, atk_sp, atk_mv = ("", "", "")
            if not src and slot in last_attacker:
                atk_side, atk_sp, atk_mv = last_attacker[slot]
                if atk_side in roster and atk_sp in roster[atk_side]:
                    roster[atk_side][atk_sp]["damage_dealt_pct"] = round(
                        roster[atk_side][atk_sp]["damage_dealt_pct"] + delta, 1
                    )
            if cur_turn is not None:
                cur_turn["damage"].append({
                    "target_side": "player" if side == p_side else "opponent",
                    "target_species": sp,
                    "attacker_species": atk_sp,
                    "move": atk_mv,
                    "delta_pct": delta,
                    "new_hp_pct": new_hp,
                    "source": src or "move",
                })
                if not src and cur_turn["moves"]:
                    cur_turn["moves"][-1]["damage_pct"] = round(cur_turn["moves"][-1]["damage_pct"] + delta, 1)

        elif tag == "-heal" and len(parts) >= 4:
            ident = parts[2]
            side, sp = resolve_sp(ident)
            slot = _slot_key(ident) or f"{side}a"
            prev_hp = slot_hp.get(slot, 100.0)
            _, _, new_hp = _parse_hp_fraction(parts[3])
            delta = round(max(0.0, new_hp - prev_hp), 1)
            slot_hp[slot] = new_hp
            src = _extract_source_clause(ln)
            rec = ensure_mon(side, sp)
            if rec:
                rec["final_hp_pct"] = new_hp
                if src.lower().startswith("item:"):
                    item_nm = src.split(":", 1)[1].strip()
                    rec["revealed_item"] = item_nm
                    rec["item_confidence"] = "CONFIRMED"
            if cur_turn is not None:
                cur_turn["heals"].append({
                    "side": "player" if side == p_side else "opponent",
                    "species": sp,
                    "delta_pct": delta,
                    "new_hp_pct": new_hp,
                    "source": src or "move",
                })

        elif tag == "faint" and len(parts) >= 3:
            ident = parts[2]
            side, sp = resolve_sp(ident)
            slot = _slot_key(ident) or f"{side}a"
            slot_hp[slot] = 0.0
            rec = ensure_mon(side, sp)
            if rec:
                rec["fainted"] = True
                rec["final_hp_pct"] = 0.0
            ko_by = ""
            if slot in last_attacker and last_attacker[slot][0] != side:
                a_s, a_sp, _ = last_attacker[slot]
                ko_by = a_sp
                if a_s in roster and a_sp in roster[a_s]:
                    roster[a_s][a_sp]["knockouts_scored"] += 1
            if cur_turn is not None:
                cur_turn["knockouts"].append({
                    "side": "player" if side == p_side else "opponent",
                    "species": sp,
                    "ko_by": ko_by,
                })
                cur_turn["important_events"].append(f"{sp} fainted!" + (f" (KO by {ko_by})" if ko_by else ""))

        elif tag in ("-item", "-enditem") and len(parts) >= 4:
            side, sp = resolve_sp(parts[2])
            item_nm = parts[3].strip()
            rec = ensure_mon(side, sp)
            if rec and item_nm:
                rec["revealed_item"] = item_nm
                rec["item_confidence"] = "CONFIRMED"
                if tag == "-enditem":
                    rec["item_consumed"] = True
            if cur_turn is not None:
                cur_turn["items_activated"].append({
                    "side": "player" if side == p_side else "opponent",
                    "species": sp,
                    "item": item_nm,
                    "consumed": tag == "-enditem",
                })

        elif tag == "-ability" and len(parts) >= 4:
            side, sp = resolve_sp(parts[2])
            ab_nm = parts[3].strip()
            rec = ensure_mon(side, sp)
            if rec and ab_nm:
                rec["revealed_ability"] = ab_nm
                rec["ability_confidence"] = "CONFIRMED"
            if cur_turn is not None:
                cur_turn["abilities_activated"].append({
                    "side": "player" if side == p_side else "opponent",
                    "species": sp,
                    "ability": ab_nm,
                })

        elif tag == "-terastallize" and len(parts) >= 4:
            side, sp = resolve_sp(parts[2])
            t_type = parts[3].strip()
            rec = ensure_mon(side, sp)
            if rec and t_type:
                rec["revealed_tera"] = t_type
                rec["tera_confidence"] = "CONFIRMED"
            if cur_turn is not None:
                cur_turn["tera_activations"].append({
                    "side": "player" if side == p_side else "opponent",
                    "species": sp,
                    "tera_type": t_type,
                })
                cur_turn["important_events"].append(f"{sp} Terastallized into {t_type}!")

        elif tag == "-status" and len(parts) >= 4:
            side, sp = resolve_sp(parts[2])
            st = parts[3].strip().lower()
            rec = ensure_mon(side, sp)
            if rec:
                rec["status"] = st
            if cur_turn is not None:
                cur_turn["statuses"].append({
                    "side": "player" if side == p_side else "opponent",
                    "species": sp,
                    "status": _STATUS_LABELS.get(st, st.upper()),
                })

        elif tag == "-curestatus" and len(parts) >= 3:
            side, sp = resolve_sp(parts[2])
            rec = ensure_mon(side, sp)
            if rec:
                rec["status"] = ""

        elif tag in ("-boost", "-unboost") and len(parts) >= 5:
            side, sp = resolve_sp(parts[2])
            stat = parts[3].strip().upper()
            try:
                amt = int(parts[4].strip())
            except ValueError:
                amt = 0
            delta = amt if tag == "-boost" else -amt
            if cur_turn is not None and amt > 0:
                cur_turn["boosts"].append({
                    "side": "player" if side == p_side else "opponent",
                    "species": sp,
                    "stat": stat,
                    "delta": delta,
                })
                if delta >= 2 and stat in ("ATK", "SPA", "SPE"):
                    cur_turn["important_events"].append(f"{sp} boosted {stat} {delta:+d}")

        elif tag == "-weather" and len(parts) >= 3:
            w = re.sub(r"[^a-z]", "", parts[2].lower())
            weather = "" if w == "none" else _WEATHER_MAP.get(w, parts[2].strip())
            if cur_turn is not None:
                cur_turn["field_events"].append(f"Weather: {weather or 'Cleared'}")

        elif tag == "-fieldstart" and len(parts) >= 3:
            f_txt = parts[2].replace("move: ", "").strip()
            fk = re.sub(r"[^a-z]", "", f_txt.lower())
            if fk in _TERRAIN_MAP:
                terrain = _TERRAIN_MAP[fk]
            elif "trickroom" in fk:
                trick_room = True
            if cur_turn is not None:
                cur_turn["field_events"].append(f"Field started: {f_txt}")

        elif tag == "-fieldend" and len(parts) >= 3:
            f_txt = parts[2].replace("move: ", "").strip()
            fk = re.sub(r"[^a-z]", "", f_txt.lower())
            if fk in _TERRAIN_MAP and terrain == _TERRAIN_MAP[fk]:
                terrain = ""
            elif "trickroom" in fk:
                trick_room = False
            if cur_turn is not None:
                cur_turn["field_events"].append(f"Field ended: {f_txt}")

        elif tag == "-sidestart" and len(parts) >= 4:
            s = parts[2][:2]
            eff = parts[3].replace("move: ", "").strip()
            if s in ("p1", "p2"):
                if eff in _SCREEN_MOVES:
                    if eff not in screens[s]:
                        screens[s].append(eff)
                elif eff not in hazards[s]:
                    hazards[s].append(eff)
            if cur_turn is not None:
                cur_turn["field_events"].append(f"{'Your' if s == p_side else 'Opponent'} side: +{eff}")

        elif tag == "-sideend" and len(parts) >= 4:
            s = parts[2][:2]
            eff = parts[3].replace("move: ", "").strip()
            if s in ("p1", "p2"):
                if eff in screens[s]:
                    screens[s].remove(eff)
                elif eff in hazards[s]:
                    hazards[s].remove(eff)
            if cur_turn is not None:
                cur_turn["field_events"].append(f"{'Your' if s == p_side else 'Opponent'} side: -{eff}")

        # Always capture revealed [from] item / ability on any line
        if "[from] item:" in ln.lower():
            m = re.search(r"\|(p[12][ab]?:[^|]+)\|.*\[from\]\s*item:\s*([^|]+)", ln, re.I)
            if m:
                s, sp = resolve_sp(m.group(1))
                rec = ensure_mon(s, sp)
                if rec:
                    rec["revealed_item"] = m.group(2).strip()
                    rec["item_confidence"] = "CONFIRMED"
        if "[from] ability:" in ln.lower():
            m = re.search(r"\|(p[12][ab]?:[^|]+)\|.*\[from\]\s*ability:\s*([^|]+)", ln, re.I)
            if m:
                s, sp = resolve_sp(m.group(1))
                rec = ensure_mon(s, sp)
                if rec:
                    rec["revealed_ability"] = m.group(2).strip()
                    rec["ability_confidence"] = "CONFIRMED"

    finalize_turn()

    is_incomplete = not winner_name and not is_tie
    if is_incomplete:
        result = "incomplete"
    elif is_tie:
        result = "tie"
    elif p_names[p_side] and winner_name.lower() == p_names[p_side].lower():
        result = "win"
    else:
        result = "loss"

    return {
        "replay_id": replay_id,
        "replay_url": replay_url,
        "format": fmt_id,
        "format_label": tier_label,
        "format_info": fmt_info,
        "gen": int(fmt_info.get("gen", 9) or 9),
        "game_type": "doubles" if is_doubles else "singles",
        "is_doubles": is_doubles,
        "is_vgc": is_vgc,
        "player_side": p_side,
        "opp_side": o_side,
        "player_name": p_names[p_side] or p_side,
        "opponent_name": p_names[o_side] or o_side,
        "player_elo": p_elos[p_side],
        "opponent_elo": p_elos[o_side],
        "winner": winner_name or ("Tie" if is_tie else "Incomplete"),
        "result": result,
        "is_incomplete": is_incomplete,
        "turns_count": len(turns),
        "turns": turns,
        "roster": {
            "player": roster[p_side],
            "opponent": roster[o_side],
        },
        "player_team_species": list(roster[p_side].keys()),
        "opponent_team_species": list(roster[o_side].keys()),
        "speed_observations": speed_observations,
    }


def analyze_turns(parsed, run_calc=True):
    """Grade every turn strictly using information available at that turn + @smogon/calc checks."""
    dex = _get_dex_index()
    moves_index = _get_moves_index()
    chart = _get_chart()
    fmt_info = parsed["format_info"]
    player_roster = parsed["roster"]["player"]

    def get_types(sp, tera_type=""):
        if tera_type:
            return [tera_type]
        info = dex.get(_normalize_key(sp), {})
        return info.get("types", [])

    turn_reviews = []
    coach_input = []
    calc_checks_used = 0

    for t in parsed["turns"]:
        p_act_list = t["player_active"]
        o_act_list = t["opp_active"]
        p_sp = p_act_list[0]["species"] if p_act_list else ""
        o_sp = o_act_list[0]["species"] if o_act_list else ""
        p_hp = p_act_list[0]["hp_pct"] if p_act_list else 100.0
        o_hp = o_act_list[0]["hp_pct"] if o_act_list else 100.0
        p_moves = [m for m in t["moves"] if m["side"] == "player"]
        p_switches = [sw for sw in t["switches"] if sw["side"] == "player" and sw["kind"] == "switch"]
        o_tera = t["known_opp_tera_before"].get(o_sp, "")
        o_ab = t["known_opp_abilities_before"].get(o_sp, "")
        snap = t["state_snapshot"]

        # Only check alternatives among moves already seen on this Pokémon (no hindsight about hidden moves!)
        known_own_moves = list((player_roster.get(p_sp) or {}).get("revealed_moves", {}).keys())

        findings = []
        calc_verification = None
        chosen_label = "No action logged"
        chosen_score = 55
        best_label = chosen_label
        best_score = 55
        best_reason = "Maintained battle position"
        chosen_is_immune = False

        if p_moves:
            mv = p_moves[0]
            chosen_label = mv["move"]
            m_type = mv["type"]
            m_cat = mv["category"]
            m_bp = mv["base_power"]
            o_types = get_types(o_sp, o_tera)
            p_types = get_types(p_sp)
            mult = get_multiplier(chart, m_type, o_types) if (m_cat in ("Physical", "Special") and o_types) else 1.0
            stab = 1.5 if (m_type and m_type in p_types) else 1.0

            # Was immunity ALREADY revealed or obvious from visible type?
            ab_imm = bool(o_ab and _IMMUNITY_ABILITIES.get(o_ab.lower()) in (m_type, "Status" if m_cat == "Status" else ""))
            if "immune" in mv["flags"] and (mult == 0 or ab_imm):
                chosen_is_immune = True
                chosen_score = -15
                findings.append({"kind": "mistake", "tag": "Attacked into immunity", "detail": f"{o_sp} was known to be immune to {mv['move']}."})
                best_label = "Switch / Non-immune coverage"
                best_score = 68
                best_reason = f"Avoid wasting a turn into {o_sp}'s immunity."
            elif "immune" in mv["flags"]:
                # Hidden immunity (unrevealed Tera or ability) — NOT a hindsight mistake!
                chosen_score = 52
                findings.append({"kind": "reasonable", "tag": "Hidden immunity", "detail": f"{mv['move']} hit an immunity that was not previously revealed."})
            elif m_cat in ("Physical", "Special"):
                chosen_score = min(100, round((m_bp or 65) * mult * stab * 0.55))
                best_score = chosen_score
                best_label = mv["move"]
                best_reason = f"{mult}× effective" + (" + STAB" if stab > 1 else "")
                if mult >= 2.0:
                    findings.append({"kind": "good", "tag": "Super-effective hit", "detail": f"{mv['move']} hit {o_sp} for {mv['damage_pct']}% ({mult}×)."})
                if mv["damage_pct"] >= 45:
                    findings.append({"kind": "good", "tag": "High damage output", "detail": f"{mv['move']} dealt {mv['damage_pct']}% damage."})
            else:
                if mv["move"] in HAZARD_MOVES:
                    if mv["move"] in snap["opp_hazards"] and len(t["field_events"]) == 0:
                        chosen_score = 10
                        findings.append({"kind": "mistake", "tag": "Hazard management", "detail": f"{mv['move']} was already active."})
                        best_score = 60
                        best_label = "Attack or switch"
                        best_reason = "Avoid repeating an already-active hazard."
                    else:
                        chosen_score = 68 if p_hp > 45 else 35
                        findings.append({"kind": "good" if p_hp > 45 else "suboptimal", "tag": "Hazard timing", "detail": f"Set {mv['move']} at {p_hp}% HP."})
                elif mv["move"] in REMOVAL_MOVES:
                    chosen_score = 72
                    findings.append({"kind": "good", "tag": "Hazard control", "detail": f"Used {mv['move']} to manage field hazards."})
                elif mv["move"] in RECOVERY_MOVES:
                    chosen_score = 78 if p_hp <= 60 else 25
                    findings.append({"kind": "good" if p_hp <= 60 else "suboptimal", "tag": "Resource management", "detail": f"Recovered at {p_hp}% HP."})
                elif mv["move"] in SETUP_MOVES:
                    chosen_score = 70 if p_hp >= 55 else 25
                    findings.append({"kind": "good" if p_hp >= 55 else "suboptimal", "tag": "Setup timing", "detail": f"Used {mv['move']} at {p_hp}% HP."})
                elif mv["move"] in STATUS_MOVES:
                    chosen_score = 58
                    findings.append({"kind": "good", "tag": "Status pressure", "detail": f"Used {mv['move']}."})
                best_score = max(best_score, chosen_score)
                if best_label == "No action logged":
                    best_label = mv["move"]

            # Real @smogon/calc check for potential missed KO when opponent survived or low HP
            opp_survived = not any(ko["side"] == "opponent" and ko["species"] == o_sp for ko in t["knockouts"])
            if (
                run_calc
                and calc_checks_used < _MAX_CALC_CHECKS
                and opp_survived
                and o_sp
                and p_sp
                and known_own_moves
                and (o_hp <= 60 or chosen_is_immune or mult < 1.0)
            ):
                calc_checks_used += 1
                results = _calc_alternative_ko(
                    p_sp, o_sp, known_own_moves, fmt_info,
                    weather=snap["weather"], terrain=snap["terrain"],
                    defender_hp_pct=o_hp, defender_tera=o_tera,
                )
                if results:
                    best_calc = max(results, key=lambda r: float(r.get("maxPercent", 0) or 0))
                    calc_verification = {
                        "attacker": p_sp,
                        "defender": o_sp,
                        "checked_moves": [
                            {
                                "move": r.get("move"),
                                "min_pct": round(float(r.get("minPercent", 0) or 0), 1),
                                "max_pct": round(float(r.get("maxPercent", 0) or 0), 1),
                                "ko_chance": r.get("koChance", ""),
                            }
                            for r in results
                        ],
                    }
                    if best_calc.get("move") and best_calc.get("move") != mv["move"]:
                        if float(best_calc.get("minPercent", 0) or 0) >= o_hp:
                            best_label = best_calc["move"]
                            best_score = 92
                            best_reason = f"@smogon/calc: guaranteed KO ({round(best_calc['minPercent'])}–{round(best_calc['maxPercent'])}% vs {o_hp}% HP)"
                            findings.append({
                                "kind": "mistake",
                                "tag": "Missed KO opportunity",
                                "detail": f"{best_calc['move']} could have KO'd {o_sp} ({round(best_calc['minPercent'])}–{round(best_calc['maxPercent'])}% calc vs {o_hp}% HP).",
                            })
                        elif float(best_calc.get("maxPercent", 0) or 0) >= float((mv.get("damage_pct") or 0) + 22):
                            findings.append({
                                "kind": "suboptimal",
                                "tag": "Stronger revealed move",
                                "detail": f"{best_calc['move']} projects {round(best_calc['minPercent'])}–{round(best_calc['maxPercent'])}% on {o_sp} (neutral baseline calc).",
                            })

        elif p_switches:
            sw = p_switches[0]
            chosen_label = f"Switch → {sw['to_species']}"
            chosen_score = 62
            best_label = chosen_label
            best_score = 62
            best_reason = "Positioning switch"
            findings.append({"kind": "reasonable", "tag": "Switch", "detail": f"Switched {sw['from_species'] or 'active'} → {sw['to_species']}."})

        # Flag opponent KO or big swing against player
        for ko in t["knockouts"]:
            if ko["side"] == "player":
                findings.append({"kind": "swing_against", "tag": "Knockout lost", "detail": f"{ko['species']} fainted" + (f" to {ko['ko_by']}" if ko["ko_by"] else "") + "."})
            else:
                findings.append({"kind": "swing_for", "tag": "Knockout scored", "detail": f"KO'd {ko['species']}" + (f" with {ko['ko_by']}" if ko["ko_by"] else "") + "."})

        # Compute turn swing metric for turning-point detection
        dmg_for = sum(d["delta_pct"] for d in t["damage"] if d["target_side"] == "opponent")
        dmg_against = sum(d["delta_pct"] for d in t["damage"] if d["target_side"] == "player")
        ko_for = sum(1 for k in t["knockouts"] if k["side"] == "opponent")
        ko_against = sum(1 for k in t["knockouts"] if k["side"] == "player")
        boost_mag = sum(abs(b["delta"]) for b in t["boosts"])
        tera_mag = len(t["tera_activations"]) * 25
        swing_score = round((ko_for - ko_against) * 100 + (dmg_for - dmg_against), 1)
        impact_score = round((ko_for + ko_against) * 100 + dmg_for + dmg_against + boost_mag * 18 + tera_mag, 1)

        turn_reviews.append({
            **t,
            "chosen_action": chosen_label,
            "best_alternative": best_label,
            "score": chosen_score,
            "findings": findings,
            "calc_verification": calc_verification,
            "swing_score": swing_score,
            "impact_score": impact_score,
        })

        coach_input.append({
            "turn": t["turn"],
            "player_active": p_sp,
            "opp_active": o_sp,
            "chosen_choice": chosen_label,
            "chosen_label": chosen_label,
            "chosen_score": chosen_score,
            "chosen_is_immune": chosen_is_immune,
            "best_choice": best_label,
            "best_label": best_label,
            "best_score": best_score,
            "best_reason": best_reason,
        })

    coaching = generate_coaching_report(coach_input, result=parsed["result"], bot_level="replay")
    return turn_reviews, coaching, calc_checks_used


def explain_battle_outcome(parsed, turn_reviews, coaching):
    """Build evidence-backed 'Why Did I Win or Lose?' explanation with turning points & confidence."""
    res = parsed["result"]
    p_roster = parsed["roster"]["player"]
    o_roster = parsed["roster"]["opponent"]

    p_fainted = sum(1 for r in p_roster.values() if r["fainted"])
    o_fainted = sum(1 for r in o_roster.values() if r["fainted"])
    p_dmg = round(sum(r["damage_dealt_pct"] for r in p_roster.values()), 1)
    o_dmg = round(sum(r["damage_dealt_pct"] for r in o_roster.values()), 1)

    # Top turning points sorted by real event impact
    ranked_tp = sorted(turn_reviews, key=lambda tr: -tr["impact_score"])[:5]
    turning_points = []
    for tr in ranked_tp:
        if tr["impact_score"] <= 0:
            continue
        summary_bits = list(tr["important_events"])
        if not summary_bits and tr["damage"]:
            top_d = max(tr["damage"], key=lambda d: d["delta_pct"])
            summary_bits.append(f"{top_d['attacker_species'] or top_d['source']} dealt {top_d['delta_pct']}% to {top_d['target_species']}")
        turning_points.append({
            "turn": tr["turn"],
            "swing_score": tr["swing_score"],
            "impact_score": tr["impact_score"],
            "summary": " · ".join(summary_bits[:2]) or f"Major momentum shift on Turn {tr['turn']}",
            "matchup": f"{tr['player_active'][0]['species'] if tr['player_active'] else '—'} vs {tr['opp_active'][0]['species'] if tr['opp_active'] else '—'}",
        })

    # Biggest mistake & best decision from coaching
    c_turns = coaching.get("turns") or []
    mistakes = [ct for ct in c_turns if ct["verdict"] == "mistake"]
    most_imp_mistake = max(mistakes, key=lambda m: m.get("score_delta", 0), default=None)
    excellents = [ct for ct in c_turns if ct["verdict"] == "excellent"]
    best_decision = max(turn_reviews, key=lambda tr: tr["swing_score"], default=None)
    opp_strongest = min(turn_reviews, key=lambda tr: tr["swing_score"], default=None)

    # Matchup weaknesses (opponent threats ranked by real KOs + damage dealt to player)
    weakness_rows = sorted(
        o_roster.values(),
        key=lambda r: (r["knockouts_scored"] * 100 + r["damage_dealt_pct"]),
        reverse=True,
    )
    matchup_weaknesses = [
        {
            "species": r["species"],
            "knockouts": r["knockouts_scored"],
            "damage_dealt_pct": r["damage_dealt_pct"],
            "moves_seen": list(r["revealed_moves"].keys()),
            "reason": f"Scored {r['knockouts_scored']} KO(s) and dealt {r['damage_dealt_pct']}% total damage.",
        }
        for r in weakness_rows
        if r["knockouts_scored"] > 0 or r["damage_dealt_pct"] >= 35
    ][:4]

    # Main reason grounded in confirmed facts
    if res == "incomplete":
        main_reason = "Battle log is incomplete (no |win| or |tie| tag recorded)."
        confidence = "Low"
    elif res == "win":
        if o_fainted - p_fainted >= 2:
            main_reason = f"Won via decisive KO advantage ({o_fainted} opponent KOs vs {p_fainted} lost) and {p_dmg}% total damage dealt."
        elif turning_points:
            main_reason = f"Won by securing key momentum on Turn {turning_points[0]['turn']} ({turning_points[0]['summary']})."
        else:
            main_reason = f"Out-traded the opponent ({p_dmg}% dealt vs {o_dmg}% received)."
        confidence = "High" if parsed["turns_count"] >= 6 else "Medium"
    elif res == "loss":
        if most_imp_mistake:
            main_reason = f"Lost momentum after Turn {most_imp_mistake['turn']} ({most_imp_mistake['why']})"
        elif matchup_weaknesses:
            top_w = matchup_weaknesses[0]
            main_reason = f"Struggled to answer {top_w['species']} ({top_w['knockouts']} KO(s), {top_w['damage_dealt_pct']}% damage dealt)."
        else:
            main_reason = f"Lost on attrition ({o_dmg}% damage taken vs {p_dmg}% dealt)."
        confidence = "High" if parsed["turns_count"] >= 6 else "Medium"
    else:
        main_reason = f"Battle ended in a tie after {parsed['turns_count']} turns."
        confidence = "Medium"

    missed_opps = [
        f"Turn {tr['turn']}: {f['detail']}"
        for tr in turn_reviews
        for f in tr["findings"]
        if f["tag"] in ("Missed KO opportunity", "Stronger revealed move")
    ][:5]

    confirmed_facts = [
        f"Format: {parsed['format_label']} ({parsed['game_type']})",
        f"Result: {res.upper()} after {parsed['turns_count']} turns ({o_fainted} opp fainted vs {p_fainted} player fainted)",
        f"Total logged HP% damage: You dealt {p_dmg}%, Opponent dealt {o_dmg}%",
    ]
    if matchup_weaknesses:
        confirmed_facts.append(f"Top opposing damage dealer: {matchup_weaknesses[0]['species']} ({matchup_weaknesses[0]['damage_dealt_pct']}%)")

    return {
        "result": res,
        "confidence": confidence,
        "main_reason": main_reason,
        "turning_points": turning_points,
        "most_important_mistake": {
            "turn": most_imp_mistake["turn"],
            "actual_action": most_imp_mistake["actual_action"],
            "better_alternative": most_imp_mistake["better_alternative"],
            "why": most_imp_mistake["why"],
        } if most_imp_mistake else None,
        "best_decision": {
            "turn": best_decision["turn"],
            "action": best_decision["chosen_action"],
            "swing_score": best_decision["swing_score"],
            "summary": " · ".join(best_decision["important_events"][:2]) or f"Swing of +{best_decision['swing_score']} HP%/KO value",
        } if best_decision and best_decision["swing_score"] > 0 else None,
        "opponent_strongest_decision": {
            "turn": opp_strongest["turn"],
            "swing_score": opp_strongest["swing_score"],
            "summary": " · ".join(opp_strongest["important_events"][:2]) or f"Opponent gained {abs(opp_strongest['swing_score'])} value",
        } if opp_strongest and opp_strongest["swing_score"] < 0 else None,
        "missed_opportunities": missed_opps,
        "matchup_weaknesses": matchup_weaknesses,
        "recommended_improvements": coaching.get("recommendations") or [],
        "confirmed_facts": confirmed_facts,
        "strategic_interpretations_note": "Confirmed events are pulled directly from the replay protocol; turning-point scores, mistake tags, and recommendations are strategic interpretations using only information revealed up to each turn.",
    }


def analyze_replay_intelligence(log_text, player_side="p1", player_name="", replay_id="", replay_url="", run_calc=True):
    """Master Phase 1 pipeline: full parse + hindsight-free turn analysis + outcome explanation."""
    parsed = parse_full_replay(
        log_text,
        player_side=player_side,
        player_name=player_name,
        replay_id=replay_id,
        replay_url=replay_url,
    )
    turn_reviews, coaching, calc_checks_used = analyze_turns(parsed, run_calc=run_calc)
    outcome = explain_battle_outcome(parsed, turn_reviews, coaching)

    from engine.team_reconstructor import reconstruct_opponent_team, reconstructed_to_showdown_paste
    opp_recon = reconstruct_opponent_team(parsed)
    opp_paste = reconstructed_to_showdown_paste(opp_recon["pokemon"], allow_tera=opp_recon["allow_tera"])

    return {
        "overview": {
            "replay_id": parsed["replay_id"],
            "replay_url": parsed["replay_url"],
            "format": parsed["format"],
            "format_label": parsed["format_label"],
            "gen": parsed["gen"],
            "game_type": parsed["game_type"],
            "is_doubles": parsed["is_doubles"],
            "is_vgc": parsed["is_vgc"],
            "player_name": parsed["player_name"],
            "opponent_name": parsed["opponent_name"],
            "player_side": parsed["player_side"],
            "player_elo": parsed["player_elo"],
            "opponent_elo": parsed["opponent_elo"],
            "winner": parsed["winner"],
            "result": parsed["result"],
            "is_incomplete": parsed["is_incomplete"],
            "turns_count": parsed["turns_count"],
            "player_team_species": parsed["player_team_species"],
            "opponent_team_species": parsed["opponent_team_species"],
            "performance_score": coaching["performance_score"],
            "calc_checks_performed": calc_checks_used,
        },
        "turns": turn_reviews,
        "outcome": outcome,
        "coaching": coaching,
        "roster": parsed["roster"],
        "opponent_reconstruction": opp_recon,
        "opponent_showdown_paste": opp_paste,
        "predicted_complete_paste": opp_recon.get("predicted_complete_paste", opp_paste),
        "predicted_complete_team": opp_recon.get("predicted_complete_team", []),
        "speed_observations": parsed["speed_observations"],
        "format_info": parsed["format_info"],
    }
