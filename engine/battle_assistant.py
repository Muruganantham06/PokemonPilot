import json
import re
from engine.node_runner import run_node_script
from collections import Counter
from pathlib import Path

from engine.generator_service import (
    _get_dex_index,
    _get_format_bundle,
    _normalize_key,
    _sanitize_pokemon_for_showdown,
    _sprite_slug,
    _validate_format_id,
)
from engine.speed_evaluator import calculate_speed, get_item_speed, get_nature_data
from engine.team_analyzer import (
    HAZARD_MOVES,
    PIVOT_MOVES,
    PRIORITY_MOVES,
    RECOVERY_MOVES,
    REMOVAL_MOVES,
    SCREEN_MOVES,
    SETUP_MOVES,
    STATUS_MOVES,
)
from engine.team_evaluator import get_multiplier

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
TYPE_CHART_FILE = DATA_DIR / "type-chart-gen9.json"
DEX_FILE = DATA_DIR / "showdown-gen9.json"
JS_BATCH_CALC = ROOT / "batch-damage-calculator.js"

ASSISTANT_LEVELS = [
    {
        "id": "default",
        "label": "Default (Medium)",
        "short": "Default",
        "description": "Low Elo focus — safe, reliable damage, KOs, hazards, and clean switches.",
    },
    {
        "id": "high",
        "label": "High",
        "short": "High",
        "description": "Mid/High Elo — reads opponent patterns, usage sets, hazards, and switch-ins.",
    },
    {
        "id": "advanced",
        "label": "Advanced",
        "short": "Advanced",
        "description": "Top ladder — EV mindgames, double-switches, mid-ground pivots, and Tera threats.",
    },
]

LEVEL_MAP = {item["id"]: item for item in ASSISTANT_LEVELS}

DEFAULT_THRESHOLDS = {
    "default_max": 1300,
    "high_max": 1650,
}

_STATIC_CACHE = {
    "type_chart": None,
    "moves_by_name": None,
    "nature_data": None,
}


def _get_type_chart():
    if _STATIC_CACHE["type_chart"] is None:
        with TYPE_CHART_FILE.open("r", encoding="utf-8") as f:
            _STATIC_CACHE["type_chart"] = json.load(f)
    return _STATIC_CACHE["type_chart"]


def _get_moves_index():
    if _STATIC_CACHE["moves_by_name"] is None:
        with DEX_FILE.open("r", encoding="utf-8") as f:
            dex = json.load(f)
        _STATIC_CACHE["moves_by_name"] = {
            _normalize_key(m["name"]): m
            for m in dex.get("moves", [])
            if isinstance(m, dict) and m.get("name")
        }
        _STATIC_CACHE["nature_data"] = get_nature_data(dex)
    return _STATIC_CACHE["moves_by_name"]


def _get_nature_map():
    if _STATIC_CACHE["nature_data"] is None:
        _get_moves_index()
    return _STATIC_CACHE["nature_data"]


def get_assistant_options():
    return {
        "levels": ASSISTANT_LEVELS,
        "default_thresholds": DEFAULT_THRESHOLDS,
        "formats": [
            {"id": "gen9ou", "label": "Gen 9 OU"},
            {"id": "gen9nationaldex", "label": "National Dex OU"},
        ],
    }


def resolve_level(opponent_elo=None, auto_level=True, manual_level="default", thresholds=None):
    th = thresholds or {}
    try:
        default_max = int(th.get("default_max", DEFAULT_THRESHOLDS["default_max"]))
    except (TypeError, ValueError):
        default_max = DEFAULT_THRESHOLDS["default_max"]
    try:
        high_max = int(th.get("high_max", DEFAULT_THRESHOLDS["high_max"]))
    except (TypeError, ValueError):
        high_max = DEFAULT_THRESHOLDS["high_max"]

    if high_max <= default_max:
        high_max = default_max + 200

    manual = str(manual_level or "default").strip().lower()
    if manual not in LEVEL_MAP:
        manual = "default"

    elo_num = None
    if opponent_elo not in (None, ""):
        try:
            elo_num = int(float(opponent_elo))
        except (TypeError, ValueError):
            elo_num = None

    if not auto_level or elo_num is None:
        return {
            "level": manual,
            "label": LEVEL_MAP[manual]["label"],
            "auto": bool(auto_level),
            "opponent_elo": elo_num,
            "reason": "Manual level selected" if not auto_level else "No Elo detected — using selected fallback level",
            "thresholds": {"default_max": default_max, "high_max": high_max},
        }

    if elo_num < default_max:
        lvl = "default"
        reason = f"Opponent Elo {elo_num} < {default_max} → Default (Medium)"
    elif elo_num < high_max:
        lvl = "high"
        reason = f"Opponent Elo {elo_num} ({default_max}–{high_max - 1}) → High"
    else:
        lvl = "advanced"
        reason = f"Opponent Elo {elo_num} ≥ {high_max} → Advanced"

    return {
        "level": lvl,
        "label": LEVEL_MAP[lvl]["label"],
        "auto": True,
        "opponent_elo": elo_num,
        "reason": reason,
        "thresholds": {"default_max": default_max, "high_max": high_max},
    }


