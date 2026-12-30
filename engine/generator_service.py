import copy
import random
from pathlib import Path

import requests

from engine.data_updater import get_update_status
from engine.offensive_evaluator import OffensiveEvaluator
from engine.original_team_generator import (
    FORMATS as GENERATOR_FORMATS,
    build_sample_pair_scores,
    get_pair_score,
    get_usage,
    load_json,
    prepare_pool,
)
from engine.speed_evaluator import SpeedEvaluator
from engine.team_analyzer import (
    HAZARD_MOVES,
    PASSIVE_RECOVERY_ITEMS,
    PIVOT_MOVES,
    PRIORITY_MOVES,
    RECOVERY_ABILITIES,
    RECOVERY_MOVES,
    REMOVAL_MOVES,
    SCREEN_MOVES,
    SETUP_MOVES,
    SPEED_ABILITIES,
    SPEED_CONTROL_MOVES,
    STATUS_MOVES,
    analyze_candidate,
)
from engine.team_evaluator import TeamEvaluator
from engine.team_normalizer import normalize_team
from engine.team_validator import validate_team
from engine.battle_intelligence import (
    TERRAIN_NAMES,
    WEATHER_NAMES,
    WEATHER_SETTER_ABILITIES,
    base_species_name as _bi_base_species,
    check_team_quality,
    derive_context as _bi_derive_context,
    effective_mon as _bi_effective_mon,
    evaluate_ability as _bi_evaluate_ability,
    evaluate_item as _bi_evaluate_item,
    evaluate_move as _bi_evaluate_move,
    get_item as _bi_get_item,
    get_move as _bi_get_move,
    get_species as _bi_get_species,
    infer_roles as _bi_infer_roles,
    is_z_crystal as _bi_is_z_crystal,
    mega_stone_info as _bi_mega_stone_info,
    normalize_key as _bi_norm,
    score_team_intelligence as _bi_score_team,
    z_move_for_mon as _bi_z_move_for_mon,
)

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
GENERATED_DIR = DATA_DIR / "competitive" / "generated"
DEX_FILE = DATA_DIR / "showdown-gen9.json"
SPRITE_MAP_FILE = DATA_DIR / "sprite-map.json"

SUPPORTED_FORMATS = {
    "gen9ou": "Gen 9 OU",
    "gen9nationaldex": "National Dex OU",
}

STAT_KEYS = ("hp", "atk", "def", "spa", "spd", "spe")

PHAZING_MOVES = {"Whirlwind", "Roar", "Dragon Tail", "Circle Throw", "Haze"}
KNOCK_OFF_OR_DISRUPT = {"Knock Off", "Encore", "Taunt", "Trick", "Switcheroo"}
SUICIDE_LEAD_ITEMS = {"Focus Sash", "Light Clay", "Red Card", "Booster Energy"}

WEATHER_SETTERS = {
    "rain": {"abilities": {"Drizzle"}, "moves": {"Rain Dance"}},
    "sun": {"abilities": {"Drought", "Orichalcum Pulse"}, "moves": {"Sunny Day"}},
    "sand": {"abilities": {"Sand Stream"}, "moves": {"Sandstorm"}},
    "snow": {"abilities": {"Snow Warning"}, "moves": {"Snowscape", "Hail"}},
}

WEATHER_ABUSERS = {
    "rain": {
        "abilities": {"Swift Swim", "Rain Dish", "Dry Skin", "Hydration"},
        "moves": {"Hurricane", "Thunder", "Weather Ball", "Hydro Pump", "Wave Crash", "Liquidation", "Flip Turn", "Electro Shot"},
        "types": {"Water"},
    },
    "sun": {
        "abilities": {"Chlorophyll", "Protosynthesis", "Solar Power", "Leaf Guard"},
        "moves": {"Weather Ball", "Solar Beam", "Solar Blade", "Growth", "Hydro Steam", "Morning Sun", "Synthesis", "Moonlight"},
        "types": {"Fire"},
    },
    "sand": {
        "abilities": {"Sand Rush", "Sand Force", "Sand Veil"},
        "moves": {"Shore Up"},
        "types": {"Ground", "Rock", "Steel"},
    },
    "snow": {
        "abilities": {"Slush Rush", "Ice Body", "Snow Cloak"},
        "moves": {"Blizzard", "Aurora Veil", "Weather Ball"},
        "types": {"Ice"},
    },
}

PLAYSTYLES = [
    {
        "id": "any",
        "label": "Best Overall",
        "description": "Balanced meta-optimized team using top Showdown synergy & counters.",
    },
    {
        "id": "balanced",
        "label": "Balance",
        "description": "Well-rounded core with recovery, hazards, removal, pivots, and wincons.",
    },
    {
        "id": "hyper_offense",
        "label": "Hyper Offense",
        "description": "Relentless pressure with hazards/screens, setup sweepers, speed, and priority.",
    },
    {
        "id": "bulky_offense",
        "label": "Bulky Offense",
        "description": "Hard-hitting wallbreakers backed by sturdy pivots and solid bulk.",
    },
    {
        "id": "stall",
        "label": "Stall",
        "description": "Defensive walls, heavy recovery, hazard control, status, and phazing.",
    },
    {
        "id": "hazard_stack",
        "label": "Hazard Stack",
        "description": "Layers Stealth Rock + Spikes/TSpikes with a spinblocker or Defog punisher.",
    },
    {
        "id": "volt_turn",
        "label": "Volt-Turn",
        "description": "Constant momentum with pivoting moves, hazards, and strong breakers.",
    },
    {
        "id": "rain",
        "label": "Rain",
        "description": "Drizzle setter paired with Swift Swim, Water, Thunder, and Hurricane threats.",
    },
    {
        "id": "sun",
        "label": "Sun",
        "description": "Drought setter paired with Protosynthesis, Chlorophyll, and Fire abusers.",
    },
    {
        "id": "sand",
        "label": "Sand",
        "description": "Sand Stream setter paired with Sand Rush and sturdy Steel/Ground/Rock cores.",
    },
    {
        "id": "snow",
        "label": "Snow / Veil",
        "description": "Snow Warning + Aurora Veil offense with boosted Defense and Ice sweepers.",
    },
]

PLAYSTYLE_MAP = {p["id"]: p for p in PLAYSTYLES}

TEAM_NEEDS = [
    {"id": "hazards", "label": "Entry Hazards", "description": "Stealth Rock / Spikes / Sticky Web"},
    {"id": "hazard_removal", "label": "Hazard Removal", "description": "Rapid Spin / Defog / Mortal Spin"},
    {"id": "recovery", "label": "Recovery / Bulk", "description": "Reliable healing, Regenerator, or Leftovers"},
    {"id": "setup", "label": "Setup Sweeper", "description": "Swords Dance / Nasty Plot / Dragon Dance / Calm Mind"},
    {"id": "pivot", "label": "Pivot / Momentum", "description": "U-turn / Volt Switch / Flip Turn / Chilly Reception"},
    {"id": "speed_control", "label": "Speed Control", "description": "Choice Scarf / Thunder Wave / Tailwind / Speed Boost"},
    {"id": "priority", "label": "Priority Moves", "description": "Sucker Punch / Extreme Speed / Aqua Jet / Bullet Punch"},
    {"id": "status", "label": "Status / Disruption", "description": "Will-O-Wisp / Toxic / Encore / Taunt / Phazing"},
    {"id": "screens", "label": "Screens / Veil", "description": "Reflect / Light Screen / Aurora Veil"},
    {"id": "spinblock", "label": "Spinblocker (Ghost)", "description": "Ghost-type to block Rapid Spin"},
    {"id": "defog_punish", "label": "Defog Punisher", "description": "Gholdengo or Defiant / Competitive user"},
]

TEAM_NEED_IDS = {n["id"] for n in TEAM_NEEDS}

_CACHE = {
    "dex_by_name": None,
    "moves_by_name": None,
    "natures_by_name": None,
    "sprite_map": None,
    "formats": {},
    "ranked": {},
    "defensive_engine": None,
    "offensive_engine": None,
    "speed_engines": {},
}


def _normalize_key(value):
    return "".join(ch.lower() for ch in str(value or "") if ch.isalnum())


def _get_dex_index():
    if _CACHE["dex_by_name"] is None:
        dex = load_json(DEX_FILE)
        _CACHE["dex_by_name"] = {
            _normalize_key(entry["name"]): entry
            for entry in dex.get("species", [])
            if isinstance(entry, dict) and entry.get("name")
        }
    return _CACHE["dex_by_name"]


def _get_evaluators(format_id):
    if _CACHE["defensive_engine"] is None:
        _CACHE["defensive_engine"] = TeamEvaluator()
    if _CACHE["offensive_engine"] is None:
        _CACHE["offensive_engine"] = OffensiveEvaluator()
    if format_id not in _CACHE["speed_engines"]:
        _CACHE["speed_engines"][format_id] = SpeedEvaluator(format_id)
    return (
        _CACHE["defensive_engine"],
        _CACHE["offensive_engine"],
        _CACHE["speed_engines"][format_id],
    )


def _validate_format_id(format_id):
    fmt = str(format_id or "gen9ou").strip().lower()
    if fmt == "nationaldex":
        fmt = "gen9nationaldex"
    if fmt not in SUPPORTED_FORMATS:
        raise ValueError(
            f"Unsupported format '{format_id}'. Supported: {', '.join(SUPPORTED_FORMATS)}"
        )
    return fmt


def _validate_playstyle(playstyle):
    ps = str(playstyle or "any").strip().lower()
    return ps if ps in PLAYSTYLE_MAP else "any"


def _validate_needs(needs):
    if not needs:
        return []
    if isinstance(needs, str):
        needs = [item.strip() for item in needs.split(",") if item.strip()]
    return [
        n for n in dict.fromkeys(str(x).strip().lower() for x in needs)
        if n in TEAM_NEED_IDS
    ]


def _get_format_bundle(format_id):
    fmt = _validate_format_id(format_id)
    if fmt not in _CACHE["formats"]:
        config = GENERATOR_FORMATS[fmt]
        pool_data = load_json(config["pool"])
        stats_data = load_json(config["stats"])
        sample_teams = load_json(config["teams"])
        pool = prepare_pool(pool_data)
        sample_pair_scores = build_sample_pair_scores(sample_teams)
        species_lookup = {_normalize_key(name): name for name in pool.keys()}

        stats_pokemon = stats_data.get("pokemon", {})
        ranked_meta = sorted(
            stats_pokemon.items(),
            key=lambda item: float(
                item[1].get("usage", {}).get(
                    "weighted", item[1].get("usage", {}).get("real", 0)
                ) or 0
            ),
            reverse=True,
        )
        top_threats = []
        threat_counters = {}
        for species_name, record in ranked_meta[:15]:
            usage_info = record.get("usage", {})
            usage_pct = round(
                float(usage_info.get("weighted", usage_info.get("real", 0)) or 0) * 100,
                2,
            )
            counters = record.get("counters", {})
            # Keep reliable counter entries (or top 12 if small)
            reliable = {}
            if isinstance(counters, dict):
                for counter_name, vals in counters.items():
                    if isinstance(vals, list) and len(vals) >= 2:
                        try:
                            score_val = float(vals[1])
                            n_val = float(vals[0])
                        except (TypeError, ValueError):
                            continue
                        reliable[_normalize_key(counter_name)] = (counter_name, n_val, score_val)
            top_threats.append({
                "name": species_name,
                "key": _normalize_key(species_name),
                "usage": usage_pct,
            })
            threat_counters[_normalize_key(species_name)] = reliable

        _CACHE["formats"][fmt] = {
            "pool": pool,
            "stats": stats_data,
            "sample_teams": sample_teams,
            "sample_pair_scores": sample_pair_scores,
            "species_lookup": species_lookup,
            "top_threats": top_threats,
            "threat_counters": threat_counters,
        }
    return _CACHE["formats"][fmt]


def _clear_cache(format_id=None):
    if format_id:
        _CACHE["formats"].pop(format_id, None)
        _CACHE["ranked"].pop(format_id, None)
        _CACHE["speed_engines"].pop(format_id, None)
    else:
        _CACHE["formats"].clear()
        _CACHE["ranked"].clear()
        _CACHE["speed_engines"].clear()


def _flatten_spread(value, default):
    if isinstance(value, list):
        value = value[0] if value else {}
    if not isinstance(value, dict):
        return {stat: default for stat in STAT_KEYS}
    result = {}
    for stat in STAT_KEYS:
        try:
            num = int(value.get(stat, default))
        except (TypeError, ValueError):
            num = default
        result[stat] = max(0, min(252 if default == 0 else 31, num))
    return result


def _sanitize_pokemon_for_showdown(pokemon):
    cleaned = copy.deepcopy(pokemon)
    cleaned["evs"] = _flatten_spread(cleaned.get("evs"), 0)
    if "ivs" in cleaned and cleaned["ivs"] is not None:
        cleaned["ivs"] = _flatten_spread(cleaned["ivs"], 31)
    return cleaned


def _get_sprite_map():
    if _CACHE["sprite_map"] is None:
        if SPRITE_MAP_FILE.exists():
            _CACHE["sprite_map"] = load_json(SPRITE_MAP_FILE)
        else:
            _CACHE["sprite_map"] = {}
    return _CACHE["sprite_map"]


def _get_moves_and_natures():
    if _CACHE["moves_by_name"] is None or _CACHE["natures_by_name"] is None:
        dex = load_json(DEX_FILE)
        _CACHE["moves_by_name"] = {
            _normalize_key(m["name"]): m
            for m in dex.get("moves", [])
            if isinstance(m, dict) and m.get("name")
        }
        _CACHE["natures_by_name"] = {
            _normalize_key(n["name"]): n
            for n in dex.get("natures", [])
            if isinstance(n, dict) and n.get("name")
        }
    return _CACHE["moves_by_name"], _CACHE["natures_by_name"]


def _sprite_slug(species):
    """Return exact official Pokémon Showdown spriteid using data/sprite-map.json."""
    smap = _get_sprite_map()
    raw = str(species or "").strip()
    if raw.lower() in smap:
        return smap[raw.lower()]
    norm = _normalize_key(raw)
    if norm in smap:
        return smap[norm]
    return norm


def _extract_set_profile(pokemon_set, dex_index):
    """Inspect a single set's moves, ability, item, types, and stats for role/playstyle tagging."""
    species = pokemon_set.get("species", "")
    info = dex_index.get(_normalize_key(species), {})
    stats = info.get("baseStats", {})
    types = set(info.get("types", []))
    moves = {str(m).strip() for m in pokemon_set.get("moves", []) if m}
    ability = str(pokemon_set.get("ability", "") or "")
    item = str(pokemon_set.get("item", "") or "")
    role_text = str(pokemon_set.get("role", "") or "").lower()

    bulk = stats.get("hp", 0) + stats.get("def", 0) + stats.get("spd", 0)
    offense = max(stats.get("atk", 0), stats.get("spa", 0))
    speed = stats.get("spe", 0)

    tags = set()
    if moves & HAZARD_MOVES:
        tags.add("hazards")
    if "Stealth Rock" in moves:
        tags.add("stealth_rock")
    if moves & {"Spikes", "Toxic Spikes", "Ceaseless Edge"}:
        tags.add("spikes")
    if moves & REMOVAL_MOVES:
        tags.add("hazard_removal")
    if moves & RECOVERY_MOVES or ability in RECOVERY_ABILITIES or item in PASSIVE_RECOVERY_ITEMS:
        tags.add("recovery")
    if moves & RECOVERY_MOVES or ability in RECOVERY_ABILITIES:
        tags.add("reliable_recovery")
    if moves & SETUP_MOVES:
        tags.add("setup")
    if moves & PIVOT_MOVES:
        tags.add("pivot")
    if moves & SPEED_CONTROL_MOVES or "Choice Scarf" in item or ability in SPEED_ABILITIES or "Booster Energy" in item:
        tags.add("speed_control")
    if moves & PRIORITY_MOVES:
        tags.add("priority")
    if moves & STATUS_MOVES or moves & PHAZING_MOVES or moves & KNOCK_OFF_OR_DISRUPT:
        tags.add("status")
    if moves & PHAZING_MOVES:
        tags.add("phazing")
    if moves & SCREEN_MOVES:
        tags.add("screens")
    if "Ghost" in types:
        tags.add("spinblock")
    if species == "Gholdengo" or ability in {"Defiant", "Competitive", "Good as Gold"}:
        tags.add("defog_punish")
    if ability == "Unaware" or ability == "Regenerator" or ability == "Magic Bounce":
        tags.add("stall_core")
    if item in {"Heavy-Duty Boots", "Leftovers", "Black Sludge", "Rocky Helmet", "Eviolite"}:
        tags.add("defensive_item")
    if item in {"Choice Band", "Choice Specs", "Life Orb", "Booster Energy", "Loaded Dice", "Focus Sash"}:
        tags.add("offensive_item")
    if "wall" in role_text or "defensive" in role_text or "pivot" in role_text or "stall" in role_text:
        tags.add("defensive_role")
    if "sweeper" in role_text or "breaker" in role_text or "choice" in role_text or "lead" in role_text:
        tags.add("offensive_role")

    return {
        "species": species,
        "types": types,
        "moves": moves,
        "ability": ability,
        "item": item,
        "bulk": bulk,
        "offense": offense,
        "speed": speed,
        "tags": tags,
    }


def _is_weather_setter(profile, weather):
    cfg = WEATHER_SETTERS.get(weather)
    if not cfg:
        return False
    return profile["ability"] in cfg["abilities"]


def _is_weather_abuser(profile, weather):
    cfg = WEATHER_ABUSERS.get(weather)
    if not cfg:
        return False
    return bool(
        profile["ability"] in cfg["abilities"]
        or (profile["moves"] & cfg["moves"])
        or (profile["types"] & cfg["types"])
    )


def _score_set_for_playstyle(profile, playstyle, wanted_needs, existing_tags):
    bonus = 0.0
    tags = profile["tags"]

    # Bonus for filling explicitly requested team needs
    for need in wanted_needs:
        if need in tags and need not in existing_tags:
            bonus += 6.0
        elif need in tags:
            bonus += 1.2

    if playstyle == "stall":
        bonus += max(0, (profile["bulk"] - 240) / 14.0)
        if "reliable_recovery" in tags:
            bonus += 5.5
        if "stall_core" in tags:
            bonus += 6.5
        if "defensive_item" in tags:
            bonus += 2.5
        if "status" in tags or "phazing" in tags:
            bonus += 2.5
        if "hazard_removal" in tags:
            bonus += 3.5
        if "hazards" in tags:
            bonus += 2.0
        if "offensive_item" in tags and "reliable_recovery" not in tags:
            bonus -= 4.0
        if profile["bulk"] < 235:
            bonus -= 5.0

    elif playstyle == "hyper_offense":
        bonus += max(0, (profile["offense"] - 95) / 10.0)
        bonus += max(0, (profile["speed"] - 85) / 14.0)
        if "setup" in tags:
            bonus += 4.5
        if "screens" in tags or "hazards" in tags:
            bonus += 3.0 if "screens" not in existing_tags else 0.5
        if "priority" in tags:
            bonus += 2.5
        if "offensive_item" in tags:
            bonus += 3.0
        if "spinblock" in tags or "defog_punish" in tags:
            bonus += 2.5
        if "stall_core" in tags and "setup" not in tags:
            bonus -= 4.5

    elif playstyle == "bulky_offense":
        if profile["bulk"] >= 260 and profile["offense"] >= 100:
            bonus += 5.0
        if "pivot" in tags:
            bonus += 2.5
        if "recovery" in tags:
            bonus += 2.0
        if "setup" in tags or "priority" in tags:
            bonus += 2.2
        if "hazards" in tags or "hazard_removal" in tags:
            bonus += 2.0

    elif playstyle == "hazard_stack":
        if "stealth_rock" in tags and "stealth_rock" not in existing_tags:
            bonus += 6.5
        if "spikes" in tags and "spikes" not in existing_tags:
            bonus += 6.5
        if "defog_punish" in tags and "defog_punish" not in existing_tags:
            bonus += 6.5
        if "spinblock" in tags and "spinblock" not in existing_tags:
            bonus += 4.5
        if "phazing" in tags:
            bonus += 3.0
        if "pivot" in tags or "status" in tags:
            bonus += 1.5

    elif playstyle == "volt_turn":
        if "pivot" in tags:
            bonus += 6.5
        if "hazard_removal" in tags:
            bonus += 3.0
        if "hazards" in tags:
            bonus += 2.5
        if "speed_control" in tags or "priority" in tags:
            bonus += 2.0

    elif playstyle == "balanced":
        for key in ("hazards", "hazard_removal", "reliable_recovery", "setup", "pivot", "speed_control"):
            if key in tags and key not in existing_tags:
                bonus += 2.8

    elif playstyle in WEATHER_SETTERS:
        if _is_weather_setter(profile, playstyle):
            bonus += 10.0
        elif _is_weather_abuser(profile, playstyle):
            bonus += 5.5
            if profile["ability"] in WEATHER_ABUSERS[playstyle]["abilities"]:
                bonus += 3.5

    return bonus