def _parse_hp_pct(hp_str):
    if not hp_str:
        return 100
    s = str(hp_str).strip()
    if "fnt" in s.lower():
        return 0
    m = re.search(r"(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)", s)
    if m:
        cur, mx = float(m.group(1)), float(m.group(2))
        return max(0, min(100, round((cur / max(mx, 1)) * 100)))
    m2 = re.search(r"(\d+(?:\.\d+)?)\s*%", s)
    if m2:
        return max(0, min(100, round(float(m2.group(1)))))
    return 100


def _clean_species_name(raw):
    s = str(raw or "").split(",")[0].strip()
    s = re.sub(r"\s*\(.*?\)\s*$", "", s).strip()
    return s


def _classify_move_behavior(move_name, moves_index):
    mv = str(move_name or "").strip()
    if mv in SETUP_MOVES:
        return "setup"
    if mv in HAZARD_MOVES:
        return "hazards"
    if mv in PIVOT_MOVES:
        return "pivot"
    if mv in RECOVERY_MOVES:
        return "recovery"
    if mv in STATUS_MOVES or mv in REMOVAL_MOVES or mv in SCREEN_MOVES:
        return "status"
    info = moves_index.get(_normalize_key(mv), {})
    if info.get("category") in ("Physical", "Special"):
        return "attack"
    return "status"