def _evaluate_playstyle_and_needs(team, playstyle, wanted_needs, dex_index):
    profiles = [_extract_set_profile(p, dex_index) for p in team]
    all_tags = set()
    tag_counts = {}
    for prof in profiles:
        all_tags.update(prof["tags"])
        for t in prof["tags"]:
            tag_counts[t] = tag_counts.get(t, 0) + 1

    avg_bulk = sum(p["bulk"] for p in profiles) / max(len(profiles), 1)
    avg_offense = sum(p["offense"] for p in profiles) / max(len(profiles), 1)
    avg_speed = sum(p["speed"] for p in profiles) / max(len(profiles), 1)

    # Calculate playstyle fit (0..100)
    if playstyle == "stall":
        score = 20
        score += min(30, tag_counts.get("reliable_recovery", 0) * 8)
        score += min(20, tag_counts.get("stall_core", 0) * 8)
        score += min(15, tag_counts.get("status", 0) * 4)
        score += 10 if "hazard_removal" in all_tags else 0
        score += 10 if "hazards" in all_tags else 0
        score += 10 if avg_bulk >= 295 else (5 if avg_bulk >= 270 else 0)
        fit = min(100, round(score))
    elif playstyle == "hyper_offense":
        score = 20
        score += min(30, tag_counts.get("setup", 0) * 9)
        score += min(20, tag_counts.get("offensive_item", 0) * 5)
        score += 12 if ("hazards" in all_tags or "screens" in all_tags) else 0
        score += 10 if "priority" in all_tags else 0
        score += 10 if "spinblock" in all_tags or "defog_punish" in all_tags else 0
        score += 10 if avg_speed >= 95 else (5 if avg_speed >= 85 else 0)
        fit = min(100, round(score))
    elif playstyle == "bulky_offense":
        score = 30
        score += min(25, sum(1 for p in profiles if p["bulk"] >= 260 and p["offense"] >= 100) * 7)
        score += 15 if "pivot" in all_tags else 0
        score += 10 if "recovery" in all_tags else 0
        score += 10 if "hazards" in all_tags else 0
        score += 10 if "hazard_removal" in all_tags else 0
        fit = min(100, round(score))
    elif playstyle == "hazard_stack":
        score = 15
        score += 25 if "stealth_rock" in all_tags else 0
        score += 25 if "spikes" in all_tags else 0
        score += 20 if "defog_punish" in all_tags else 0
        score += 15 if "spinblock" in all_tags else 0
        score += 10 if "phazing" in all_tags else 0
        fit = min(100, round(score))
    elif playstyle == "volt_turn":
        score = 20
        score += min(45, tag_counts.get("pivot", 0) * 15)
        score += 15 if "hazard_removal" in all_tags else 0
        score += 10 if "hazards" in all_tags else 0
        score += 10 if "speed_control" in all_tags else 0
        fit = min(100, round(score))
    elif playstyle in WEATHER_SETTERS:
        has_setter = any(_is_weather_setter(p, playstyle) for p in profiles)
        abusers = sum(1 for p in profiles if _is_weather_abuser(p, playstyle))
        score = 45 if has_setter else 10
        score += min(40, abusers * 12)
        score += 10 if "hazards" in all_tags else 0
        score += 5 if "hazard_removal" in all_tags else 0
        fit = min(100, round(score))
    else:  # any / balanced
        core_keys = ("hazards", "hazard_removal", "recovery", "setup", "pivot", "speed_control")
        score = 28 + sum(12 for k in core_keys if k in all_tags)
        fit = min(100, round(score))

    needs_results = [
        {"id": need, "label": next(n["label"] for n in TEAM_NEEDS if n["id"] == need), "met": need in all_tags}
        for need in wanted_needs
    ]
    needs_met = sum(1 for item in needs_results if item["met"])

    return {
        "playstyle": playstyle,
        "playstyle_label": PLAYSTYLE_MAP[playstyle]["label"],
        "playstyle_fit": fit,
        "needs_results": needs_results,
        "needs_met": needs_met,
        "needs_total": len(needs_results),
        "avg_bulk": round(avg_bulk),
        "avg_offense": round(avg_offense),
        "avg_speed": round(avg_speed),
        "tags": sorted(all_tags),
    }


def _evaluate_meta_matchups(team, bundle):
    """Evaluate how well the team checks the top 15 meta threats using real Showdown counters data."""
    team_keys = {_normalize_key(p.get("species", "")) for p in team}
    covered = []
    vulnerable = []
    threat_counters = bundle["threat_counters"]

    for threat in bundle["top_threats"]:
        t_key = threat["key"]
        counters = threat_counters.get(t_key, {})
        # Find team members listed as checks/counters in real ladder data
        best_checks = []
        for member_key in team_keys:
            if member_key in counters:
                c_name, _, c_score = counters[member_key]
                best_checks.append((c_name, round(c_score * 100, 1)))
        best_checks.sort(key=lambda x: -x[1])

        if best_checks:
            covered.append({
                "threat": threat["name"],
                "usage": threat["usage"],
                "checked_by": [x[0] for x in best_checks[:2]],
            })
        else:
            vulnerable.append({
                "threat": threat["name"],
                "usage": threat["usage"],
            })

    total = len(bundle["top_threats"])
    coverage_pct = round((len(covered) / total) * 100) if total else 0
    return {
        "checked_count": len(covered),
        "total_threats": total,
        "coverage_pct": coverage_pct,
        "covered": covered,
        "vulnerable": vulnerable,
    }


def _format_showdown_paste(team, format_id="gen9ou"):
    stat_labels = {
        "hp": "HP",
        "atk": "Atk",
        "def": "Def",
        "spa": "SpA",
        "spd": "SpD",
        "spe": "Spe",
    }
    allow_tera = str(format_id or "").lower() != "gen9nationaldex"
    blocks = []
    for raw in team:
        p = _sanitize_pokemon_for_showdown(raw)
        species = p.get("species") or p.get("name") or "Unknown"
        item = p.get("item") or ""
        header = f"{species} @ {item}" if item else species
        lines = [header]

        if p.get("ability"):
            lines.append(f"Ability: {p['ability']}")
        if allow_tera and (p.get("teraType") or p.get("tera")):
            lines.append(f"Tera Type: {p.get('teraType') or p.get('tera')}")
        if p.get("level") and int(p["level"]) != 100:
            lines.append(f"Level: {p['level']}")

        evs = p.get("evs", {})
        ev_parts = [f"{evs[s]} {stat_labels[s]}" for s in STAT_KEYS if evs.get(s, 0) > 0]
        if ev_parts:
            lines.append("EVs: " + " / ".join(ev_parts))

        nature = p.get("nature") or "Serious"
        lines.append(f"{nature} Nature")

        ivs = p.get("ivs")
        if isinstance(ivs, dict):
            iv_parts = [f"{ivs[s]} {stat_labels[s]}" for s in STAT_KEYS if ivs.get(s, 31) != 31]
            if iv_parts:
                lines.append("IVs: " + " / ".join(iv_parts))

        for move in p.get("moves", []):
            if move:
                lines.append(f"- {move}")

        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _to_builder_pokemon(pokemon, dex_index, format_id="gen9ou"):
    cleaned = _sanitize_pokemon_for_showdown(pokemon)
    allow_tera = str(format_id or "").lower() != "gen9nationaldex"
    tera_val = cleaned.get("teraType", "") if allow_tera else ""
    species = cleaned.get("species") or cleaned.get("name") or "Unknown"
    info = dex_index.get(_normalize_key(species), {})
    abilities_map = info.get("abilities", {})
    abilities = list(abilities_map.values()) if isinstance(abilities_map, dict) else []
    if cleaned.get("ability") and cleaned["ability"] not in abilities:
        abilities.insert(0, cleaned["ability"])

    ivs = cleaned.get("ivs")
    if not isinstance(ivs, dict):
        ivs = {stat: 31 for stat in STAT_KEYS}

    return {
        "name": species,
        "species": species,
        "id": info.get("id") or _normalize_key(species),
        "sprite": cleaned.get("sprite") or _sprite_slug(species),
        "role": cleaned.get("role", ""),
        "types": cleaned.get("types") or info.get("types", []),
        "baseStats": cleaned.get("baseStats") or info.get("baseStats", {}),
        "abilities": abilities,
        "ability": cleaned.get("ability", abilities[0] if abilities else ""),
        "ability_reason": cleaned.get("ability_reason", ""),
        "item": cleaned.get("item", ""),
        "item_reason": cleaned.get("item_reason", ""),
        "nature": cleaned.get("nature", "Serious"),
        "level": int(cleaned.get("level", 100) or 100),
        "gender": cleaned.get("gender", ""),
        "tera": tera_val,
        "teraType": tera_val,
        "moves": list(cleaned.get("moves", []))[:4],
        "evs": cleaned.get("evs", {stat: 0 for stat in STAT_KEYS}),
        "ivs": ivs,
        "image": "",
        "move_reasons": cleaned.get("move_reasons") or {},
        "roles": cleaned.get("roles") or [],
        "is_mega": bool(cleaned.get("is_mega")),
        "mega_forme": cleaned.get("mega_forme"),
        "mega_stone": cleaned.get("mega_stone"),
        "pre_mega_types": cleaned.get("pre_mega_types"),
        "pre_mega_stats": cleaned.get("pre_mega_stats"),
        "pre_mega_ability": cleaned.get("pre_mega_ability"),
        "post_mega_types": cleaned.get("post_mega_types"),
        "post_mega_stats": cleaned.get("post_mega_stats"),
        "post_mega_ability": cleaned.get("post_mega_ability"),
        "stats_key": cleaned.get("stats_key") or species,
        "z_move": cleaned.get("z_move"),
        "z_analysis": cleaned.get("z_analysis"),
        "quality_warnings": cleaned.get("quality_warnings") or [],
    }


def _summarize_candidate(
    analyzed,
    bundle,
    playstyle="any",
    wanted_needs=None,
    legality_info=None,
    dex_index=None,
):
    dex_index = dex_index or _get_dex_index()
    wanted_needs = wanted_needs or []
    team = analyzed.get("pokemon", [])
    scores = analyzed.get("scores", {})
    combined = scores.get("combined", {})
    defensive = scores.get("defensive", {})
    offensive = scores.get("offensive", {})
    role_analysis = analyzed.get("role_analysis", {})
    matchup_analysis = analyzed.get("matchup_analysis", {})

    legality_info = legality_info or {"valid": True, "problems": [], "error": None}
    style_report = _evaluate_playstyle_and_needs(team, playstyle, wanted_needs, dex_index)
    meta_matchups = _evaluate_meta_matchups(team, bundle)

    fmt_id = analyzed.get("format") or "gen9ou"
    fmt_info, fmt_rules = _get_fmt_info_and_rules(fmt_id)
    stats_pokemon_bi = (bundle.get("stats") or {}).get("pokemon") or {}
    validator_problems = []
    if not legality_info.get("valid", True):
        validator_problems = list(legality_info.get("problems") or [])
        if legality_info.get("error"):
            validator_problems.append(str(legality_info["error"]))
    intel = _bi_score_team(
        team,
        stats_pokemon=stats_pokemon_bi,
        playstyle=playstyle,
        needs=wanted_needs,
        is_doubles=(fmt_info.get("gameType") == "doubles"),
        fmt_info=fmt_info,
        rules=fmt_rules,
        validator_problems=validator_problems,
        meta_threats=bundle.get("top_threats") or [],
    )
    quality_warnings = intel.get("quality_warnings") or []

    base_overall = intel.get("combined", {}).get("score", combined.get("score", 0))
    needs_ratio = (
        style_report["needs_met"] / style_report["needs_total"]
        if style_report["needs_total"]
        else 1.0
    )
    if playstyle == "any" and not wanted_needs:
        final_overall = round(base_overall * 0.8 + meta_matchups["coverage_pct"] * 0.2)
    else:
        final_overall = round(
            base_overall * 0.45
            + style_report["playstyle_fit"] * 0.30
            + meta_matchups["coverage_pct"] * 0.15
            + (needs_ratio * 100) * 0.10
        )
    # Critical legality conflicts must dominate any high raw score
    if not legality_info.get("valid", False) or intel.get("hard_penalties"):
        cap = 42 if not legality_info.get("valid", False) else 100
        for hp in intel.get("hard_penalties") or []:
            if hp.get("code") == "legality_cap":
                cap = min(cap, 30)
            if hp.get("severity") == "critical":
                cap = min(cap, 42)
        final_overall = min(final_overall, cap)

    builder_team = [_to_builder_pokemon(p, dex_index, fmt_id) for p in team]
    for bm in builder_team:
        bm["quality_warnings"] = [
            w for w in quality_warnings
            if w.get("pokemon") in (None, "", bm.get("species"), bm.get("name"))
        ]

    return {
        "name": analyzed.get("name", "PokemonPilot Team"),
        "rank": analyzed.get("rank"),
        "format": analyzed.get("format"),
        "format_label": SUPPORTED_FORMATS.get(analyzed.get("format"), analyzed.get("format")),
        "source": analyzed.get("source", "original_generated"),
        "legality": {
            "valid": bool(legality_info.get("valid", False)),
            "problems": legality_info.get("problems", []),
            "error": legality_info.get("error"),
        },
        "scores": {
            "overall": max(0, min(100, final_overall)),
            "base_overall": base_overall,
            "playstyle_fit": style_report["playstyle_fit"],
            "meta_coverage": meta_matchups["coverage_pct"],
            "defensive": intel.get("defensive", {}).get("score", defensive.get("score", 0)),
            "offensive": intel.get("offensive", {}).get("score", offensive.get("score", 0)),
            "speed": intel.get("speed", scores.get("speed", 0)),
            "roles": intel.get("roles", scores.get("roles", 0)),
            "synergy": intel.get("synergy", scores.get("synergy", 0)),
            "matchups": scores.get("matchups", 0),
            "criteria": intel.get("criteria") or {},
            "weights": intel.get("weights") or {},
            "hard_penalties": intel.get("hard_penalties") or [],
            "combined": intel.get("combined") or {"score": base_overall},
            "context": intel.get("context") or {},
        },
        "criteria": intel.get("criteria") or {},
        "quality_warnings": quality_warnings,
        "hard_penalties": intel.get("hard_penalties") or [],
        "playstyle": style_report,
        "meta_matchups": meta_matchups,
        "roles": role_analysis.get("roles", []),
        "weakness_summary": {
            "total_2x": defensive.get("total_2x_weaknesses", 0),
            "total_4x": defensive.get("total_4x_weaknesses", 0),
            "uncovered_defensive": matchup_analysis.get("uncovered_types", []),
            "dangerous_types": matchup_analysis.get("dangerous_types", []),
            "uncovered_offensive": analyzed.get("diagnostics", {}).get("uncovered_types", []),
        },
        "speed_order": analyzed.get("speed_analysis", {}).get("team_speed_order", []),
        "pokemon": builder_team,
        "showdown_paste": _format_showdown_paste(team, fmt_id),
    }


def _resolve_species_list(raw_list, bundle):
    if not raw_list:
        return [], []
    resolved = []
    missing = []
    seen = set()
    lookup = bundle["species_lookup"]
    for raw in raw_list:
        name = str(raw or "").strip()
        if not name:
            continue
        canonical = lookup.get(_normalize_key(name))
        if canonical:
            if canonical not in seen:
                resolved.append(canonical)
                seen.add(canonical)
        else:
            missing.append(name)
    return resolved, missing


def get_generator_options():
    return {
        "formats": [{"id": k, "label": v} for k, v in SUPPORTED_FORMATS.items()],
        "playstyles": PLAYSTYLES,
        "needs": TEAM_NEEDS,
    }


def get_format_data_summary(format_id):
    fmt = _validate_format_id(format_id)
    bundle = _get_format_bundle(fmt)
    stats = bundle["stats"]
    update_status = get_update_status().get("formats", {}).get(fmt, {})
    metagame_tags = stats.get("metagame", {}).get("tags", {})
    top_tags = [
        {"tag": k, "pct": round(float(v) * 100, 1)}
        for k, v in sorted(metagame_tags.items(), key=lambda x: -x[1])[:8]
    ]
    return {
        "format": fmt,
        "label": SUPPORTED_FORMATS[fmt],
        "battles": int(stats.get("battles", 0) or 0),
        "stats_species_count": len(stats.get("pokemon", {})),
        "pool_count": len(bundle["pool"]),
        "sample_teams_count": len(bundle["sample_teams"]),
        "top_threats": bundle["top_threats"][:12],
        "metagame_tags": top_tags,
        "last_updated": update_status.get("completed_at") or update_status.get("updated_at"),
    }


def get_pool_species(format_id):
    fmt = _validate_format_id(format_id)
    bundle = _get_format_bundle(fmt)
    dex_index = _get_dex_index()
    stats_pokemon = bundle["stats"].get("pokemon", {})

    entries = []
    for species, sets in bundle["pool"].items():
        info = dex_index.get(_normalize_key(species), {})
        usage = stats_pokemon.get(species, {}).get("usage", {})
        usage_pct = round(
            float(usage.get("weighted", usage.get("real", 0)) or 0) * 100,
            2,
        )
        entries.append({
            "name": species,
            "id": info.get("id") or _normalize_key(species),
            "sprite": _sprite_slug(species),
            "types": info.get("types", []),
            "usage": usage_pct,
            "roles": [s.get("role", "") for s in sets if s.get("role")],
        })

    entries.sort(key=lambda item: (-item["usage"], item["name"]))
    return {
        "format": fmt,
        "label": SUPPORTED_FORMATS[fmt],
        "count": len(entries),
        "species": entries,
    }


def get_ranked_teams(
    format_id,
    limit=15,
    seed_species=None,
    exclude_species=None,
    playstyle="any",
    needs=None,
):
    fmt = _validate_format_id(format_id)
    playstyle = _validate_playstyle(playstyle)
    wanted_needs = _validate_needs(needs)
    limit = max(1, min(50, int(limit or 15)))
    bundle = _get_format_bundle(fmt)

    if fmt not in _CACHE["ranked"]:
        ranked_path = GENERATED_DIR / f"{fmt}_ranked_candidates.json"
        if not ranked_path.exists():
            return {
                "format": fmt,
                "label": SUPPORTED_FORMATS[fmt],
                "total": 0,
                "teams": [],
            }
        _CACHE["ranked"][fmt] = load_json(ranked_path)

    ranked_data = _CACHE["ranked"][fmt]
    rankings = ranked_data.get("rankings", [])
    dex_index = _get_dex_index()

    seed_keys = {_normalize_key(s) for s in (seed_species or []) if str(s).strip()}
    exclude_keys = {_normalize_key(s) for s in (exclude_species or []) if str(s).strip()}

    summarized = []
    for item in rankings:
        member_keys = {_normalize_key(p.get("species", "")) for p in item.get("pokemon", [])}
        if seed_keys and not seed_keys.issubset(member_keys):
            continue
        if exclude_keys and (exclude_keys & member_keys):
            continue
        summarized.append(
            _summarize_candidate(
                item,
                bundle=bundle,
                playstyle=playstyle,
                wanted_needs=wanted_needs,
                legality_info={"valid": True, "problems": [], "error": None},
                dex_index=dex_index,
            )
        )

    summarized.sort(
        key=lambda t: (t["scores"]["overall"], t["scores"]["playstyle_fit"], t["scores"]["meta_coverage"]),
        reverse=True,
    )
    for i, item in enumerate(summarized, start=1):
        item["rank"] = i

    return {
        "format": fmt,
        "label": SUPPORTED_FORMATS[fmt],
        "total": len(summarized),
        "teams": summarized[:limit],
    }


def _get_fmt_info_and_rules(fmt):
    try:
        from engine.format_registry import get_format, get_format_rules
        fmt_info = get_format(fmt)
        rules = (get_format_rules(fmt) or {}).get("rules") or {}
        if fmt_info:
            return fmt_info, rules
    except Exception:
        pass
    return {
        "id": fmt, "name": SUPPORTED_FORMATS.get(fmt, fmt), "shortName": SUPPORTED_FORMATS.get(fmt, fmt),
        "allowMega": fmt in ("gen9nationaldex", "gen9nationaldexubers"),
        "allowZ": fmt in ("gen9nationaldex", "gen9nationaldexubers"),
        "allowTera": fmt == "gen9ou",
        "gameType": "singles", "gen": 9,
    }, {"allowTera": fmt == "gen9ou", "allowMega": fmt in ("gen9nationaldex", "gen9nationaldexubers"), "allowZ": fmt in ("gen9nationaldex", "gen9nationaldexubers")}