def parse_showdown_log(log_text, player_side="p1", known_player_name=""):
    """
    Parse either raw Pokémon Showdown protocol logs (`|move|...`, `|switch|...`, `|turn|...`)
    OR plain copied battle log text from play.pokemonshowdown.com.
    """
    moves_index = _get_moves_index()
    dex_index = _get_dex_index()

    player_side = "p2" if str(player_side).lower() == "p2" else "p1"
    opp_side = "p1" if player_side == "p2" else "p2"

    result = {
        "turn": 0,
        "format": None,
        "player_elo": None,
        "opponent_elo": None,
        "player_name": known_player_name or "",
        "opponent_name": "",
        "weather": "",
        "terrain": "",
        "player_active": "",
        "player_hp": 100,
        "opponent_active": "",
        "opponent_hp": 100,
        "opponent_tera": "",
        "opponent_item": "",
        "opponent_ability": "",
        "opponent_team": [],
        "opponent_revealed_moves": {},
        "opponent_actions": [],
        "opponent_hazards": [],
        "player_hazards": [],
        "pattern_counts": {
            "attack": 0,
            "switch": 0,
            "setup": 0,
            "hazards": 0,
            "pivot": 0,
            "recovery": 0,
            "status": 0,
        },
    }

    text = str(log_text or "")
    if not text.strip():
        return result

    opp_seen = []
    nick_to_species = {}

    def record_opp_species(sp):
        clean = _clean_species_name(sp)
        if not clean:
            return ""
        info = dex_index.get(_normalize_key(clean))
        canonical = info["name"] if info else clean
        if canonical not in opp_seen:
            opp_seen.append(canonical)
        result["opponent_revealed_moves"].setdefault(canonical, [])
        return canonical

    def record_opp_move(sp, mv):
        canonical = record_opp_species(sp)
        move_clean = str(mv or "").strip()
        if not move_clean:
            return
        if move_clean not in result["opponent_revealed_moves"][canonical]:
            result["opponent_revealed_moves"][canonical].append(move_clean)
        kind = _classify_move_behavior(move_clean, moves_index)
        result["pattern_counts"][kind] = result["pattern_counts"].get(kind, 0) + 1
        result["opponent_actions"].append({"kind": kind, "species": canonical, "detail": move_clean})

    lines = [line.strip() for line in text.splitlines() if line.strip()]

    # Detect player side automatically if known_player_name matches |player|
    if known_player_name:
        for line in lines:
            if line.startswith("|player|"):
                parts = line.split("|")
                if len(parts) >= 4 and parts[3].strip().lower() == known_player_name.strip().lower():
                    if parts[2] in ("p1", "p2"):
                        player_side = parts[2]
                        opp_side = "p1" if player_side == "p2" else "p2"

    for line in lines:
        # Format detection
        if line.startswith("|tier|"):
            tier_low = line.lower()
            if "national dex" in tier_low or "nationaldex" in tier_low:
                result["format"] = "gen9nationaldex"
            elif "gen 9] ou" in tier_low or "gen9ou" in tier_low:
                result["format"] = "gen9ou"

        # Protocol lines
        if line.startswith("|"):
            parts = line.split("|")
            tag = parts[1] if len(parts) > 1 else ""

            if tag == "player" and len(parts) >= 4:
                side = parts[2]
                name = parts[3].strip()
                rating = parts[5].strip() if len(parts) >= 6 else ""
                if side == player_side:
                    if name:
                        result["player_name"] = name
                    if rating.isdigit():
                        result["player_elo"] = int(rating)
                elif side == opp_side:
                    if name:
                        result["opponent_name"] = name
                    if rating.isdigit():
                        result["opponent_elo"] = int(rating)

            elif tag == "raw" and "rating:" in line.lower():
                m_rat = re.search(r"rating:\s*(\d{3,4})", line, re.I)
                if m_rat:
                    val = int(m_rat.group(1))
                    if result["opponent_name"] and result["opponent_name"].lower() in line.lower():
                        result["opponent_elo"] = val
                    elif result["opponent_elo"] is None:
                        result["opponent_elo"] = val

            elif tag == "turn" and len(parts) >= 3 and parts[2].isdigit():
                result["turn"] = int(parts[2])

            elif tag == "poke" and len(parts) >= 4 and parts[2] == opp_side:
                record_opp_species(parts[3])

            elif tag in ("switch", "drag") and len(parts) >= 5:
                ident = parts[2]
                species = _clean_species_name(parts[3])
                hp_pct = _parse_hp_pct(parts[4])
                nick = ident.split(":", 1)[1].strip() if ":" in ident else species
                nick_to_species[f"{ident[:2]}:{nick}"] = species
                if ident.startswith(opp_side):
                    canonical = record_opp_species(species)
                    result["opponent_active"] = canonical
                    result["opponent_hp"] = hp_pct
                    if tag == "switch" and result["turn"] > 0:
                        result["pattern_counts"]["switch"] += 1
                        result["opponent_actions"].append({"kind": "switch", "species": canonical, "detail": f"Switched in {canonical}"})
                elif ident.startswith(player_side):
                    result["player_active"] = species
                    result["player_hp"] = hp_pct

            elif tag == "move" and len(parts) >= 4:
                ident = parts[2]
                move_name = parts[3].strip()
                nick = ident.split(":", 1)[1].strip() if ":" in ident else ""
                sp = nick_to_species.get(f"{ident[:2]}:{nick}", nick)
                if ident.startswith(opp_side):
                    record_opp_move(sp, move_name)

            elif tag in ("-damage", "-heal") and len(parts) >= 4:
                ident = parts[2]
                hp_pct = _parse_hp_pct(parts[3])
                if ident.startswith(opp_side):
                    result["opponent_hp"] = hp_pct
                elif ident.startswith(player_side):
                    result["player_hp"] = hp_pct

            elif tag == "-terastallize" and len(parts) >= 4:
                if parts[2].startswith(opp_side):
                    result["opponent_tera"] = parts[3].strip()

            elif tag == "-weather" and len(parts) >= 3:
                w = parts[2].strip()
                result["weather"] = "" if w.lower() == "none" else w

            elif tag == "-fieldstart" and len(parts) >= 3:
                if "Terrain" in parts[2]:
                    result["terrain"] = parts[2].replace("move: ", "").strip()

            elif tag == "-sidestart" and len(parts) >= 4:
                side = parts[2][:2]
                hazard = parts[3].replace("move: ", "").strip()
                if side == opp_side and hazard not in result["opponent_hazards"]:
                    result["opponent_hazards"].append(hazard)
                elif side == player_side and hazard not in result["player_hazards"]:
                    result["player_hazards"].append(hazard)

            elif tag == "-sideend" and len(parts) >= 4:
                side = parts[2][:2]
                hazard = parts[3].replace("move: ", "").strip()
                if side == opp_side and hazard in result["opponent_hazards"]:
                    result["opponent_hazards"].remove(hazard)
                elif side == player_side and hazard in result["player_hazards"]:
                    result["player_hazards"].remove(hazard)

            elif tag == "-ability" and len(parts) >= 4 and parts[2].startswith(opp_side):
                result["opponent_ability"] = parts[3].strip()

            elif tag in ("-item", "-enditem") and len(parts) >= 4 and parts[2].startswith(opp_side):
                result["opponent_item"] = "" if tag == "-enditem" else parts[3].strip()

            continue

        # Plain-text Showdown screen copy fallback
        m_turn = re.match(r"Turn\s+(\d+)", line, re.I)
        if m_turn:
            result["turn"] = int(m_turn.group(1))
            continue

        m_elo = re.search(r"(?:rating|elo)\s*[:=]\s*(\d{3,4})", line, re.I)
        if m_elo:
            val = int(m_elo.group(1))
            if result["opponent_elo"] is None:
                result["opponent_elo"] = val

        m_opp_send = re.search(r"sent out\s+([A-Za-z0-9\-'. ]+?)!", line)
        if m_opp_send:
            sp = record_opp_species(m_opp_send.group(1))
            if result["opponent_name"] and line.lower().startswith(result["opponent_name"].lower()):
                result["opponent_active"] = sp
                if result["turn"] > 0:
                    result["pattern_counts"]["switch"] += 1
            elif not result["opponent_active"]:
                result["opponent_active"] = sp

        m_opp_move = re.search(r"The opposing\s+([A-Za-z0-9\-'. ]+?)\s+used\s+([A-Za-z0-9\-'. ]+?)!", line, re.I)
        if m_opp_move:
            sp = record_opp_species(m_opp_move.group(1))
            result["opponent_active"] = sp
            record_opp_move(sp, m_opp_move.group(2))
            continue

        m_opp_hp = re.search(r"The opposing\s+.+?\((\d+(?:\.\d+)?)%", line, re.I)
        if m_opp_hp:
            result["opponent_hp"] = round(float(m_opp_hp.group(1)))

    result["opponent_team"] = opp_seen
    return result