def _set_intel(opt, species, dex_index, fmt, playstyle, fmt_info, rules, cache):
    """Cached Showdown-grounded evaluation of one pool set."""
    key = (playstyle, species, id(opt))
    if key in cache:
        return cache[key]
    info = dex_index.get(_normalize_key(species), {})
    draft = dict(opt)
    draft.setdefault("species", species)
    draft.setdefault("name", species)
    draft["types"] = info.get("types") or (draft.get("types") or [])
    draft["baseStats"] = info.get("baseStats") or (draft.get("baseStats") or {})
    draft.setdefault("playstyle", playstyle)
    ctx = _bi_derive_context([draft], playstyle if playstyle in ("rain", "sun", "sand", "snow") else "any")
    moves = list(draft.get("moves") or [])
    move_evals = {}
    move_warnings = []
    for mv_name in moves:
        ev = _bi_evaluate_move(
            mv_name, draft, ctx,
            team_moves=[m for m in moves if m != mv_name],
            usage_pct=None, is_doubles=(fmt_info.get("gameType") == "doubles"),
        )
        move_evals[mv_name] = ev
        move_warnings.extend(ev.get("warnings") or [])
    ability_ev = _bi_evaluate_ability(draft, draft.get("ability"), ctx, [draft], fmt_info, rules)
    item_ev = _bi_evaluate_item(draft, draft.get("item"), ctx, fmt_info, rules, team=[draft], allow_warnings=True)
    move_avg = sum(ev["score"] for ev in move_evals.values()) / max(1, len(move_evals))
    roles = _bi_infer_roles(draft, is_doubles=(fmt_info.get("gameType") == "doubles"), ctx=ctx)
    warnings = move_warnings + (ability_ev.get("warnings") or []) + (item_ev.get("warnings") or [])
    warning_penalty = 0.0
    for w in warnings:
        warning_penalty += 12.0 if w.get("severity") in ("critical", "error") else 2.5
    eff = _bi_effective_mon(draft)
    intel_score = move_avg * 0.36 + float(item_ev.get("score", 65.0)) * 0.30 + float(ability_ev.get("score", 65.0)) * 0.24 + min(10.0, len(roles) * 2.0)
    zinfo = _bi_z_move_for_mon(draft) if _bi_is_z_crystal(draft.get("item") or "") else {"is_z": False, "valid": True}
    result = {
        "intel_score": max(0.0, min(100.0, intel_score - warning_penalty)),
        "move_avg": move_avg,
        "move_evals": move_evals,
        "ability_eval": ability_ev,
        "item_eval": item_ev,
        "roles": roles,
        "warnings": warnings,
        "ctx": ctx,
        "eff": eff,
        "zinfo": zinfo,
        "mega": bool(_bi_mega_stone_info(draft.get("item") or "") or eff.get("is_mega")),
    }
    cache[key] = result
    return result


def _enrich_live_mon(mon, species, dex_index, fmt, playstyle, intel):
    info = dex_index.get(_normalize_key(species), {})
    mon["species"] = mon.get("species") or species
    mon["name"] = mon.get("name") or mon.get("species")
    mon["types"] = mon.get("types") or info.get("types") or []
    mon["baseStats"] = mon.get("baseStats") or info.get("baseStats") or {}
    mon["sprite"] = mon.get("sprite") or _sprite_slug(mon.get("species"))
    mon["stats_key"] = mon.get("stats_key") or mon.get("species")
    mon["roles"] = intel.get("roles") or _bi_infer_roles(mon, ctx=intel.get("ctx"))
    mon["role"] = " / ".join(mon["roles"][:2])
    mon["move_reasons"] = {
        mv: "; ".join((ev.get("reasons") or ["selected for coverage/utility"])[:2])
        for mv, ev in (intel.get("move_evals") or {}).items()
    }
    item_ev = intel.get("item_eval") or {}
    mon["item_reason"] = mon.get("item_reason") or (item_ev.get("reasons") or ["Top competitive Smogon ladder held item aligned with this role."])[0]
    ability_ev = intel.get("ability_eval") or {}
    mon["ability_reason"] = mon.get("ability_reason") or (ability_ev.get("reasons") or ["Most common competitive ability for this set."])[0]
    eff = _bi_effective_mon(mon)
    if eff.get("is_mega"):
        mon.update({
            "is_mega": True,
            "mega_forme": eff.get("mega_forme"),
            "mega_stone": eff.get("mega_stone"),
            "pre_mega_types": eff.get("pre_mega_types"),
            "pre_mega_stats": eff.get("pre_mega_stats"),
            "pre_mega_ability": eff.get("pre_mega_ability") or mon.get("ability"),
            "post_mega_types": eff.get("post_mega_types"),
            "post_mega_stats": eff.get("post_mega_stats"),
            "post_mega_ability": eff.get("post_mega_ability"),
        })
    zinfo = _bi_z_move_for_mon(mon) if _bi_is_z_crystal(mon.get("item") or "") else None
    if zinfo and zinfo.get("is_z"):
        mon["z_analysis"] = zinfo
    return mon


def _select_best_set_for_playstyle(species, bundle, dex_index, playstyle, wanted_needs, existing_tags, team=None, fmt=None, attempt_idx=0, prefer_alternative=False):
    options = bundle["pool"][species]
    fmt = fmt or bundle.get("format") or "gen9ou"
    fmt_info, rules = _get_fmt_info_and_rules(fmt)
    cache = bundle.setdefault("_intel_cache", {})
    team = list(team or [])
    team_has_mega = any(
        (m.get("is_mega") or _bi_mega_stone_info(m.get("item") or ""))
        for m in team
    )
    team_has_z = any(_bi_is_z_crystal(m.get("item") or "") for m in team)
    scored = []
    for idx, opt in enumerate(options):
        item_name = opt.get("item") or ""
        is_stone = bool(_bi_mega_stone_info(item_name))
        is_z = _bi_is_z_crystal(item_name)
        # Format / one-Mega / Z compatibility hard guards
        if is_stone and not (fmt_info.get("allowMega") or rules.get("allowMega")):
            continue
        if is_z and not (fmt_info.get("allowZ") or rules.get("allowZ")):
            continue
        if is_stone and team_has_mega:
            continue
        if is_z and team_has_z:
            continue
        prof = _extract_set_profile(opt, dex_index)
        s = _score_set_for_playstyle(prof, playstyle, wanted_needs, existing_tags)
        intel = _set_intel(opt, species, dex_index, fmt, playstyle, fmt_info, rules, cache)
        if is_z and not intel["zinfo"].get("valid"):
            continue
        if any(w.get("severity") in ("critical", "error") for w in intel["warnings"]):
            # Invalid ability/ability-item/weather failure: strongly deprioritize (still allowed if only option)
            s -= 40.0
        # Favor the team's actual weather/terrain plan when already established
        ctx_team = _bi_derive_context(team + [dict(opt, species=species, types=prof.get("types") or [], baseStats={})], playstyle)
        player_weather = ctx_team.get("weather")
        if player_weather:
            eff_ab = _bi_effective_mon(dict(opt, species=species, types=prof.get("types") or [])).get("ability") or ""
            ab_key = _bi_norm(eff_ab)
            if ab_key in WEATHER_SETTER_ABILITIES and WEATHER_SETTER_ABILITIES[ab_key] == player_weather:
                s += 4.0
            if ab_key in ("chlorophyll", "swiftswim", "sandrush", "slushrush", "solarpower", "sandforce", "raindish", "dryskin") and player_weather in ("sun", "rain", "sand", "snow"):
                s += 2.5
        s += intel["intel_score"] * 0.42
        # Strategic Mega / Z preference (not forced; only when legal and compatible)
        if is_stone and (fmt_info.get("allowMega") or rules.get("allowMega")):
            s += 2.0
        if is_z and intel["zinfo"].get("valid"):
            s += 1.2 + min(2.0, float(intel["zinfo"].get("power") or 0) / 100.0)
        # Attack coverage/speed role balance bonus based on current team
        if team:
            role_counts = {}
            for m in team:
                for r in (m.get("roles") or []):
                    role_counts[r] = role_counts.get(r, 0) + 1
            for r in intel["roles"]:
                if r == "Hazard Setter" and role_counts.get("Hazard Setter") == 0:
                    s += 2.0
                if r == "Hazard Remover" and role_counts.get("Hazard Remover") == 0:
                    s += 1.8
                if r in ("Speed Control", "Revenge Killer") and role_counts.get(r, 0) == 0:
                    s += 1.2
                if r in ("Setup Sweeper", "Wallbreaker") and role_counts.get(r, 0) == 0:
                    s += 1.4
            # Ensure chosen set has an attacking move matching the team's needs
        scored.append((opt, s, intel, idx))
    if not scored:
        # Fallback: allow first option only if no hard format conflicts with item types
        scored = [(options[0], -100.0, _set_intel(options[0], species, dex_index, fmt, playstyle, fmt_info, rules, cache), 0)]
    scored.sort(key=lambda x: (-x[1], x[3]))
    pick = scored[0]
    if prefer_alternative and len(scored) > 1:
        pick = scored[min(attempt_idx, len(scored) - 1)]
    best, _, intel, _ = pick
    mon = _sanitize_pokemon_for_showdown(best)
    # Map default atk IV for special attackers / event IVs where applicable
    mon = _enrich_live_mon(mon, species, dex_index, fmt, playstyle, intel)
    return mon


def _choose_next_species_smart(team, bundle, dex_index, playstyle, wanted_needs, excluded_set, fmt=None, attempt_idx=0):
    selected = {p["species"] for p in team}
    selected_base = {_bi_base_species(p.get("species") or "") for p in team}
    remaining = [
        sp for sp in bundle["pool"]
        if sp not in selected and _bi_base_species(sp) not in selected_base and sp not in excluded_set
    ]
    if not remaining:
        return None

    existing_tags = set()
    for member in team:
        existing_tags.update(_extract_set_profile(member, dex_index)["tags"])

    stats = bundle["stats"]
    sample_pair_scores = bundle["sample_pair_scores"]
    fmt = fmt or bundle.get("format") or "gen9ou"
    fmt_info, rules = _get_fmt_info_and_rules(fmt)
    cache = bundle.setdefault("_intel_cache", {})
    team_has_mega = any(m.get("is_mega") or _bi_mega_stone_info(m.get("item") or "") for m in team)
    team_has_z = any(_bi_is_z_crystal(m.get("item") or "") for m in team)
    ranked = []

    for species in remaining:
        options = bundle["pool"][species]
        usable = []
        for opt in options:
            item_name = opt.get("item") or ""
            if _bi_mega_stone_info(item_name):
                if not (fmt_info.get("allowMega") or rules.get("allowMega")) or team_has_mega:
                    continue
            if _bi_is_z_crystal(item_name):
                if not (fmt_info.get("allowZ") or rules.get("allowZ")) or team_has_z:
                    continue
            usable.append(opt)
        if not usable:
            continue
        synergy = sum(
            get_pair_score(species, member, stats, sample_pair_scores)
            for member in selected
        )
        usage = get_usage(species, stats)

        best_style_bonus = 0.0
        best_intel_bonus = 0.0
        species_roles = []
        best_opt = None
        best_opt_score = -1e9
        for opt in usable:
            prof = _extract_set_profile(opt, dex_index)
            sb = _score_set_for_playstyle(prof, playstyle, wanted_needs, existing_tags)
            intel = _set_intel(opt, species, dex_index, fmt, playstyle, fmt_info, rules, cache)
            if _bi_is_z_crystal(opt.get("item") or "") and not intel["zinfo"].get("valid"):
                continue
            ib = intel["intel_score"]
            if any(w.get("severity") in ("critical", "error") for w in intel["warnings"]):
                ib -= 45.0
            if sb + ib > best_opt_score:
                best_opt_score = sb + ib
                best_style_bonus = sb
                best_intel_bonus = ib
                species_roles = intel["roles"]
                best_opt = opt
        if best_opt is None:
            continue
        # Weather/terrain plan fit
        plan_bonus = 0.0
        if playstyle in ("rain", "sun", "sand", "snow"):
            prof = _extract_set_profile(best_opt, dex_index)
            if _is_weather_setter(prof, playstyle):
                plan_bonus += 8.0
            elif _is_weather_abuser(prof, playstyle):
                plan_bonus += 4.5
        # Role balance bonuses (only when missing)
        team_roles = {r for m in team for r in (m.get("roles") or [])}
        for r in species_roles:
            if r in ("Hazard Setter", "Hazard Remover") and r not in team_roles:
                plan_bonus += 2.2
            elif r in ("Setup Sweeper", "Speed Control", "Revenge Killer", "Wallbreaker") and r not in team_roles:
                plan_bonus += 1.2
        # Counter bonus: reward species that check threats currently unchecked
        threat_bonus = 0.0
        sp_key = _normalize_key(species)
        for threat in bundle["top_threats"][:10]:
            t_counters = bundle["threat_counters"].get(threat["key"], {})
            if sp_key in t_counters:
                if not any(_normalize_key(m["species"]) in t_counters for m in team):
                    threat_bonus += 0.9

        # Slight bonus for bringing a legal Mega / Z option in formats that allow them
        sp_mega_bonus = 0.0
        if not team_has_mega and (fmt_info.get("allowMega") or rules.get("allowMega")):
            if any(_bi_mega_stone_info(o.get("item") or "") for o in usable):
                sp_mega_bonus += 1.6
        if not team_has_z and (fmt_info.get("allowZ") or rules.get("allowZ")):
            if any(_bi_is_z_crystal(o.get("item") or "") for o in usable):
                sp_mega_bonus += 1.0

        score = (
            synergy * 4.5
            + best_style_bonus * 0.45
            + best_intel_bonus * 0.32
            + plan_bonus
            + threat_bonus
            + sp_mega_bonus
            + usage * 3.0
        )
        ranked.append((species, score))

    ranked.sort(key=lambda item: (-item[1], item[0]))
    shortlist = ranked[:min(6, len(ranked))]
    if not shortlist:
        return None
    if attempt_idx <= 0:
        return shortlist[0][0]
    return shortlist[min(attempt_idx, len(shortlist) - 1)][0]


def _build_team_smart(bundle, dex_index, seeds, excluded_set, playstyle, wanted_needs, fmt=None, attempt_idx=0):
    pool = bundle["pool"]
    available = [sp for sp in pool if sp not in excluded_set]
    if len(available) < 6:
        raise ValueError("Too many excluded Pokémon — fewer than 6 available in the pool.")
    fmt = fmt or bundle.get("format") or "gen9ou"

    team = []
    existing_tags = set()

    for species in seeds:
        chosen = _select_best_set_for_playstyle(
            species, bundle, dex_index, playstyle, wanted_needs, existing_tags,
            team=team, fmt=fmt, attempt_idx=attempt_idx, prefer_alternative=(attempt_idx > 0),
        )
        team.append(chosen)
        existing_tags.update(_extract_set_profile(chosen, dex_index)["tags"])

    # Auto-pick a weather setter if user picked a weather playstyle without seeding one (deterministic best)
    if playstyle in WEATHER_SETTERS and len(team) < 6:
        already_has_setter = any(
            _is_weather_setter(_extract_set_profile(p, dex_index), playstyle)
            for p in team
        )
        if not already_has_setter:
            setters = [
                sp for sp in available
                if sp not in {p["species"] for p in team}
                and any(
                    _is_weather_setter(_extract_set_profile(opt, dex_index), playstyle)
                    for opt in pool[sp]
                )
            ]
            if setters:
                setters.sort(key=lambda sp: (-get_usage(sp, bundle["stats"]), sp))
                setter_sp = setters[min(attempt_idx, len(setters) - 1)] if attempt_idx > 0 else setters[0]
                chosen = _select_best_set_for_playstyle(
                    setter_sp, bundle, dex_index, playstyle, wanted_needs, existing_tags,
                    team=team, fmt=fmt, attempt_idx=0,
                )
                team.append(chosen)
                existing_tags.update(_extract_set_profile(chosen, dex_index)["tags"])

    # Auto-seed from archetype-friendly pool if no seeds yet
    if not team:
        scored_starters = []
        for sp in available:
            best_b = max(
                _score_set_for_playstyle(
                    _extract_set_profile(opt, dex_index),
                    playstyle,
                    wanted_needs,
                    set(),
                )
                for opt in pool[sp]
            )
            scored_starters.append((sp, best_b + get_usage(sp, bundle["stats"]) * 12))
        scored_starters.sort(key=lambda x: (-x[1], x[0]))
        starter_sp = scored_starters[min(attempt_idx, min(11, len(scored_starters) - 1))][0] if attempt_idx > 0 else scored_starters[0][0]
        chosen = _select_best_set_for_playstyle(
            starter_sp, bundle, dex_index, playstyle, wanted_needs, existing_tags,
            team=team, fmt=fmt, attempt_idx=0,
        )
        team.append(chosen)
        existing_tags.update(_extract_set_profile(chosen, dex_index)["tags"])

    while len(team) < 6:
        next_sp = _choose_next_species_smart(
            team, bundle, dex_index, playstyle, wanted_needs, excluded_set,
            fmt=fmt, attempt_idx=attempt_idx if attempt_idx > 0 else 0,
        )
        if not next_sp:
            return None
        chosen = _select_best_set_for_playstyle(
            next_sp, bundle, dex_index, playstyle, wanted_needs, existing_tags,
            team=team, fmt=fmt, attempt_idx=attempt_idx if attempt_idx > 0 else 0,
            prefer_alternative=(attempt_idx > 0 and len(team) >= 4),
        )
        team.append(chosen)
        existing_tags.update(_extract_set_profile(chosen, dex_index)["tags"])

    if len({p["species"] for p in team}) != 6:
        return None
    return team