def _estimate_opponent_set(species, format_bundle, revealed=None):
    """Build a best-estimate opponent set using revealed info + Smogon stats."""
    revealed = revealed or {}
    stats_pokemon = format_bundle["stats"].get("pokemon", {})
    record = stats_pokemon.get(species, {})

    def top_key(d, fallback=""):
        if not isinstance(d, dict) or not d:
            return fallback
        return max(d.items(), key=lambda x: x[1])[0]

    ability = revealed.get("ability") or top_key(record.get("abilities", {}))
    item = revealed.get("item") or top_key(record.get("items", {}))
    tera = revealed.get("tera") or top_key(record.get("teraTypes", {}))

    nature = "Serious"
    evs = {"hp": 0, "atk": 0, "def": 0, "spa": 0, "spd": 0, "spe": 0}
    spreads = record.get("spreads", {})
    if isinstance(spreads, dict) and spreads:
        best_spread = top_key(spreads)
        try:
            nat, ev_str = best_spread.split(":", 1)
            vals = [int(v) for v in ev_str.split("/")]
            if len(vals) == 6:
                nature = nat
                evs = dict(zip(["hp", "atk", "def", "spa", "spd", "spe"], vals))
        except (ValueError, AttributeError):
            pass

    move_usage = record.get("moves", {})
    top_moves = [
        {"name": m, "pct": round(float(p) * 100, 1)}
        for m, p in sorted(move_usage.items(), key=lambda x: -x[1])[:6]
    ] if isinstance(move_usage, dict) else []

    top_items = [
        {"name": it, "pct": round(float(p) * 100, 1)}
        for it, p in sorted(record.get("items", {}).items(), key=lambda x: -x[1])[:3]
    ] if isinstance(record.get("items"), dict) else []

    return {
        "species": species,
        "ability": ability,
        "item": item,
        "nature": nature,
        "evs": evs,
        "teraType": tera if tera and tera != "Nothing" else None,
        "probable_moves": top_moves,
        "probable_items": top_items,
        "usage_pct": round(
            float(record.get("usage", {}).get("weighted", record.get("usage", {}).get("real", 0)) or 0) * 100,
            2,
        ),
    }