def generate_live_teams(
    format_id,
    seed_species=None,
    exclude_species=None,
    playstyle="any",
    needs=None,
    count=3,
    attempts=24,
    validate=True,
    instructions="",
):
    from engine.competitive_intel import parse_team_instructions

    fmt = _validate_format_id(format_id)
    parsed_instr = parse_team_instructions(instructions)
    if parsed_instr.get("detected"):
        if str(playstyle or "any").lower() in ("any", "", "none") and parsed_instr.get("playstyle"):
            playstyle = parsed_instr["playstyle"] if parsed_instr["playstyle"] in PLAYSTYLE_MAP else playstyle
        needs_list = list(needs or [])
        for nd in parsed_instr.get("needs") or []:
            if nd in TEAM_NEED_IDS and nd not in needs_list:
                needs_list.append(nd)
        needs = needs_list
    playstyle = _validate_playstyle(playstyle)
    wanted_needs = _validate_needs(needs)
    count = max(1, min(6, int(count or 3)))
    attempts = max(count * 4, min(48, int(attempts or 24)))

    bundle = _get_format_bundle(fmt)
    dex_index = _get_dex_index()

    seeds, missing_seeds = _resolve_species_list(seed_species, bundle)
    if missing_seeds:
        raise ValueError(
            "These Pokémon are not in the competitive pool for "
            f"{SUPPORTED_FORMATS[fmt]}: {', '.join(missing_seeds)}"
        )
    seeds = seeds[:6]

    excludes, _ = _resolve_species_list(exclude_species, bundle)
    overlap = set(seeds) & set(excludes)
    if overlap:
        raise ValueError(f"Pokémon cannot be both required and excluded: {', '.join(sorted(overlap))}")
    excluded_set = set(excludes)

    defensive_engine, offensive_engine, speed_engine = _get_evaluators(fmt)

    raw_scored = []
    seen = set()
    tries = 0
    max_tries = attempts * 4

    while len(raw_scored) < attempts and tries < max_tries:
        tries += 1
        team = _build_team_smart(
            bundle, dex_index, seeds, excluded_set, playstyle, wanted_needs,
            fmt=fmt, attempt_idx=tries - 1,
        )
        if not team:
            continue
        signature = tuple(sorted(p["species"] for p in team))
        if signature in seen:
            continue
        seen.add(signature)

        candidate = {
            "name": f"Pilot Build {len(raw_scored) + 1}",
            "format": fmt,
            "source": "live_generated",
            "score": 0,
            "pokemon": team,
        }
        try:
            analyzed = analyze_candidate(
                candidate,
                defensive_engine,
                offensive_engine,
                speed_engine,
                {},
            )
            summarized = _summarize_candidate(
                analyzed,
                bundle=bundle,
                playstyle=playstyle,
                wanted_needs=wanted_needs,
                legality_info={"valid": True, "problems": [], "error": None},
                dex_index=dex_index,
            )
            raw_scored.append((analyzed, summarized))
        except Exception:
            continue

    raw_scored.sort(
        key=lambda pair: (
            pair[1]["scores"]["overall"],
            pair[1]["scores"]["playstyle_fit"],
            pair[1]["scores"]["meta_coverage"],
            pair[1]["scores"]["base_overall"],
        ),
        reverse=True,
    )

    accepted = []
    fallback = []
    rejected_count = 0

    for analyzed, summarized in raw_scored:
        if len(accepted) >= count:
            break
        if validate:
            legality = validate_team(normalize_team(analyzed["pokemon"]), fmt)
        else:
            legality = {"valid": True, "problems": [], "error": None}

        summarized["legality"] = {
            "valid": bool(legality.get("valid", False)),
            "problems": legality.get("problems", []),
            "error": legality.get("error"),
        }

        if legality.get("valid"):
            idx = len(accepted) + 1
            ps_label = PLAYSTYLE_MAP[playstyle]["label"]
            summarized["rank"] = idx
            summarized["name"] = (
                f"{seeds[0]} {ps_label} #{idx}"
                if seeds
                else f"{ps_label} Team #{idx}"
            )
            accepted.append(summarized)
        else:
            rejected_count += 1
            fallback.append(summarized)

    teams = accepted if accepted else fallback[:count]
    try:
        from engine.multiformat_generator import (
            _build_mechanics_dict,
            _build_mon_explanation,
            _build_slot_alternatives,
            _build_team_strategy,
            _build_team_weaknesses_and_threats,
            _get_chart,
            _infer_mon_roles,
            _recommend_leads,
            _usage_val,
        )
        from engine.format_registry import get_format as _reg_get_format, get_format_rules as _reg_get_rules
        stats_pokes = (bundle.get("stats") or {}).get("pokemon") or {}
        chart = _get_chart()
        fmt_info = _reg_get_format(fmt) or {"id": fmt, "name": SUPPORTED_FORMATS[fmt], "shortName": SUPPORTED_FORMATS[fmt], "gen": 9}
        fmt_rules = (_reg_get_rules(fmt) or {}).get("rules") or {}
        mech = _build_mechanics_dict(fmt_info, fmt_rules)
        pool_ranked = sorted(
            [(sp, rec, _usage_val(rec)) for sp, rec in stats_pokes.items() if isinstance(rec, dict)],
            key=lambda x: -x[2],
        )[:25]
        for t in teams:
            mons = t.get("pokemon") or []
            used_keys = {_normalize_key(m.get("species") or m.get("name") or "") for m in mons}
            team_ctx = _bi_derive_context(mons, playstyle)
            q_warnings = t.get("quality_warnings") or []
            for m in mons:
                if not m.get("types"):
                    m["types"] = (dex_index.get(_normalize_key(m.get("species") or m.get("name") or "")) or {}).get("types") or (_bi_get_species(m.get("species") or "") or {}).get("types") or []
                if not m.get("baseStats"):
                    m["baseStats"] = (dex_index.get(_normalize_key(m.get("species") or m.get("name") or "")) or {}).get("baseStats") or (_bi_get_species(m.get("species") or "") or {}).get("baseStats") or {}
                roles = m.get("roles") or _bi_infer_roles(m, ctx=team_ctx)
                m["roles"] = roles
                m["role"] = " / ".join(roles[:2])
                if not m.get("explanation_lines"):
                    ex = _build_mon_explanation(m, mons, chart, fmt_info, ctx=team_ctx)
                    m["explanation_lines"] = ex
                    m["explanation"] = "\n".join(ex)
                ex_ctx = _bi_derive_context(mons, playstyle)
                if m.get("is_mega") or _bi_mega_stone_info(m.get("item") or ""):
                    eff = _bi_effective_mon(m)
                    m.update({
                        "is_mega": True,
                        "mega_forme": eff.get("mega_forme"),
                        "mega_stone": eff.get("mega_stone"),
                        "pre_mega_types": eff.get("pre_mega_types"),
                        "pre_mega_stats": eff.get("pre_mega_stats"),
                        "pre_mega_ability": eff.get("pre_mega_ability") or m.get("ability"),
                        "post_mega_types": eff.get("post_mega_types"),
                        "post_mega_stats": eff.get("post_mega_stats"),
                        "post_mega_ability": eff.get("post_mega_ability"),
                    })
                    if eff.get("mega_forme") and "Mega Evolution:" not in " ".join(m.get("explanation_lines") or []):
                        ex = _build_mon_explanation(m, mons, chart, fmt_info, ctx=ex_ctx)
                        m["explanation_lines"] = ex
                        m["explanation"] = "\n".join(ex)
                if _bi_is_z_crystal(m.get("item") or ""):
                    zi = _bi_z_move_for_mon(m)
                    m["z_move"] = {
                        "item": zi.get("item"), "z_move": zi.get("z_move"), "base_move": zi.get("base_move"),
                        "power": zi.get("power"), "type": zi.get("type"), "valid": zi.get("valid"),
                        "purpose": zi.get("purpose"), "limitations": zi.get("limitations"),
                    }
                    if "Z-Move:" not in " ".join(m.get("explanation_lines") or []):
                        ex = _build_mon_explanation(m, mons, chart, fmt_info, ctx=ex_ctx)
                        m["explanation_lines"] = ex
                        m["explanation"] = "\n".join(ex)
                m["quality_warnings"] = [
                    w for w in q_warnings
                    if w.get("pokemon") in (None, "", m.get("species"), m.get("name"))
                ]
                m["alternatives"] = _build_slot_alternatives(m, stats_pokes, used_keys, allow_items=True)
            t["recommended_leads"] = _recommend_leads(mons, dex_index, chart)
            w_list, thr_list = _build_team_weaknesses_and_threats(mons, stats_pokes, pool_ranked, dex_index, chart)
            t["weaknesses"] = w_list
            t["threats"] = thr_list
            if not t.get("strategy"):
                t["strategy"] = _build_team_strategy(mons, PLAYSTYLE_MAP[playstyle]["label"], fmt_info, [x[0] for x in pool_ranked[:10]])
            strategy = dict(t["strategy"])
            strategy["context"] = team_ctx
            if team_ctx.get("weather"):
                wname = WEATHER_NAMES.get(team_ctx["weather"], team_ctx["weather"]).title()
                w_setters = [s["species"] for s in (team_ctx.get("weather_sources") or []) if s.get("weather") == team_ctx["weather"]]
                strategy["weather_plan"] = f"{wname} plan set by {', '.join(dict.fromkeys(w_setters)) or 'the team'}; abuse it with weather-boosted moves/abilities and avoid conflicting setters."
                strategy.setdefault("win_conditions", []).append(f"Maintain {wname} pressure from {', '.join(dict.fromkeys(w_setters)) or 'the setter'} to enable boosted attacks/speed.")
            if team_ctx.get("terrain"):
                tname = TERRAIN_NAMES.get(team_ctx["terrain"], team_ctx["terrain"]).title()
                strategy["terrain_plan"] = f"{tname} Terrain set by {', '.join(dict.fromkeys(s['species'] for s in (team_ctx.get('terrain_sources') or [])))}; leverage terrain-boosted moves."
            mega_users = [m for m in mons if m.get("is_mega") or _bi_mega_stone_info(m.get("item") or "")]
            if mega_users:
                mu = mega_users[0]
                eff = _bi_effective_mon(mu)
                strategy["mega_plan"] = f"Mega slot: {mu.get('species')} @ {mu.get('item')} -> {eff.get('mega_forme') or mu.get('mega_forme')} (ability {eff.get('post_mega_ability') or mu.get('post_mega_ability') or mu.get('ability')}); only this Pokémon should Mega Evolve."
            z_users = [m for m in mons if _bi_is_z_crystal(m.get("item") or "")]
            if z_users:
                zi = _bi_z_move_for_mon(z_users[0])
                strategy["z_move_plan"] = f"Z-Move slot: {z_users[0].get('species')} @ {zi.get('item')} uses {zi.get('z_move')} from {zi.get('base_move')}" + (f" ({zi.get('power')} BP)." if zi.get("power") else ".") + f" {zi.get('limitations') or ''}".strip()
            strategy["quality_warnings"] = q_warnings
            t["strategy"] = strategy
            t["win_conditions"] = strategy.get("win_conditions") or [strategy.get("win_condition", "")]
            t["mechanics"] = mech
            t["is_random"] = False
            t["generator_engine"] = "ou_live"
            t["provenance"] = {
                "source": "data.pkmn.cc (Smogon Ladder Usage Statistics)",
                "format": fmt,
                "generation": int(fmt_info.get("gen") or 9),
                "battles": int((bundle.get("stats") or {}).get("battles", 0) or 0),
                "isolation_notice": f"Strictly generated using {SUPPORTED_FORMATS[fmt]} data only.",
            }
    except Exception:
        import traceback
        traceback.print_exc()

    for index, item in enumerate(teams, start=1):
        item["rank"] = index

    return {
        "format": fmt,
        "label": SUPPORTED_FORMATS[fmt],
        "playstyle": playstyle,
        "playstyle_label": PLAYSTYLE_MAP[playstyle]["label"],
        "needs": wanted_needs,
        "seeds": seeds,
        "excludes": excludes,
        "instructions_parsed": parsed_instr,
        "generated_candidates": len(raw_scored),
        "rejected_illegal": rejected_count,
        "validated": bool(validate),
        "teams": teams,
    }


def get_item_flags():
    flags_path = DATA_DIR / "item-flags.json"
    if flags_path.exists():
        return load_json(flags_path)
    return {}


def check_single_set_legality(format_id, pokemon_set):
    import json as _json
    from engine.node_runner import run_node_script

    fmt = _validate_format_id(format_id)
    cleaned = _sanitize_pokemon_for_showdown(pokemon_set or {})
    cleaned["species"] = cleaned.get("species") or cleaned.get("name") or ""
    if fmt == "gen9nationaldex":
        cleaned.pop("teraType", None)
        cleaned.pop("tera", None)

    node_script = ROOT / "check-set.js"
    try:
        proc = run_node_script(node_script, _json.dumps({"format": fmt, "set": cleaned}), timeout=15, cwd=ROOT)
        if proc.stdout.strip():
            return _json.loads(proc.stdout)
        return {
            "format": fmt,
            "valid": False,
            "problems": [proc.stderr.strip() or "Set validation failed."],
            "illegal_moves": [],
            "illegal_item": False,
            "item_message": "",
        }
    except Exception as error:
        return {
            "format": fmt,
            "valid": False,
            "problems": [str(error)],
            "illegal_moves": [],
            "illegal_item": False,
            "item_message": "",
        }


def validate_custom_team(format_id, team):
    fmt = _validate_format_id(format_id)
    if not isinstance(team, list) or len(team) != 6:
        return {
            "format": fmt,
            "valid": False,
            "problems": [
                f"A team must contain exactly 6 Pokémon (found {len(team) if isinstance(team, list) else 0})."
            ],
        }
    normalized = normalize_team([_sanitize_pokemon_for_showdown(p) for p in team])
    return validate_team(normalized, fmt)