def _run_damage_batch(requests_list):
    if not requests_list:
        return []
    try:
        proc = run_node_script(JS_BATCH_CALC, json.dumps(requests_list), timeout=20, cwd=ROOT)
        if proc.returncode == 0 and proc.stdout.strip():
            return json.loads(proc.stdout)
    except Exception:
        pass
    return [{"success": False} for _ in requests_list]


def analyze_opponent_pattern(parsed_log, opp_set):
    counts = parsed_log.get("pattern_counts", {})
    total = sum(counts.values())
    attack_n = counts.get("attack", 0)
    switch_n = counts.get("switch", 0)
    setup_n = counts.get("setup", 0)
    hazard_n = counts.get("hazards", 0)
    pivot_n = counts.get("pivot", 0)
    recovery_n = counts.get("recovery", 0)
    status_n = counts.get("status", 0)

    if total == 0:
        archetype = "Unknown (Turn 1 / No history yet)"
        probs = {"attack": 55, "switch": 25, "setup_or_status": 20}
    else:
        passive = recovery_n + status_n + hazard_n
        if switch_n + pivot_n >= max(2, total * 0.42):
            archetype = "Switch-Heavy / Pivot"
            probs = {"attack": 35, "switch": 48, "setup_or_status": 17}
        elif setup_n >= max(2, total * 0.25):
            archetype = "Setup-Oriented"
            probs = {"attack": 42, "switch": 18, "setup_or_status": 40}
        elif passive >= max(2, total * 0.45):
            archetype = "Defensive / Hazard Stack"
            probs = {"attack": 28, "switch": 32, "setup_or_status": 40}
        elif attack_n >= max(2, total * 0.55):
            archetype = "Aggressive Attacker"
            probs = {"attack": 68, "switch": 18, "setup_or_status": 14}
        else:
            archetype = "Balanced"
            probs = {"attack": 50, "switch": 28, "setup_or_status": 22}

    likely_moves = opp_set.get("probable_moves", [])[:4]
    return {
        "archetype": archetype,
        "actions_observed": total,
        "counts": counts,
        "next_action_probs": probs,
        "likely_moves": likely_moves,
        "likely_items": opp_set.get("probable_items", []),
        "revealed_moves": parsed_log.get("opponent_revealed_moves", {}).get(opp_set["species"], []),
    }


def _estimate_speed_val(pokemon_dict, dex_index, nature_map):
    info = dex_index.get(_normalize_key(pokemon_dict.get("species", "")), {})
    base_spe = info.get("baseStats", {}).get("spe", 80)
    try:
        raw = calculate_speed(
            base_speed=base_spe,
            evs=pokemon_dict.get("evs", {}),
            ivs=pokemon_dict.get("ivs", {}),
            nature=pokemon_dict.get("nature", "Serious"),
            level=pokemon_dict.get("level", 100),
            nature_data=nature_map,
        )
        return get_item_speed(pokemon_dict.get("item", ""), raw)
    except Exception:
        return base_spe


def analyze_battle_state(payload):
    fmt = _validate_format_id(payload.get("format", "gen9ou"))
    bundle = _get_format_bundle(fmt)
    dex_index = _get_dex_index()
    moves_index = _get_moves_index()
    type_chart = _get_type_chart()
    nature_map = _get_nature_map()

    log_text = payload.get("battle_log", "")
    parsed = parse_showdown_log(
        log_text,
        player_side=payload.get("player_side", "p1"),
        known_player_name=payload.get("player_name", ""),
    )

    # Allow manual overrides from UI on top of parsed log
    opp_elo = payload.get("opponent_elo")
    if opp_elo in (None, ""):
        opp_elo = parsed.get("opponent_elo")

    level_info = resolve_level(
        opponent_elo=opp_elo,
        auto_level=bool(payload.get("auto_level", True)),
        manual_level=payload.get("level", "default"),
        thresholds=payload.get("thresholds"),
    )
    level = level_info["level"]

    player_team = payload.get("player_team") or []
    clean_team = [_sanitize_pokemon_for_showdown(p) for p in player_team if isinstance(p, dict) and (p.get("species") or p.get("name"))]
    for p in clean_team:
        p["species"] = p.get("species") or p.get("name")

    opp_species = _clean_species_name(payload.get("opponent_active") or parsed.get("opponent_active"))
    if not opp_species:
        return {
            "error": "Please select or parse the opponent's active Pokémon.",
            "parsed": parsed,
            "level_info": level_info,
        }

    # Resolve canonical name
    opp_dex = dex_index.get(_normalize_key(opp_species))
    if opp_dex:
        opp_species = opp_dex["name"]
    opp_types = opp_dex.get("types", []) if opp_dex else []

    opp_hp = payload.get("opponent_hp")
    opp_hp = int(opp_hp) if opp_hp not in (None, "") else parsed.get("opponent_hp", 100)
    opp_hp = max(0, min(100, opp_hp))

    player_hp = payload.get("player_hp")
    player_hp = int(player_hp) if player_hp not in (None, "") else parsed.get("player_hp", 100)
    player_hp = max(0, min(100, player_hp))

    active_name = _clean_species_name(payload.get("player_active") or parsed.get("player_active"))
    active_mon = None
    if active_name:
        for p in clean_team:
            if _normalize_key(p["species"]) == _normalize_key(active_name):
                active_mon = p
                break
    if active_mon is None and clean_team:
        active_mon = clean_team[0]
    if active_mon is None:
        return {
            "error": "Please load your team (from Generator / Team Builder) or pick your active Pokémon.",
            "parsed": parsed,
            "level_info": level_info,
        }

    opp_set = _estimate_opponent_set(
        opp_species,
        bundle,
        revealed={
            "ability": payload.get("opponent_ability") or parsed.get("opponent_ability"),
            "item": payload.get("opponent_item") or parsed.get("opponent_item"),
            "tera": payload.get("opponent_tera") or parsed.get("opponent_tera"),
        },
    )
    pattern = analyze_opponent_pattern(parsed, opp_set)

    # Calculate speed comparison
    my_spe = _estimate_speed_val(active_mon, dex_index, nature_map)
    opp_spe = _estimate_speed_val(opp_set, dex_index, nature_map)
    faster = my_spe > opp_spe
    speed_tie = my_spe == opp_spe

    # Prepare batch damage calc requests: my moves -> opp, plus opp probable attacks -> me
    my_moves = [m for m in active_mon.get("moves", []) if m]
    opp_dmg_moves = [
        m["name"] for m in opp_set.get("probable_moves", [])[:4]
        if moves_index.get(_normalize_key(m["name"]), {}).get("category") in ("Physical", "Special")
    ]

    calc_requests = []
    for mv in my_moves:
        calc_requests.append({"attacker": active_mon, "defender": opp_set, "move": mv})
    for mv in opp_dmg_moves:
        calc_requests.append({"attacker": opp_set, "defender": active_mon, "move": mv})

    calc_results = _run_damage_batch(calc_requests)
    my_calcs = calc_results[:len(my_moves)]
    opp_calcs = calc_results[len(my_moves):]

    opp_max_incoming = 0.0
    opp_threat_move = ""
    for mv, res in zip(opp_dmg_moves, opp_calcs):
        if res.get("success") and not res.get("skipped"):
            mx = float(res.get("damagePercentRange", [0, 0])[1])
            if mx > opp_max_incoming:
                opp_max_incoming = mx
                opp_threat_move = mv

    opp_can_ko_me = opp_max_incoming >= player_hp

    # Score every move on active Pokémon
    suggestions = []
    active_info = dex_index.get(_normalize_key(active_mon["species"]), {})
    active_types = active_info.get("types", [])
    opp_hazards = parsed.get("opponent_hazards", [])
    my_hazards = parsed.get("player_hazards", [])
    switch_prob = pattern["next_action_probs"]["switch"] / 100.0
    attack_prob = pattern["next_action_probs"]["attack"] / 100.0

    for mv, calc in zip(my_moves, my_calcs):
        mv_info = moves_index.get(_normalize_key(mv), {})
        mv_cat = mv_info.get("category", "Status")
        mv_type = mv_info.get("type", "")
        score = 35.0
        reasons = []
        dmg_range = None
        ko_text = ""

        if mv_cat in ("Physical", "Special") and calc.get("success") and not calc.get("skipped"):
            lo, hi = calc["damagePercentRange"]
            avg_dmg = (lo + hi) / 2.0
            dmg_range = [round(lo, 1), round(hi, 1)]
            is_ko = hi >= opp_hp
            is_guar_ko = lo >= opp_hp
            is_2hko = avg_dmg * 2 >= opp_hp

            score = 20.0 + min(65.0, avg_dmg * 0.72)

            if is_guar_ko:
                score += 32 if faster or mv in PRIORITY_MOVES else (12 if not opp_can_ko_me else 0)
                ko_text = "Guaranteed KO"
                reasons.append(f"Guaranteed KO at {opp_hp}% HP")
            elif is_ko:
                score += 22 if faster or mv in PRIORITY_MOVES else 6
                ko_text = "KO roll"
                reasons.append(f"Can KO ({lo:.0f}–{hi:.0f}%)")
            elif is_2hko:
                score += 12
                ko_text = "2HKO"
                reasons.append(f"Clean 2HKO ({lo:.0f}–{hi:.0f}%)")
            else:
                reasons.append(f"Deals {lo:.0f}–{hi:.0f}%")

            if mv_type in active_types:
                reasons.append("STAB boost")

            if mv in PRIORITY_MOVES and (not faster) and opp_can_ko_me and is_ko:
                score += 25
                reasons.append("Priority beats faster threat!")
            elif mv in PRIORITY_MOVES and (not faster) and opp_hp <= 40:
                score += 10
                reasons.append("Good priority chip")

            if mv in PIVOT_MOVES:
                if level == "default":
                    score += 6
                elif level == "high":
                    score += 14 + (10 * switch_prob)
                    reasons.append("Keeps momentum against expected switches")
                else:
                    score += 18 + (16 * switch_prob)
                    reasons.append("High-EV mid-ground pivot (beats stay & switch)")

            if mv == "Knock Off" and level in ("high", "advanced"):
                score += 10 + (8 * switch_prob)
                reasons.append("Safe progress — removes item even on switch-in")

            if level == "advanced" and opp_can_ko_me and (not faster) and mv not in PRIORITY_MOVES:
                score -= 22
                reasons.append(f"Risky: slower and opponent's {opp_threat_move} threatens KO")

        else:
            # Status / utility scoring
            if mv in HAZARD_MOVES:
                already_up = mv in opp_hazards
                if already_up:
                    score = 10
                    reasons.append(f"{mv} is already active")
                else:
                    score = 56
                    if level in ("high", "advanced"):
                        score += 14 * switch_prob
                        reasons.append("Great vs switch-heavy opponent — permanent chip")
                    else:
                        reasons.append("Sets valuable entry hazards")

            elif mv in REMOVAL_MOVES:
                if my_hazards:
                    score = 62 if not opp_can_ko_me else 40
                    reasons.append(f"Clears {', '.join(my_hazards)}")
                else:
                    score = 15
                    reasons.append("No hazards on your side to clear")

            elif mv in RECOVERY_MOVES:
                if player_hp <= 55 and not opp_can_ko_me:
                    score = 66 if opp_max_incoming < 48 else 36
                    reasons.append(f"Safe recovery at {player_hp}% HP")
                elif player_hp > 85:
                    score = 12
                    reasons.append("Already healthy — better to attack or progress")
                else:
                    score = 32
                    reasons.append("Recovery risky if opponent deals heavy damage")

            elif mv in SETUP_MOVES:
                if not opp_can_ko_me and (faster or opp_max_incoming < 42):
                    score = 60
                    if level == "high":
                        score += 10 * switch_prob
                        reasons.append("Punishes passive play or forced switch")
                    elif level == "advanced":
                        score += 14 * switch_prob - 8 * attack_prob
                        reasons.append("Strong wincon setup line if switch read lands")
                    else:
                        reasons.append("Safe turn to boost stats")
                else:
                    score = 22
                    reasons.append("Too risky to set up under KO threat")

            elif mv in STATUS_MOVES:
                score = 48
                if mv == "Will-O-Wisp" and opp_dex and opp_dex.get("baseStats", {}).get("atk", 0) >= 100:
                    score += 15
                    reasons.append("Cripples strong physical attacker")
                elif mv in ("Encore", "Taunt") and level in ("high", "advanced"):
                    score += 14 if pattern["counts"].get("setup", 0) > 0 or pattern["counts"].get("status", 0) > 0 else 4
                    reasons.append("Shuts down opponent setup/utility pattern")
                else:
                    reasons.append("Disrupts opponent progress")

            elif mv in SCREEN_MOVES:
                score = 52 if not opp_can_ko_me else 30
                reasons.append("Supports team sweepers with damage reduction")

        suggestions.append({
            "action_type": "move",
            "label": mv,
            "move_type": mv_type,
            "category": mv_cat,
            "score": round(max(0, min(100, score))),
            "damage_range": dmg_range,
            "ko_note": ko_text,
            "reasons": reasons,
        })

    # Score switching to teammates
    for mate in clean_team:
        if _normalize_key(mate["species"]) == _normalize_key(active_mon["species"]):
            continue
        mate_info = dex_index.get(_normalize_key(mate["species"]), {})
        mate_types = mate_info.get("types", [])
        mate_spe = _estimate_speed_val(mate, dex_index, nature_map)
        # Check defensive multiplier vs opponent's probable attacking moves
        worst_mult = 0.0
        for om in opp_dmg_moves[:3]:
            ot = moves_index.get(_normalize_key(om), {}).get("type", "")
            if ot:
                worst_mult = max(worst_mult, get_multiplier(type_chart, ot, mate_types))

        sw_score = 30.0
        sw_reasons = []
        if worst_mult == 0:
            sw_score += 36
            sw_reasons.append("Immune to opponent's main attack!")
        elif worst_mult <= 0.5:
            sw_score += 26
            sw_reasons.append("Resists opponent's likely attacks")
        elif worst_mult >= 2:
            sw_score -= 18
            sw_reasons.append("Weak to opponent's likely coverage")

        if mate_spe > opp_spe:
            sw_score += 10
            sw_reasons.append("Outspeeds opponent")

        if opp_can_ko_me and not faster:
            sw_score += 18 if level == "default" else 24
            sw_reasons.append(f"Avoids KO from {opp_threat_move}")

        if level == "advanced" and sw_score >= 60:
            sw_reasons.append("Good pivot — threatens to force opponent out")

        if not sw_reasons:
            sw_reasons.append("Neutral defensive switch-in")

        suggestions.append({
            "action_type": "switch",
            "label": f"Switch → {mate['species']}",
            "species": mate["species"],
            "sprite": _sprite_slug(mate["species"]),
            "score": round(max(0, min(100, sw_score))),
            "damage_range": None,
            "ko_note": "",
            "reasons": sw_reasons,
        })

    suggestions.sort(key=lambda x: -x["score"])
    best = suggestions[0] if suggestions else None

    return {
        "format": fmt,
        "turn": parsed["turn"],
        "level_info": level_info,
        "player": {
            "active": active_mon["species"],
            "sprite": _sprite_slug(active_mon["species"]),
            "hp": player_hp,
            "speed": my_spe,
            "faster": faster,
            "speed_tie": speed_tie,
            "hazards": my_hazards,
        },
        "opponent": {
            "name": parsed.get("opponent_name", ""),
            "active": opp_species,
            "sprite": _sprite_slug(opp_species),
            "types": opp_types,
            "hp": opp_hp,
            "speed": opp_spe,
            "hazards": opp_hazards,
            "estimated_set": opp_set,
            "threat_move": opp_threat_move,
            "max_incoming_pct": round(opp_max_incoming, 1),
            "can_ko_player": opp_can_ko_me,
            "team_seen": parsed.get("opponent_team", []),
        },
        "field": {
            "weather": parsed.get("weather", ""),
            "terrain": parsed.get("terrain", ""),
        },
        "pattern": pattern,
        "best_action": best,
        "suggestions": suggestions[:8],
    }