def get_pokemon_suggestions(format_id, species_name):
    """Return real Smogon competitive suggestions (EVs, IVs, items, natures, tera, abilities, moves) for a species."""
    fmt = _validate_format_id(format_id)
    bundle = _get_format_bundle(fmt)
    dex_index = _get_dex_index()
    moves_index, natures_index = _get_moves_and_natures()

    info = dex_index.get(_normalize_key(species_name))
    canonical = info["name"] if info else str(species_name or "").strip()
    stats_pokemon = bundle["stats"].get("pokemon", {})
    record = stats_pokemon.get(canonical, {})

    if not record:
        # Case-insensitive fallback lookup
        target_key = _normalize_key(canonical)
        for name, rec in stats_pokemon.items():
            if _normalize_key(name) == target_key:
                record = rec
                canonical = name
                break

    stat_labels = {"hp": "HP", "atk": "Atk", "def": "Def", "spa": "SpA", "spd": "SpD", "spe": "Spe"}

    def format_nature_desc(nature_name):
        n_info = natures_index.get(_normalize_key(nature_name), {})
        plus = n_info.get("plus")
        minus = n_info.get("minus")
        if plus and minus:
            return f"+{stat_labels.get(plus, plus)} / -{stat_labels.get(minus, minus)}"
        return "Neutral"

    # Abilities
    abilities_raw = record.get("abilities", {}) if isinstance(record.get("abilities"), dict) else {}
    dex_abilities = list(info.get("abilities", {}).values()) if info and isinstance(info.get("abilities"), dict) else []
    abilities = [
        {"name": name, "pct": round(float(val) * 100, 1)}
        for name, val in sorted(abilities_raw.items(), key=lambda x: -x[1])
    ]
    seen_ab = {a["name"] for a in abilities}
    for ab in dex_abilities:
        if ab not in seen_ab:
            abilities.append({"name": ab, "pct": 0.0})

    # Items
    items_raw = record.get("items", {}) if isinstance(record.get("items"), dict) else {}
    items = [
        {"name": name, "pct": round(float(val) * 100, 1)}
        for name, val in sorted(items_raw.items(), key=lambda x: -x[1])
        if name and name != "Nothing"
    ][:8]

    # Tera Types (disabled in National Dex OU where Tera is banned)
    tera_raw = record.get("teraTypes", {}) if (fmt != "gen9nationaldex" and isinstance(record.get("teraTypes"), dict)) else {}
    tera_types = [
        {"name": name, "pct": round(float(val) * 100, 1)}
        for name, val in sorted(tera_raw.items(), key=lambda x: -x[1])
        if name and name != "Nothing"
    ][:8]

    # EV + Nature spreads
    spreads_raw = record.get("spreads", {}) if isinstance(record.get("spreads"), dict) else {}
    spreads = []
    nature_totals = {}
    for spread_str, val in sorted(spreads_raw.items(), key=lambda x: -x[1])[:8]:
        try:
            nat, ev_str = spread_str.split(":", 1)
            vals = [int(v) for v in ev_str.split("/")]
            if len(vals) != 6:
                continue
            evs = dict(zip(STAT_KEYS, vals))
            ev_label = " / ".join(f"{evs[s]} {stat_labels[s]}" for s in STAT_KEYS if evs[s] > 0) or "No EVs"
            pct = round(float(val) * 100, 1)
            spreads.append({
                "nature": nat,
                "nature_desc": format_nature_desc(nat),
                "evs": evs,
                "label": f"{nat} · {ev_label}",
                "pct": pct,
            })
            nature_totals[nat] = nature_totals.get(nat, 0.0) + pct
        except (ValueError, AttributeError):
            continue

    natures = [
        {"name": nat, "desc": format_nature_desc(nat), "pct": round(pct, 1)}
        for nat, pct in sorted(nature_totals.items(), key=lambda x: -x[1])[:6]
    ]

    # Moves
    moves_raw = record.get("moves", {}) if isinstance(record.get("moves"), dict) else {}
    moves = []
    for mv_name, val in sorted(moves_raw.items(), key=lambda x: -x[1]):
        if not mv_name or mv_name == "Nothing":
            continue
        mv_info = moves_index.get(_normalize_key(mv_name), {})
        moves.append({
            "name": mv_name,
            "pct": round(float(val) * 100, 1),
            "type": mv_info.get("type", ""),
            "category": mv_info.get("category", "Status"),
            "basePower": mv_info.get("basePower", 0),
        })
        if len(moves) >= 14:
            break

    # Check if special attacker (suggest 0 Atk IV) or very slow (suggest 0 Spe IV)
    base_stats = info.get("baseStats", {}) if info else {}
    is_special = base_stats.get("spa", 0) > base_stats.get("atk", 0)
    is_slow = base_stats.get("spe", 100) <= 55
    iv_presets = [
        {
            "id": "max_all",
            "label": "31 All (Standard)",
            "ivs": {"hp": 31, "atk": 31, "def": 31, "spa": 31, "spd": 31, "spe": 31},
            "recommended": not is_special and not is_slow,
        },
        {
            "id": "zero_atk",
            "label": "0 Atk IV (Less Foul Play / Confusion)",
            "ivs": {"hp": 31, "atk": 0, "def": 31, "spa": 31, "spd": 31, "spe": 31},
            "recommended": is_special,
        },
        {
            "id": "zero_spe",
            "label": "0 Spe IV (Trick Room / Slow Pivot)",
            "ivs": {"hp": 31, "atk": 31, "def": 31, "spa": 31, "spd": 31, "spe": 0},
            "recommended": is_slow,
        },
    ]

    return {
        "format": fmt,
        "species": canonical,
        "sprite": _sprite_slug(canonical),
        "default_level": 100,
        "types": info.get("types", []) if info else [],
        "baseStats": base_stats,
        "has_stats": bool(record),
        "abilities": abilities,
        "items": items,
        "tera_types": tera_types,
        "spreads": spreads,
        "natures": natures,
        "iv_presets": iv_presets,
        "moves": moves,
    }


def _canonicalize_paste_for_pokepaste(paste_text):
    """Normalize species/form headers, curly quotes, gender markers, and stray whitespace so pokepast.es resolves every sprite cleanly."""
    import re
    cleaned = (
        str(paste_text or "")
        .replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u02bc", "'")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .strip()
    )
    if not cleaned:
        return ""
    try:
        dex_idx = _get_dex_index()
    except Exception:
        dex_idx = {}

    def _canon_species(sp_raw):
        s = str(sp_raw or "").strip()
        if not s:
            return s
        key = _normalize_key(s)
        hit = dex_idx.get(key)
        if hit and hit.get("name"):
            return hit["name"]
        # Strip cosmetic trailing form suffixes pokepast.es sometimes misses
        return s

    blocks = re.split(r"\n\s*\n", cleaned)
    out_blocks = []
    for block in blocks:
        lines = [ln.rstrip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        head = lines[0]
        item_part = ""
        if " @ " in head:
            head, item_part = head.split(" @ ", 1)
            item_part = f" @ {item_part.strip()}"
        gender_part = ""
        mg = re.search(r"\s+\((M|F)\)\s*$", head, re.IGNORECASE)
        if mg:
            gender_part = f" ({mg.group(1).upper()})"
            head = head[:mg.start()].strip()
        # Nickname (Species)
        mn = re.match(r"^(.+?)\s*\(([^()]+)\)\s*$", head)
        if mn:
            nick, sp = mn.group(1).strip(), _canon_species(mn.group(2))
            lines[0] = f"{nick} ({sp}){gender_part}{item_part}"
        else:
            sp = _canon_species(head)
            lines[0] = f"{sp}{gender_part}{item_part}"
        out_blocks.append("\n".join(lines))
    return "\n\n".join(out_blocks)


def export_to_pokepaste(paste, title="PokémonPilot Team", author="PokémonPilot", notes=""):
    paste_text = _canonicalize_paste_for_pokepaste(paste)
    if not paste_text:
        raise ValueError("Team paste is empty.")

    final_author = str(author or "").strip() or "PokémonPilot"
    response = requests.post(
        "https://pokepast.es/create",
        data={
            "paste": paste_text,
            "title": str(title or "PokémonPilot Team")[:100],
            "author": final_author[:60],
            "notes": str(notes or "Generated by PokémonPilot")[:500],
        },
        headers={"User-Agent": "PokemonPilot/1.0"},
        allow_redirects=False,
        timeout=15,
    )

    if response.status_code in (301, 302, 303, 307, 308) and response.headers.get("Location"):
        location = response.headers["Location"]
        if location.startswith("/"):
            location = f"https://pokepast.es{location}"
        return {"url": location, "title": title, "author": final_author, "paste": paste_text}

    if response.status_code == 200 and response.url and "pokepast.es/" in response.url:
        if not response.url.rstrip("/").endswith("/create"):
            return {"url": response.url, "title": title, "author": final_author, "paste": paste_text}

    raise RuntimeError(
        f"PokéPaste returned HTTP {response.status_code}. Please copy the Showdown paste manually."
    )


def import_from_pokepaste(url_or_id, format_id="gen9ou"):
    """Safely fetch & parse a public pokepast.es URL or paste ID (SSRF-protected)."""
    import re
    from engine.data_engine import parse_showdown_team_paste
    raw = str(url_or_id or "").strip()
    m = re.match(r"^(?:https?://(?:www\.)?pokepast\.es/)?([a-f0-9]{8,24})(?:/raw)?/?$", raw, re.IGNORECASE)
    if not m:
        raise ValueError("Enter a valid PokéPaste URL (e.g. https://pokepast.es/abc123def456) or paste ID.")
    paste_id = m.group(1)
    raw_url = f"https://pokepast.es/{paste_id}/raw"
    resp = requests.get(raw_url, headers={"User-Agent": "PokemonPilot/1.0"}, timeout=12)
    if resp.status_code != 200:
        raise ValueError(f"PokéPaste returned HTTP {resp.status_code} for ID '{paste_id}'.")
    paste_text = _canonicalize_paste_for_pokepaste(resp.text)
    team = parse_showdown_team_paste(paste_text, format_id=format_id)
    if not team:
        raise ValueError("Could not parse any valid Pokémon sets from that PokéPaste.")
    smap = _get_sprite_map()
    for p in team:
        nm = str(p.get("name") or p.get("species") or "").lower().strip()
        p["sprite"] = p.get("sprite") or smap.get(nm) or smap.get(_normalize_key(nm)) or _normalize_key(nm)
    return {
        "paste_id": paste_id,
        "url": f"https://pokepast.es/{paste_id}",
        "format": format_id,
        "author": "PokémonPilot",
        "count": len(team),
        "raw_paste": paste_text,
        "team": team,
    }
