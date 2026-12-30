"""Battle-intelligence engine for the PokemonPilot Team Generator.

Everything in this module is grounded in real Pokemon Showdown mechanics data
(``data/showdown-mechanics.json``, exported from the installed Showdown package
by ``export-mechanics.js``).  It provides:

* weather / terrain evaluation (setters, abusers, accuracy & power changes)
* move scoring and conflict detection (Hurricane in Sun, Solar Beam in Rain, ...)
* item / ability evaluation and compatibility checks
* Mega Evolution and Z-Move validation, power calculation and strategy analysis
* multi-role inference (Physical Sweeper, Wallbreaker, Pivot, ...)
* a transparent 14-criterion team scoring engine
* an actionable quality checker (WARNING + Recommendation entries)

Standard library only; all static Showdown data is cached in-process.
"""

from __future__ import annotations

import json
from pathlib import Path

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
    SPEED_CONTROL_MOVES,
    STATUS_MOVES,
)

ROOT = Path(__file__).resolve().parent.parent
MECHANICS_FILE = ROOT / "data" / "showdown-mechanics.json"
CHART_FILE = ROOT / "data" / "type-chart-gen9.json"

ALL_TYPES = [
    "Normal", "Fire", "Water", "Electric", "Grass", "Ice",
    "Fighting", "Poison", "Ground", "Flying", "Psychic", "Bug",
    "Rock", "Ghost", "Dragon", "Dark", "Steel", "Fairy",
]

WEATHER_SETTER_ABILITIES = {
    "drizzle": "rain",
    "drought": "sun",
    "sandstream": "sand",
    "snowwarning": "snow",
    "orichalcumpulse": "sun",
    "primordialsea": "rain",
    "desolateland": "sun",
}
WEATHER_SETTER_MOVES = {
    "raindance": "rain",
    "sunnyday": "sun",
    "sandstorm": "sand",
    "snowscape": "snow",
    "hail": "snow",
    "chillyreception": "snow",
}
TERRAIN_SETTER_ABILITIES = {
    "electricsurge": "electric",
    "grassysurge": "grassy",
    "psychicsurge": "psychic",
    "mistysurge": "misty",
    "hadronengine": "electric",
}
TERRAIN_SETTER_MOVES = {
    "electricterrain": "electric",
    "grassyterrain": "grassy",
    "psychicterrain": "psychic",
    "mistyterrain": "misty",
}
WEATHER_SPEED_ABILITIES = {
    "swiftswim": "rain",
    "chlorophyll": "sun",
    "sandrush": "sand",
    "slushrush": "snow",
    "surgesurfer": "electric",
}
WEATHER_ABUSERS = {
    "rain": {
        "abilities": {"Swift Swim", "Rain Dish", "Dry Skin", "Hydration", "Water Veil"},
        "moves": {"Hurricane", "Thunder", "Weather Ball", "Hydro Pump", "Wave Crash", "Liquidation", "Flip Turn", "Electro Shot", "Surf", "Scald", "Waterfall", "Aqua Jet"},
        "types": {"Water"},
    },
    "sun": {
        "abilities": {"Chlorophyll", "Solar Power", "Protosynthesis", "Leaf Guard", "Harvest", "Flower Gift", "Forecast"},
        "moves": {"Weather Ball", "Solar Beam", "Solar Blade", "Growth", "Hydro Steam", "Morning Sun", "Synthesis", "Moonlight", "Fire Blast", "Flamethrower", "Overheat", "Flare Blitz", "Heat Wave"},
        "types": {"Fire"},
    },
    "sand": {
        "abilities": {"Sand Rush", "Sand Force", "Sand Veil", "Sand Spit"},
        "moves": {"Shore Up", "Weather Ball", "Stone Edge", "Rock Slide", "Earthquake"},
        "types": {"Ground", "Rock", "Steel"},
    },
    "snow": {
        "abilities": {"Slush Rush", "Ice Body", "Snow Cloak", "Snow Warning"},
        "moves": {"Blizzard", "Aurora Veil", "Weather Ball", "Ice Beam", "Icicle Crash"},
        "types": {"Ice"},
    },
}
TERRAIN_ABUSERS = {
    "electric": {
        "abilities": {"Surge Surfer", "Quark Drive", "Hadron Engine"},
        "moves": {"Rising Voltage", "Electric Terrain", "Thunderbolt", "Discharge", "Electro Ball", "Wild Charge"},
        "types": {"Electric"},
    },
    "grassy": {
        "abilities": {"Grass Pelt", "Grassy Surge"},
        "moves": {"Grassy Glide", "Grassy Terrain", "Energy Ball", "Giga Drain", "Wood Hammer", "Drum Beating"},
        "types": {"Grass"},
    },
    "psychic": {
        "abilities": {"Psychic Surge"},
        "moves": {"Expanding Force", "Psychic Terrain", "Psychic", "Psyshock", "Future Sight"},
        "types": {"Psychic"},
    },
    "misty": {
        "abilities": {"Misty Surge"},
        "moves": {"Misty Explosion", "Misty Terrain", "Moonblast", "Dazzling Gleam", "Play Rough"},
        "types": {"Fairy"},
    },
}
TERRAIN_NAMES = {"electric": "Electric Terrain", "grassy": "Grassy Terrain", "psychic": "Psychic Terrain", "misty": "Misty Terrain"}
WEATHER_NAMES = {"rain": "Rain", "sun": "Sun", "sand": "Sandstorm", "snow": "Snow"}

Z_MOVE_NAMES = {
    "Normal": "Breakneck Blitz", "Fire": "Inferno Overdrive", "Water": "Hydro Vortex",
    "Electric": "Gigavolt Havoc", "Grass": "Bloom Doom", "Ice": "Subzero Slammer",
    "Fighting": "All-Out Pummeling", "Poison": "Acid Downpour", "Ground": "Tectonic Rage",
    "Flying": "Supersonic Skystrike", "Psychic": "Shattered Psyche", "Bug": "Savage Spin-Out",
    "Rock": "Continental Crush", "Ghost": "Never-Ending Nightmare", "Dragon": "Devastating Drake",
    "Dark": "Black Hole Eclipse", "Steel": "Corkscrew Crash", "Fairy": "Twinkle Tackle",
}

WEATHER_ROCKS = {
    "damp Rock": "rain", "heat rock": "sun", "smooth rock": "sand", "icy rock": "snow",
}
WEATHER_ROCK_NAMES = {"Damp Rock": "rain", "Heat Rock": "sun", "Smooth Rock": "sand", "Icy Rock": "snow"}

WEIGHTS = {
    "format_legality": 12,
    "synergy": 8,
    "weather": 7,
    "terrain": 4,
    "offensive_coverage": 9,
    "defensive_coverage": 9,
    "speed_control": 6,
    "role_balance": 7,
    "move_quality": 8,
    "item_suitability": 6,
    "ability_compatibility": 6,
    "mega_strategy": 5,
    "z_strategy": 4,
    "matchup": 9,
}

CRITERIA_LABELS = {
    "format_legality": "Format Legality",
    "synergy": "Teammate Synergy",
    "weather": "Weather Strategy",
    "terrain": "Terrain Strategy",
    "offensive_coverage": "Offensive Coverage",
    "defensive_coverage": "Defensive Coverage",
    "speed_control": "Speed Control",
    "role_balance": "Role Balance",
    "move_quality": "Move Quality",
    "item_suitability": "Item Suitability",
    "ability_compatibility": "Ability Compatibility",
    "mega_strategy": "Mega Strategy",
    "z_strategy": "Z-Move Strategy",
    "matchup": "Meta Matchup",
}

_DATA = None


def normalize_key(value):
    return "".join(ch.lower() for ch in str(value or "") if ch.isalnum())


def _load_data():
    global _DATA
    if _DATA is not None:
        return _DATA
    with MECHANICS_FILE.open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    with CHART_FILE.open("r", encoding="utf-8") as fh:
        chart = json.load(fh)
    moves = {normalize_key(m["name"]): m for m in raw.get("moves", []) if m.get("name")}
    moves_by_id = {m.get("id") or normalize_key(m["name"]): m for m in raw.get("moves", []) if m.get("name")}
    items = {normalize_key(i["name"]): i for i in raw.get("items", []) if i.get("name")}
    abilities = {normalize_key(a["name"]): a for a in raw.get("abilities", []) if a.get("name")}
    species = {normalize_key(s["name"]): s for s in raw.get("species", []) if s.get("name")}
    mega_stones = {}
    stone_for_forme = {}
    for it in raw.get("items", []):
        stone_map = it.get("megaStone")
        if stone_map:
            for base, forme in stone_map.items():
                mega_stones[it["name"]] = {"base": base, "forme": forme, "item": it["name"]}
                stone_for_forme[normalize_key(forme)] = it["name"]
    z_crystals = {}
    for it in raw.get("items", []):
        if it.get("zMove"):
            z_crystals[it["name"]] = it
    _DATA = {
        "raw": raw, "chart": chart, "moves": moves, "moves_by_id": moves_by_id,
        "items": items, "abilities": abilities, "species": species,
        "mega_stones": mega_stones, "stone_for_forme": stone_for_forme,
        "z_crystals": z_crystals,
    }
    return _DATA


def get_move(name):
    if not name:
        return None
    data = _load_data()
    return data["moves"].get(normalize_key(name)) or data["moves_by_id"].get(normalize_key(name))


def get_item(name):
    if not name:
        return None
    return _load_data()["items"].get(normalize_key(name))


def get_ability(name):
    if not name:
        return None
    return _load_data()["abilities"].get(normalize_key(name))


def get_species(name):
    if not name:
        return None
    data = _load_data()
    key = normalize_key(name)
    hit = data["species"].get(key)
    if hit:
        return hit
    # Try removing cosmetic suffixes / aliases
    for suffix in ("mega", "megax", "megay", "megaz"):
        if key.endswith(suffix) and key[: -len(suffix)] in data["species"]:
            return data["species"][key[: -len(suffix)]]
    return None


def type_multiplier(attacking_type, defending_types):
    chart = _load_data()["chart"]
    mult = 1.0
    for dt in defending_types or []:
        value = (chart.get(dt) or {}).get(attacking_type, 0)
        if value == 1:
            mult *= 2.0
        elif value == 2:
            mult *= 0.5
        elif value == 3:
            mult *= 0.0
    return mult


def _warn(code, message, recommendation="", severity="warning", pokemon=None):
    msg = str(message or "").strip()
    if msg and not msg.upper().startswith(("WARNING:", "ERROR:", "CRITICAL:")):
        prefix = {"warning": "WARNING: ", "error": "ERROR: ", "critical": "CRITICAL: "}.get(severity, "WARNING: ")
        msg = prefix + msg
    rec = str(recommendation or "").strip()
    if not rec:
        rec = "Review this interaction and adjust the Pokémon, move, item, or team support."
    if not rec.startswith("Recommendation:"):
        rec = "Recommendation: " + rec
    return {
        "code": code,
        "severity": severity,
        "pokemon": pokemon,
        "message": msg,
        "recommendation": rec,
        "text": (msg + (" " + rec if rec else "")).strip(),
    }


def _species_ability_names(species_data):
    if not species_data:
        return []
    abilities = species_data.get("abilities") or {}
    out = []
    if isinstance(abilities, dict):
        for key in ("0", "1", "H", "S"):
            val = abilities.get(key)
            if val and val not in out:
                out.append(val)
        if not out:
            for val in abilities.values():
                if val and val not in out:
                    out.append(val)
    return out


def _is_mega_forme(species_data, name=""):
    if not species_data:
        return False
    forme = str(species_data.get("forme") or "")
    if forme.startswith("Mega"):
        return True
    return "-Mega" in str(name or species_data.get("name") or "")


def base_species_name(name):
    sp = get_species(name)
    if sp and _is_mega_forme(sp, name):
        # Prefer the exact Showdown Mega Stone mapping (handles alternate base
        # formes such as Floette-Eternal, Meowstic-F and Zygarde-Complete).
        req = sp.get("requiredItem")
        if req:
            stone_info = _load_data()["mega_stones"].get(req)
            if stone_info and normalize_key(stone_info.get("forme")) == normalize_key(sp.get("name") or name):
                return stone_info.get("base") or sp.get("changesFrom") or sp.get("baseSpecies") or str(name).split("-Mega")[0]
        return sp.get("changesFrom") or sp.get("baseSpecies") or str(name).split("-Mega")[0]
    if "-Mega" in str(name or ""):
        return str(name).split("-Mega")[0]
    return name


def mega_stone_for_forme(forme_name):
    return _load_data()["stone_for_forme"].get(normalize_key(forme_name))


def mega_stone_info(item_name):
    return _load_data()["mega_stones"].get(item_name)


def is_z_crystal(item_name):
    return item_name in _load_data()["z_crystals"]


def effective_mon(mon):
    """Return post-Mega effective typing, stats and ability for a set."""
    sp_name = mon.get("species") or mon.get("name") or ""
    item_name = mon.get("item") or ""
    sp_data = get_species(sp_name)
    item_data = get_item(item_name)
    base_name = base_species_name(sp_name)
    base_data = get_species(base_name)
    mega_forme = None
    stone = None
    if item_data and item_data.get("megaStone") and not _is_mega_forme(sp_data, sp_name):
        for base, forme in (item_data.get("megaStone") or {}).items():
            if normalize_key(base) == normalize_key(sp_name) or normalize_key(forme) == normalize_key(sp_name):
                mega_forme = forme
                stone = item_name
                base_name = base
                base_data = get_species(base) or base_data
                break
    elif _is_mega_forme(sp_data, sp_name):
        mega_forme = sp_name
        stone = mega_stone_for_forme(sp_name)
    result = {
        "species": sp_name,
        "base_species": base_name,
        "is_mega": bool(mega_forme),
        "mega_forme": mega_forme,
        "mega_stone": stone,
        "types": (sp_data or {}).get("types") or [],
        "baseStats": (sp_data or {}).get("baseStats") or {},
        "ability": mon.get("ability") or (_species_ability_names(sp_data)[0] if _species_ability_names(sp_data) else ""),
        "pre_mega_types": (base_data or sp_data or {}).get("types") or [],
        "pre_mega_stats": (base_data or sp_data or {}).get("baseStats") or {},
        "pre_mega_ability": mon.get("ability") or "",
        "post_mega_types": (sp_data or {}).get("types") or [],
        "post_mega_stats": (sp_data or {}).get("baseStats") or {},
        "post_mega_ability": mon.get("ability") or "",
    }
    if mega_forme:
        mdata = get_species(mega_forme) or {}
        m_abilities = _species_ability_names(mdata)
        bdata = base_data or sp_data or {}
        b_abilities = _species_ability_names(bdata)
        post_ability = m_abilities[0] if m_abilities else (mon.get("ability") or "")
        mono_ability = mon.get("ability") or ""
        pre_ability = mono_ability if mono_ability and normalize_key(mono_ability) in {normalize_key(a) for a in b_abilities} else (b_abilities[0] if b_abilities else mono_ability)
        result.update({
            "types": mdata.get("types") or result["types"],
            "baseStats": mdata.get("baseStats") or result["baseStats"],
            "ability": post_ability,
            "pre_mega_types": bdata.get("types") or result["pre_mega_types"],
            "pre_mega_stats": bdata.get("baseStats") or result["pre_mega_stats"],
            "pre_mega_ability": pre_ability,
            "post_mega_types": mdata.get("types") or [],
            "post_mega_stats": mdata.get("baseStats") or {},
            "post_mega_ability": post_ability,
            "mega_abilities": m_abilities,
            "base_abilities": b_abilities,
        })
    return result


def compute_z_power(base_move):
    if not base_move or base_move.get("category") == "Status":
        return 0
    zm = base_move.get("zMove")
    if isinstance(zm, dict) and zm.get("basePower"):
        try:
            return int(zm["basePower"])
        except (TypeError, ValueError):
            pass
    bp = float(base_move.get("basePower") or 0)
    multihit = base_move.get("multihit")
    if isinstance(multihit, list):
        bp *= 3
    elif isinstance(multihit, (int, float)) and multihit:
        bp *= 3
    if not bp:
        return 100
    # Official Z-Power conversion table (matches Showdown move.zMove.basePower).
    if bp > 130:
        return 200
    if bp > 120:
        return 195
    if bp > 110:
        return 190
    if bp > 100:
        return 185
    if bp > 95:
        return 180
    if bp > 85:
        return 175
    if bp > 75:
        return 160
    if bp > 65:
        return 140
    if bp > 55:
        return 120
    return 100


def z_move_for_mon(mon):
    """Analyse held Z-Crystal compatibility and calculate the resulting Z-Move."""
    item_name = mon.get("item") or ""
    if not is_z_crystal(item_name):
        return {"is_z": False, "valid": True}
    item_data = get_item(item_name) or {}
    moves = list(mon.get("moves") or [])
    sp_name = mon.get("species") or mon.get("name") or ""
    base_sp = base_species_name(sp_name)
    z_move_specific = isinstance(item_data.get("zMove"), str) and item_data.get("zMove")
    if z_move_specific or item_data.get("zMoveFrom") or item_data.get("itemUser"):
        required = item_data.get("zMoveFrom")
        users = [normalize_key(u) for u in (item_data.get("itemUser") or [])]
        user_ok = not users or any(u in (normalize_key(sp_name), normalize_key(base_sp)) for u in users)
        z_name = z_move_specific or None
        base_move_name = required
        if not user_ok:
            return {
                "is_z": True, "valid": False, "item": item_name, "crystal": item_name,
                "z_move": z_name, "base_move": required, "power": 0,
                "purpose": f"{item_name} is a signature crystal for {', '.join(item_data.get('itemUser') or [])}.",
                "limitations": f"{sp_name} cannot use {item_name}.",
                "warning": f"{sp_name} cannot use {item_name} (signature crystal requires {', '.join(item_data.get('itemUser') or [])}).",
            }
        has_move = any(normalize_key(m) == normalize_key(required) for m in moves)
        if not has_move:
            return {
                "is_z": True, "valid": False, "item": item_name, "crystal": item_name,
                "z_move": z_name, "base_move": required, "power": 0,
                "purpose": f"{item_name} upgrades {required} into {z_name}.",
                "limitations": f"Requires the move {required}, which {sp_name} does not have.",
                "warning": f"{item_name} requires {required} to use {z_name}.",
            }
        zmove_data = get_move(z_name) or {}
        base_mv = get_move(required) or {}
        power = int(zmove_data.get("basePower") or 0)
        if power <= 1:
            power = compute_z_power(base_mv)
        return {
            "is_z": True, "valid": True, "item": item_name, "crystal": item_name,
            "z_move": z_name, "base_move": required, "power": power,
            "type": zmove_data.get("type") or base_mv.get("type") or "",
            "category": base_mv.get("category") or zmove_data.get("category") or "Status",
            "species_specific": True,
            "purpose": f"{item_name} turns {required} into the signature Z-Move {z_name} ({power} BP) once per battle.",
            "limitations": f"Single use per battle and requires {required} in the moveset; competes with a standard held item.",
            "score": 86 if power >= 160 else (78 if power else 72),
        }
    crystal_type = item_data.get("zMoveType")
    compatible = []
    for mv_name in moves:
        mv = get_move(mv_name)
        if not mv or mv.get("isZ") or mv.get("isMax"):
            continue
        if mv.get("type") == crystal_type:
            compatible.append((mv_name, mv))
    if not compatible:
        return {
            "is_z": True, "valid": False, "item": item_name, "crystal": item_name,
            "crystal_type": crystal_type, "z_move": Z_MOVE_NAMES.get(crystal_type, f"{crystal_type} Z-Move"),
            "base_move": None, "power": 0,
            "purpose": f"{item_name} upgrades a {crystal_type} move into a Z-Move.",
            "limitations": f"{sp_name} has no {crystal_type} move to power {item_name}.",
            "warning": f"{item_name} has no matching {crystal_type} move to convert.",
        }
    # Prefer the strongest damaging compatible move, else best status Z effect
    def _rank(item):
        mv_name, mv = item
        if mv.get("category") != "Status":
            return (2, compute_z_power(mv), mv.get("basePower") or 0)
        zm = mv.get("zMove") if isinstance(mv.get("zMove"), dict) else {}
        has_effect = bool(zm.get("boost") or zm.get("effect") or zm.get("heal"))
        return (1 if has_effect else 0, 0, 0)
    best_name, best_mv = max(compatible, key=_rank)
    is_status = best_mv.get("category") == "Status"
    power = compute_z_power(best_mv) if not is_status else 0
    zm = best_mv.get("zMove") if isinstance(best_mv.get("zMove"), dict) else {}
    z_name = Z_MOVE_NAMES.get(crystal_type, f"{crystal_type} Z-Move")
    effects = []
    if zm.get("boost"):
        effects.append("boosts " + ", ".join(f"{k}+{v}" for k, v in zm["boost"].items()))
    if zm.get("heal"):
        effects.append("heals user")
    if zm.get("effect"):
        effect_text = {
            "clearnegativeboost": "resets the user's negative stat changes",
            "crit2": "raises the user's critical-hit ratio",
            "heal": "restores HP / refreshes the user's team status",
            "curse": "applies the Ghost Curse effect",
            "redirect": "redirects opposing moves to the user",
            "healreplacement": "fully restores the replacement's HP",
        }.get(str(zm["effect"]), str(zm["effect"]))
        effects.append(effect_text)
    score = 66 if is_status and not effects else (50 if is_status else min(95, 55 + power * 0.18))
    return {
        "is_z": True, "valid": True, "item": item_name, "crystal": item_name,
        "crystal_type": crystal_type, "z_move": z_name,
        "base_move": best_name, "power": power,
        "type": crystal_type,
        "category": best_mv.get("category"),
        "species_specific": False,
        "effects": effects,
        "purpose": (
            f"{item_name} upgrades {best_name} into {z_name} ({power} BP, {crystal_type}) once per battle."
            if not is_status else
            f"{item_name} upgrades {best_name} into {z_name} ({', '.join(effects) or 'Z-effect'}) once per battle."
        ),
        "limitations": f"Single use per battle, requires {best_name} to stay in the moveset, and uses the held item slot instead of a passive item.",
        "score": score,
    }


def derive_context(team, playstyle="any"):
    """Analyse team weather / terrain setters and return a shared context dict."""
    ps = str(playstyle or "any").lower()
    weather_setters = []
    terrain_setters = []
    weather_sources = []
    terrain_sources = []
    for mon in team or []:
        eff = effective_mon(mon)
        sp = mon.get("species") or mon.get("name") or ""
        ab_key = normalize_key(eff.get("ability"))
        moves = [normalize_key(m) for m in (mon.get("moves") or [])]
        if ab_key in WEATHER_SETTER_ABILITIES:
            w = WEATHER_SETTER_ABILITIES[ab_key]
            weather_setters.append({"species": sp, "source": eff.get("ability"), "type": "ability", "weather": w, "form": "Mega" if eff.get("is_mega") else "base"})
            weather_sources.append({"weather": w, "species": sp, "source": eff.get("ability"), "kind": "ability"})
        for mk, w in WEATHER_SETTER_MOVES.items():
            if mk in moves:
                weather_setters.append({"species": sp, "source": get_move(mk)["name"] if get_move(mk) else mk, "type": "move", "weather": w, "form": "base"})
                weather_sources.append({"weather": w, "species": sp, "source": get_move(mk)["name"] if get_move(mk) else mk, "kind": "move"})
        if ab_key in TERRAIN_SETTER_ABILITIES:
            t = TERRAIN_SETTER_ABILITIES[ab_key]
            terrain_setters.append({"species": sp, "source": eff.get("ability"), "type": "ability", "terrain": t})
            terrain_sources.append({"terrain": t, "species": sp, "source": eff.get("ability"), "kind": "ability"})
        for mk, t in TERRAIN_SETTER_MOVES.items():
            if mk in moves:
                terrain_setters.append({"species": sp, "source": get_move(mk)["name"] if get_move(mk) else mk, "type": "move", "terrain": t})
                terrain_sources.append({"terrain": t, "species": sp, "source": get_move(mk)["name"] if get_move(mk) else mk, "kind": "move"})
    weather_types = []
    for s in weather_sources:
        if s["weather"] not in weather_types:
            weather_types.append(s["weather"])
    terrain_types = []
    for s in terrain_sources:
        if s["terrain"] not in terrain_types:
            terrain_types.append(s["terrain"])
    playstyle_weather = ps if ps in ("rain", "sun", "sand", "snow") else None
    weather = playstyle_weather or (weather_types[0] if weather_types else None)
    terrain = terrain_types[0] if terrain_types else None
    # Prefer playstyle's own setter when multiple weather types exist
    primary_setters = [s for s in weather_sources if s["weather"] == weather]
    conflicts = []
    if len(weather_types) > 1:
        conflicts.append(_warn(
            "weather_setter_conflict",
            f"Multiple conflicting weather setters on the team ({', '.join(WEATHER_NAMES.get(w, w).title() for w in weather_types)}).",
            f"Choose one weather plan (usually {WEATHER_NAMES.get(weather, weather).title()}) and remove or avoid the conflicting setter.",
            severity="warning",
        ))
    if len(terrain_types) > 1:
        conflicts.append(_warn(
            "terrain_setter_conflict",
            f"Multiple conflicting terrain setters on the team ({', '.join(t.title() for t in terrain_types)}).",
            f"Pick one terrain plan (usually {terrain.title()} Terrain) and avoid overlapping terrain setters.",
            severity="warning",
        ))
    if playstyle_weather and weather_types and playstyle_weather not in weather_types:
        conflicts.append(_warn(
            "weather_playstyle_mismatch",
            f"Playstyle is {WEATHER_NAMES.get(playstyle_weather)} but the team sets {', '.join(WEATHER_NAMES.get(w, w).title() for w in weather_types)}.",
            f"Add a {WEATHER_NAMES.get(playstyle_weather)} setter or change the planned weather.",
            severity="warning",
        ))
    return {
        "playstyle": ps,
        "playstyle_weather": playstyle_weather,
        "weather": weather,
        "weather_types": weather_types,
        "weather_setters": weather_setters,
        "weather_sources": weather_sources,
        "primary_weather_setters": primary_setters,
        "weather_conflicts": conflicts,
        "terrain": terrain,
        "terrain_types": terrain_types,
        "terrain_setters": terrain_setters,
        "terrain_sources": terrain_sources,
        "terrain_conflicts": [c for c in conflicts if "terrain" in c["code"]],
    }


def move_environment_effect(move_name, weather=None, terrain=None, mon=None):
    """Return Showdown-accurate weather/terrain modifiers for a move."""
    mv = get_move(move_name)
    key = normalize_key(move_name)
    result = {
        "accuracy": None,
        "accuracy_state": None,
        "power_mult": 1.0,
        "priority": None,
        "score_delta": 0.0,
        "notes": [],
        "warnings": [],
    }
    if not mv:
        return result
    base_acc = mv.get("accuracy")
    if base_acc is not True and base_acc not in (None, False, 0):
        result["accuracy"] = int(base_acc)
    name = mv.get("name") or move_name
    if key in ("hurricane", "thunder"):
        if weather == "rain":
            result["accuracy"] = None
            result["accuracy_state"] = "perfect"
            result["score_delta"] += 10.0
            result["notes"].append(f"{name} has perfect accuracy in Rain.")
        elif weather == "sun":
            result["accuracy"] = 50
            result["accuracy_state"] = "reduced"
            result["score_delta"] -= 28.0
            result["warnings"].append(_warn(
                f"weather_accuracy_{key}_sun",
                f"WARNING: {name} has reduced accuracy in Sun.",
                f"Replace {name} with a reliable alternative (e.g. Air Slash/Thunderbolt) or pair it with a Rain setter instead of Sun.",
                severity="warning",
            ))
        elif weather is None:
            result["score_delta"] -= 4.0
            result["notes"].append(f"{name} has only base {base_acc}% accuracy outside Rain.")
    elif key == "blizzard":
        if weather == "snow":
            result["accuracy"] = None
            result["accuracy_state"] = "perfect"
            result["score_delta"] += 10.0
            result["notes"].append("Blizzard never misses in Snow.")
        else:
            result["accuracy"] = 70
            result["accuracy_state"] = "low"
            result["score_delta"] -= 6.0
            result["warnings"].append(_warn(
                "weather_accuracy_blizzard",
                "WARNING: Blizzard has only 70% accuracy without Snow.",
                "Bring a Snow Warning/Snowscape setter or use Ice Beam/Icicle Crash for reliable accuracy.",
                severity="warning",
            ))
    elif key in ("solarbeam", "solarblade"):
        if weather == "sun":
            result["score_delta"] += 12.0
            result["notes"].append(f"{name} fires without charging in Sun.")
        elif weather in ("rain", "sand", "snow"):
            result["power_mult"] *= 0.5
            result["score_delta"] -= 26.0
            result["warnings"].append(_warn(
                "weather_solar_charge",
                f"WARNING: {name} must charge and is halved in power in {WEATHER_NAMES.get(weather, weather).title()}.",
                f"Bring a Sun setter, use Power Herb, or replace {name} with a reliable Grass attack.",
                severity="warning",
            ))
        else:
            result["score_delta"] -= 12.0
            result["warnings"].append(_warn(
                "weather_solar_charge",
                f"WARNING: {name} requires a charge turn outside Sun.",
                f"Pair {name} with a Sun setter or Power Herb, or use another Grass coverage move.",
                severity="warning",
            ))
    elif key == "weatherball":
        if weather:
            ball_type = {"rain": "Water", "sun": "Fire", "sand": "Rock", "snow": "Ice"}.get(weather, "Normal")
            result["power_mult"] *= 2.0
            result["type_override"] = ball_type
            result["score_delta"] += 12.0
            if weather in ("rain", "sun"):
                # The transformed Water/Fire Weather Ball also receives the
                # respective Rain/Sun 1.5x type boost (150 BP effective).
                result["power_mult"] *= 1.5
                result["notes"].append(
                    f"Weather Ball becomes 100 BP {ball_type}-type in {WEATHER_NAMES.get(weather, weather).title()} "
                    f"and is boosted to 150 BP by the weather."
                )
            else:
                result["notes"].append(f"Weather Ball becomes 100 BP {ball_type}-type in {WEATHER_NAMES.get(weather, weather).title()}.")
        else:
            result["score_delta"] -= 4.0
    elif key == "hydrosteam":
        if weather == "sun":
            result["power_mult"] *= 1.5
            result["score_delta"] += 12.0
            result["notes"].append("Hydro Steam is boosted 1.5x in Sun and ignores Sun's Water penalty.")
    elif key == "electroshot":
        if weather == "rain":
            result["score_delta"] += 12.0
            result["notes"].append("Electro Shot fires without charging in Rain.")
        else:
            result["score_delta"] -= 6.0
    elif key == "growth":
        if weather == "sun":
            result["score_delta"] += 10.0
            result["notes"].append("Growth raises both Attack and Sp. Atk by 2 stages in Sun.")
        else:
            result["score_delta"] -= 4.0
    elif key in ("morningsun", "synthesis", "moonlight"):
        if weather == "sun":
            result["score_delta"] += 4.0
            result["notes"].append(f"{name} restores 2/3 HP in Sun.")
        elif weather in ("rain", "sand", "snow"):
            result["score_delta"] -= 6.0
            result["notes"].append(f"{name} restores only 1/4 HP in {WEATHER_NAMES.get(weather, weather).title()}.")
    elif key == "shoreup":
        if weather == "sand":
            result["score_delta"] += 4.0
            result["notes"].append("Shore Up restores 2/3 HP in Sandstorm.")
    elif key == "auroraveil":
        if weather == "snow":
            result["score_delta"] += 16.0
            result["notes"].append("Aurora Veil is usable in Snow.")
        else:
            result["score_delta"] -= 55.0
            result["warnings"].append(_warn(
                "weather_aurora_veil",
                "WARNING: Aurora Veil fails without Snow.",
                "Add a Snow Warning/Snowscape setter or replace Aurora Veil with Reflect/Light Screen.",
                severity="error",
            ))
    # Generic weather damage modifiers (Fire/Water attack power in Sun/Rain).
    # Weather Ball is handled above because its type changes with the weather;
    # Hydro Steam ignores Sun's Water penalty and is boosted instead.
    if weather == "sun" and mv.get("category") != "Status":
        if key not in ("weatherball", "hydrosteam") and mv.get("type") == "Water":
            result["power_mult"] *= 0.5
            result["score_delta"] -= 12.0
            result["warnings"].append(_warn(
                "weather_water_sun",
                f"WARNING: {name} is halved in power in Sun.",
                f"Replace {name} with a non-Water attack or Hydro Steam, or justify the coverage slot despite Sun's Water penalty.",
                severity="warning",
            ))
        elif key != "weatherball" and mv.get("type") == "Fire":
            result["power_mult"] *= 1.5
            result["score_delta"] += 6.0
            result["notes"].append("Fire-type attacks are boosted 1.5x in Sun.")
    elif weather == "rain" and mv.get("category") != "Status":
        if key != "weatherball" and mv.get("type") == "Fire":
            result["power_mult"] *= 0.5
            result["score_delta"] -= 12.0
            result["warnings"].append(_warn(
                "weather_fire_rain",
                f"WARNING: {name} is halved in power in Rain.",
                f"Replace {name} with a Water/Electric/Flying attack better suited to Rain unless the Fire coverage is essential.",
                severity="warning",
            ))
        elif key != "weatherball" and mv.get("type") == "Water":
            result["power_mult"] *= 1.5
            result["score_delta"] += 6.0
            result["notes"].append("Water-type attacks are boosted 1.5x in Rain.")
    # Terrain interactions
    if terrain == "electric":
        if mv.get("type") == "Electric" and mv.get("category") != "Status":
            result["power_mult"] *= 1.3
            result["score_delta"] += 6.0
            result["notes"].append("Electric Terrain boosts grounded Electric moves by 1.3x.")
        if key == "risingvoltage":
            result["power_mult"] *= 2.0
            result["score_delta"] += 8.0
            result["notes"].append("Rising Voltage doubles in power against grounded targets in Electric Terrain.")
        if key == "terrainpulse":
            result["power_mult"] *= 2.0
            result["type_override"] = "Electric"
            result["score_delta"] += 8.0
            result["notes"].append("Terrain Pulse becomes 100 BP Electric-type in Electric Terrain.")
    elif terrain == "grassy":
        if mv.get("type") == "Grass" and mv.get("category") != "Status":
            result["power_mult"] *= 1.3
            result["score_delta"] += 6.0
            result["notes"].append("Grassy Terrain boosts grounded Grass moves by 1.3x.")
        if key == "grassyglide":
            result["priority"] = 1
            result["score_delta"] += 10.0
            result["notes"].append("Grassy Glide gains +1 priority in Grassy Terrain.")
        if key == "terrainpulse":
            result["power_mult"] *= 2.0
            result["type_override"] = "Grass"
            result["score_delta"] += 8.0
            result["notes"].append("Terrain Pulse becomes 100 BP Grass-type in Grassy Terrain.")
        if key in ("earthquake", "bulldoze", "magnitude"):
            result["power_mult"] *= 0.5
            result["score_delta"] -= 10.0
            result["warnings"].append(_warn(
                "terrain_grassy_quake",
                f"WARNING: {name} is halved in power in Grassy Terrain.",
                "Use High Horsepower or a non-Ground coverage move on Grassy Terrain teams.",
                severity="warning",
            ))
    elif terrain == "psychic":
        if mv.get("type") == "Psychic" and mv.get("category") != "Status":
            result["power_mult"] *= 1.3
            result["score_delta"] += 6.0
            result["notes"].append("Psychic Terrain boosts grounded Psychic moves by 1.3x.")
        if key == "expandingforce":
            result["power_mult"] *= 1.5
            result["score_delta"] += 10.0
            result["notes"].append("Expanding Force is boosted to 120 BP and hits both foes in Psychic Terrain.")
        if key == "terrainpulse":
            result["power_mult"] *= 2.0
            result["type_override"] = "Psychic"
            result["score_delta"] += 8.0
            result["notes"].append("Terrain Pulse becomes 100 BP Psychic-type in Psychic Terrain.")
    elif terrain == "misty":
        if mv.get("type") == "Dragon" and mv.get("category") != "Status":
            result["power_mult"] *= 0.5
            result["score_delta"] -= 12.0
            result["warnings"].append(_warn(
                "terrain_misty_dragon",
                f"WARNING: {name} is weakened against grounded targets in Misty Terrain.",
                "Use non-Dragon coverage or avoid stacking Misty Terrain with Dragon attackers.",
                severity="warning",
            ))
        if key == "mistyexplosion":
            result["power_mult"] *= 1.5
            result["score_delta"] += 8.0
            result["notes"].append("Misty Explosion is boosted 1.5x in Misty Terrain.")
        if key == "terrainpulse":
            result["power_mult"] *= 2.0
            result["type_override"] = "Fairy"
            result["score_delta"] += 8.0
            result["notes"].append("Terrain Pulse becomes 100 BP Fairy-type in Misty Terrain.")
    # Non-terrain move that wants a terrain
    if terrain is None:
        if key in ("risingvoltage", "grassyglide", "expandingforce", "mistyexplosion", "terrainpulse"):
            result["score_delta"] -= 5.0
            result["notes"].append(f"{name} loses its terrain bonus without the matching terrain.")
    return result


def _move_intrinsic_score(mv, mon, eff, ctx, team_moves=None, is_doubles=False):
    key = normalize_key(mv.get("name"))
    category = mv.get("category") or "Status"
    types = eff.get("types") or []
    stats = eff.get("baseStats") or {}
    ability = eff.get("ability") or ""
    ability_key = normalize_key(ability)
    item_key = normalize_key(mon.get("item") or "")
    team_moves = team_moves or []
    reasons = []
    score = 48.0
    if category == "Status":
        score = 52.0
        name = mv.get("name")
        if name in SETUP_MOVES:
            score += 14
            reasons.append("setup move to win games")
        if name in RECOVERY_MOVES:
            score += 12
            reasons.append("reliable recovery")
        if name in HAZARD_MOVES:
            score += 11 if not is_doubles else 2
            reasons.append("entry hazard support")
        if name in REMOVAL_MOVES:
            score += 11 if not is_doubles else 2
            reasons.append("hazard removal")
        if name in PIVOT_MOVES:
            score += 10
            reasons.append("pivoting momentum")
        if name in SPEED_CONTROL_MOVES:
            score += 9
            reasons.append("speed control")
        if name in SCREEN_MOVES:
            score += 8
            reasons.append("team protection")
        if name in STATUS_MOVES:
            score += 6
            reasons.append("disruption/status utility")
        if name in ("Taunt", "Encore", "Haze", "Knock Off", "Trick", "Substitute", "Leech Seed"):
            score += 5
            reasons.append("utility disruption")
        if is_doubles:
            if name in ("Protect", "Detect", "Spiky Shield", "Baneful Bunker", "Silk Trap", "King's Shield", "Burning Bulwark"):
                score += 16
                reasons.append("Doubles Protect positioning")
            if name in ("Fake Out", "Follow Me", "Rage Powder", "Helping Hand", "Wide Guard", "Quick Guard", "Coaching", "Ally Switch"):
                score += 12
                reasons.append("Doubles support")
            if name in ("Tailwind", "Trick Room", "Icy Wind", "Electroweb"):
                score += 10
                reasons.append("Doubles speed control")
    else:
        bp = float(mv.get("basePower") or 0)
        if bp <= 0:
            bp = 60.0
        score = 34.0
        score += min(24.0, (bp / 120.0) * 24.0)
        acc = mv.get("accuracy")
        if acc is True or acc in (None, False):
            score += 10
        else:
            acc_f = max(0.45, min(1.0, float(acc) / 100.0))
            score += 10 * acc_f
            if acc <= 70:
                reasons.append(f"low {acc}% accuracy")
        pp = mv.get("pp")
        if isinstance(pp, (int, float)) and pp > 0:
            if pp <= 5:
                score -= 3
                reasons.append(f"only {int(pp)} PP (limited in long games)")
            elif pp >= 20:
                score += 1
        move_type = mv.get("type")
        if move_type in types:
            score += 14
            reasons.append(f"{move_type} STAB")
        atk, spa = stats.get("atk", 70) or 70, stats.get("spa", 70) or 70
        if category == "Physical":
            if atk >= spa:
                score += 8
            else:
                score -= 14
                reasons.append("uses the lower Attack stat")
        elif category == "Special":
            if spa >= atk:
                score += 8
            else:
                score -= 14
                reasons.append("uses the lower Special Attack stat")
        pr = int(mv.get("priority") or 0)
        if pr > 0:
            score += 5 + min(4, pr)
            reasons.append("priority")
        flags = mv.get("flags") or {}
        contact = bool(flags.get("contact"))
        secondary = bool(mv.get("hasSheerForceBoost") or mv.get("secondaries"))
        if ability_key == "technician" and 0 < bp <= 60:
            score += 9
            reasons.append("Technician boosted")
        if ability_key == "sheerforce" and secondary:
            score += 8
            reasons.append("Sheer Force boosted")
        if ability_key == "toughclaws" and contact:
            score += 7
            reasons.append("Tough Claws boosted")
        if ability_key == "reckless" and (mv.get("recoil") or mv.get("struggleRecoil")):
            score += 6
            reasons.append("Reckless boosted")
        if ability_key == "ironfist" and flags.get("punch"):
            score += 7
            reasons.append("Iron Fist boosted")
        if ability_key == "strongjaw" and flags.get("bite"):
            score += 7
            reasons.append("Strong Jaw boosted")
        if ability_key == "megalauncher" and flags.get("pulse"):
            score += 7
            reasons.append("Mega Launcher boosted")
        if ability_key == "sharpness" and flags.get("slicing"):
            score += 7
            reasons.append("Sharpness boosted")
        if ability_key == "skilllink" and isinstance(mv.get("multihit"), list):
            score += 6
            reasons.append("Skill Link multi-hit")
        if ability_key in ("pixilate", "aerilate", "refrigerate", "galvanize") and move_type == "Normal":
            score += 6
            reasons.append(f"{ability} type change")
        if ability_key in ("hugepower", "purepower") and category == "Physical":
            score += 8
            reasons.append("Huge Power physical power")
        if ability_key == "guts" and mv.get("status") is None:
            pass
        if mv.get("drain"):
            score += 3
        if mv.get("recoil"):
            score -= 2
        if mv.get("selfSwitch") or mv.get("forceSwitch"):
            score += 5
            reasons.append("pivots out after damage")
        if len(mv.get("secondaries") or []) and not secondary:
            score += 1
    env = move_environment_effect(mv.get("name"), ctx.get("weather"), ctx.get("terrain"), mon)
    score += env.get("score_delta", 0.0)
    reasons.extend(env.get("notes") or [])
    # Choice lock + setup move conflict is reflected in move scoring too
    if category == "Status" and normalize_key(mv.get("name")) in {normalize_key(m) for m in SETUP_MOVES}:
        if item_key in ("choiceband", "choicespecs", "choicescarf"):
            score -= 22
            reasons.append("blocked by Choice lock")
    # Redundancy: another move already provides same type and category
    move_type = mv.get("type")
    if category != "Status":
        for other in team_moves:
            if normalize_key(other) == key:
                continue
            omv = get_move(other)
            if omv and omv.get("category") == category and omv.get("type") == move_type:
                score -= 7 if move_type not in types else 10
                reasons.append(f"shares {move_type} {category} coverage")
                break
    return max(0.0, min(100.0, score)), reasons, env


def evaluate_move(move_name, mon, ctx, team_moves=None, usage_pct=None, is_doubles=False, allow_warnings=True):
    """Score a single move for a set and collect actionable warnings."""
    mv = get_move(move_name)
    if not mv:
        return {
            "move": move_name, "score": 0.0, "reasons": ["unknown in Showdown data"],
            "warnings": [_warn("unknown_move", f"WARNING: {move_name} is not a known Pokémon Showdown move.", "Replace it with a legal move.", pokemon=mon.get("species"))],
            "environment": {},
        }
    if mv.get("isZ") or mv.get("isMax"):
        return {
            "move": move_name, "score": 5.0, "reasons": ["Z/Max move cannot be a normal moveset slot"],
            "warnings": [_warn("zmove_in_moveset", f"WARNING: {move_name} is a Z-Move, not a regular move.", "Use its base move instead.", severity="error", pokemon=mon.get("species"))],
            "environment": {},
        }
    eff = effective_mon(mon)
    intrinsic, reasons, env = _move_intrinsic_score(mv, mon, eff, ctx, team_moves=team_moves, is_doubles=is_doubles)
    usage_score = 55.0
    if usage_pct is not None:
        usage_score = max(0.0, min(100.0, float(usage_pct) * 150.0))
    score = intrinsic * 0.72 + usage_score * 0.28
    warnings = list(env.get("warnings") or []) if allow_warnings else []
    # Additional actionable move warnings
    category = mv.get("category") or "Status"
    stats = eff.get("baseStats") or {}
    if category == "Physical" and (stats.get("spa", 0) - stats.get("atk", 0)) >= 25 and mv.get("basePower"):
        w = _warn(
            "move_wrong_stat",
            f"WARNING: {mv['name']} uses {mon.get('species')}'s lower Attack stat.",
            f"Prefer a Special move or a physical set; {mon.get('species')} has {stats.get('atk')} Atk vs {stats.get('spa')} SpA.",
            severity="warning", pokemon=mon.get("species"),
        )
        if allow_warnings:
            warnings.append(w)
        score -= 8
    elif category == "Special" and (stats.get("atk", 0) - stats.get("spa", 0)) >= 25 and mv.get("basePower"):
        w = _warn(
            "move_wrong_stat",
            f"WARNING: {mv['name']} uses {mon.get('species')}'s lower Special Attack stat.",
            f"Prefer a Physical move or a physical set; {mon.get('species')} has {stats.get('atk')} Atk vs {stats.get('spa')} SpA.",
            severity="warning", pokemon=mon.get("species"),
        )
        if allow_warnings:
            warnings.append(w)
        score -= 8
    if category != "Status" and env.get("accuracy") is not None and env["accuracy"] <= 65 and not env.get("warnings"):
        if allow_warnings:
            warnings.append(_warn(
                "move_low_accuracy",
                f"WARNING: {mv['name']} has only {env['accuracy']}% accuracy.",
                "Use a higher-accuracy alternative unless the move is weather-supported.",
                severity="warning", pokemon=mon.get("species"),
            ))
        score -= 5
    if category == "Status" and normalize_key(mv.get("name")) in {normalize_key(m) for m in SETUP_MOVES}:
        if normalize_key(mon.get("item") or "") in ("choiceband", "choicespecs", "choicescarf"):
            if allow_warnings:
                warnings.append(_warn(
                    "choice_setup_conflict",
                    f"WARNING: {mon.get('species')} holds {mon.get('item')} while running the setup move {mv['name']}.",
                    f"Replace the Choice item with Life Orb/Leftovers/Heavy-Duty Boots or drop {mv['name']}.",
                    severity="warning", pokemon=mon.get("species"),
                ))
    return {
        "move": mv.get("name") or move_name,
        "score": max(0.0, min(100.0, score)),
        "reasons": reasons[:5],
        "warnings": warnings,
        "environment": env,
        "category": category,
        "type": mv.get("type"),
        "basePower": mv.get("basePower"),
        "accuracy": env.get("accuracy"),
        "power_mult": env.get("power_mult", 1.0),
        "priority": env.get("priority"),
        "type_override": env.get("type_override"),
    }


def evaluate_ability(mon, ability_name=None, ctx=None, team=None, fmt_info=None, rules=None):
    """Score ability compatibility with the mon's role, weather/terrain and item."""
    ability_name = ability_name if ability_name is not None else (mon.get("ability") or "")
    ctx = ctx or derive_context(team or [mon], (fmt_info or {}).get("playstyle", "any"))
    eff = effective_mon(dict(mon, ability=ability_name))
    ability = get_ability(ability_name)
    key = normalize_key(ability_name)
    reasons = []
    warnings = []
    score = 68.0
    rules = rules or {}
    fmt_info = fmt_info or {}
    sp = mon.get("species") or mon.get("name") or ""
    if rules.get("allowAbilities", True) is False:
        if ability_name:
            warnings.append(_warn("ability_unavailable", f"WARNING: Abilities do not exist in {fmt_info.get('name', 'this format')}.", "Remove the ability.", severity="error", pokemon=sp))
            return {"ability": ability_name, "score": 0.0, "reasons": [], "warnings": warnings}
        return {"ability": "", "score": 85.0, "reasons": ["Abilities are disabled in this generation."], "warnings": []}
    if not ability:
        if ability_name:
            warnings.append(_warn("ability_unknown", f"WARNING: {ability_name} is not a known Pokémon Showdown ability.", "Choose an ability legal for the species.", severity="error", pokemon=sp))
            return {"ability": ability_name, "score": 10.0, "reasons": [], "warnings": warnings}
        return {"ability": "", "score": 45.0, "reasons": ["No ability specified."], "warnings": []}
    # Mega forme: ability must match the Mega's ability set
    if eff.get("is_mega"):
        mega_abilities = eff.get("mega_abilities") or []
        if mega_abilities and key not in {normalize_key(a) for a in mega_abilities}:
            base_abilities = eff.get("base_abilities") or []
            if key not in {normalize_key(a) for a in base_abilities}:
                warnings.append(_warn(
                    "mega_ability_invalid",
                    f"WARNING: {ability_name} is not an ability of {sp} or its Mega form {eff.get('mega_forme')}.",
                    f"Use {mega_abilities[0]} for the Mega forme or a legal base ability.",
                    severity="error", pokemon=sp,
                ))
                score -= 45
        else:
            score += 8
            reasons.append(f"{ability_name} is the Mega-evolved ability")
    else:
        species_data = get_species(sp)
        legal_abilities = _species_ability_names(species_data)
        if legal_abilities and key not in {normalize_key(a) for a in legal_abilities}:
            # Pre-mega ability or invalid
            if not any(normalize_key(va) in {normalize_key(a) for a in legal_abilities} for va in (eff.get("base_abilities") or [])):
                warnings.append(_warn(
                    "ability_illegal",
                    f"WARNING: {ability_name} is not a legal ability for {sp}.",
                    f"Use one of: {', '.join(legal_abilities)}.",
                    severity="error", pokemon=sp,
                ))
                score -= 40
    weather = ctx.get("weather")
    playstyle_weather = ctx.get("playstyle_weather")
    terrain = ctx.get("terrain")
    # Weather setters
    if key in WEATHER_SETTER_ABILITIES:
        summon = WEATHER_SETTER_ABILITIES[key]
        if playstyle_weather and summon == playstyle_weather:
            score += 20
            reasons.append(f"summons {WEATHER_NAMES[summon]} to enable the team's weather plan")
        elif ctx.get("weather") and summon != ctx.get("weather"):
            score -= 25
            warnings.append(_warn(
                "ability_weather_conflict",
                f"WARNING: {ability_name} sets {WEATHER_NAMES[summon]} but the team plans around {WEATHER_NAMES.get(ctx.get('weather'), 'another weather').title()}.",
                f"Replace {ability_name} or rebuild the team around {WEATHER_NAMES[summon]}.",
                severity="warning", pokemon=sp,
            ))
        else:
            score += 10
            reasons.append(f"summons {WEATHER_NAMES[summon]} on switch-in")
    # Weather speed / power abilities
    if key in WEATHER_SPEED_ABILITIES:
        needed = WEATHER_SPEED_ABILITIES[key]
        if needed == "electric":
            if terrain == "electric":
                score += 18
                reasons.append("Surge Surfer doubles Speed in Electric Terrain")
            else:
                score -= 14
                warnings.append(_warn("ability_terrain_missing", "WARNING: Surge Surfer has no effect without Electric Terrain.", "Add an Electric Terrain setter or choose another ability.", pokemon=sp))
        else:
            if weather == needed:
                score += 20
                reasons.append(f"doubles Speed in {WEATHER_NAMES[needed]}")
            elif ctx.get("weather") and weather != needed:
                score -= 22
                warnings.append(_warn(
                    "ability_weather_mismatch",
                    f"WARNING: {ability_name} only works in {WEATHER_NAMES[needed]} but the team sets {WEATHER_NAMES.get(weather, weather).title()}.",
                    f"Add a {WEATHER_NAMES[needed]} setter or choose a different ability.",
                    severity="warning", pokemon=sp,
                ))
            else:
                score -= 10
                warnings.append(_warn(
                    "ability_weather_missing",
                    f"WARNING: {ability_name} has no effect without {WEATHER_NAMES[needed]}.",
                    f"Add a {WEATHER_NAMES[needed]} setter/weather move to activate {ability_name}.",
                    severity="warning", pokemon=sp,
                ))
    if key == "solarpower":
        if weather == "sun":
            score += 12
            reasons.append("1.5x Special Attack in Sun")
        elif weather:
            score -= 14
            warnings.append(_warn("ability_weather_mismatch", f"WARNING: Solar Power only works in Sun, not {WEATHER_NAMES.get(weather, weather).title()}.", "Add a Sun setter or replace the ability.", pokemon=sp))
        else:
            score -= 8
            warnings.append(_warn("ability_weather_missing", "WARNING: Solar Power has no effect without Sun.", "Add a Sun setter or choose another ability.", pokemon=sp))
    if key in ("protosynthesis", "quarkdrive"):
        boost_item = normalize_key(mon.get("item") or "") == "boosterenergy"
        if key == "protosynthesis":
            active = weather == "sun" or boost_item
            if weather == "sun":
                score += 9
                reasons.append("activated by Sun")
            elif boost_item:
                score += 7
                reasons.append("activated by Booster Energy")
            elif weather:
                score -= 8
            if playstyle_weather == "sun" and weather != "sun":
                score += 4
        else:
            active = terrain == "electric" or boost_item
            if terrain == "electric":
                score += 9
                reasons.append("activated by Electric Terrain")
            elif boost_item:
                score += 7
                reasons.append("activated by Booster Energy")
        if not active:
            if key == "protosynthesis":
                warnings.append(_warn(
                    "ability_weather_missing",
                    f"WARNING: Protosynthesis has no effect without Sun or Booster Energy on {sp}.",
                    "Add a Sun setter, give it Booster Energy, or choose another ability.",
                    severity="warning", pokemon=sp,
                ))
            else:
                warnings.append(_warn(
                    "ability_terrain_missing",
                    f"WARNING: Quark Drive has no effect without Electric Terrain or Booster Energy on {sp}.",
                    "Add an Electric Terrain setter, give it Booster Energy, or choose another ability.",
                    severity="warning", pokemon=sp,
                ))
        if not active and ctx.get("playstyle_weather") == "sun" and key == "protosynthesis":
            reasons.append("benefits from a future Sun setter")
    if key in ("drought", "drizzle", "sandstream", "snowwarning") and not ctx.get("weather"):
        pass
    # Sand immunity / synergy
    if weather == "sand":
        types = eff.get("types") or []
        if key in ("sandrush", "sandforce", "sandveil", "magicguard", "overcoat", "sandrush"):
            score += 5
        elif "Rock" in types:
            score += 8
            reasons.append("Rock-type Sp. Def 1.5x in Sandstorm and immune to sand chip")
        elif "Ground" in types or "Steel" in types:
            score += 5
            reasons.append(f"{'Ground' if 'Ground' in types else 'Steel'}-type is immune to Sandstorm chip")
        elif ability_name not in ("Magic Guard", "Overcoat", "Sand Force", "Sand Rush", "Sand Veil"):
            score -= 6
            warnings.append(_warn(
                "sand_chip_vulnerable",
                f"WARNING: {sp} takes Sandstorm chip damage and has no Rock/Ground/Steel typing or sand immunity.",
                "Add Leftovers/Heavy-Duty Boots-style recovery, a sand immunity ability, or replace the slot.",
                severity="warning", pokemon=sp,
            ))
    if weather == "snow":
        types = eff.get("types") or []
        if "Ice" in types:
            score += 8
            reasons.append("Ice-type Defense is boosted 1.5x in Snow")
        if key in ("slushrush", "icebody", "snowcloak", "magicguard", "overcoat"):
            score += 5
    if weather == "sun":
        if key in ("chlorophyll", "solarpower", "protosynthesis"):
            score += 3
        if key == "dryskin":
            score -= 4
    if weather == "rain":
        if key in ("swiftsim", "swiftswim", "raindish", "dryskin", "hydration"):
            score += 3
    if terrain and key in TERRAIN_SETTER_ABILITIES and TERRAIN_SETTER_ABILITIES[key] == terrain:
        score += 12
        reasons.append(f"sets {TERRAIN_NAMES[terrain]} on switch-in")
    if key in ("grasspelt",):
        if terrain == "grassy":
            score += 10
            reasons.append("Defense 1.5x in Grassy Terrain")
        else:
            score -= 8
    if terrain == "electric" and key in ("quarkdrive", "hadronengine", "surgesurfer"):
        score += 5
    # Generic strong / detrimental abilities
    if key in ("hugepower", "purepower", "adaptability", "sheerforce", "regenerator", "intimidate", "levitate", "magicguard", "unaware", "multiscale", "prankster", "drizzle", "drought", "sandstream", "snowwarning", "thickfat", "flashfire", "waterabsorb", "voltabsorb", "stormdrain", "lightningrod", "sapsipper", "goodasgold", "wellbakedbody", "earthEater".lower()):
        score += 5
    if key in ("truant", "slowstart", "defeatist", "klutz", "runaway", "illuminate", "honeygather", "pickup"):
        score -= 18
        reasons.append(f"{ability_name} provides little competitive value")
    # Mega / item interaction
    if eff.get("is_mega"):
        if key == normalize_key(eff.get("post_mega_ability")):
            reasons.append(f"post-Mega ability {eff.get('post_mega_ability')}")
    if normalize_key(mon.get("item") or "") == "boosterenergy" and key not in ("protosynthesis", "quarkdrive"):
        warnings.append(_warn(
            "booster_energy_no_synergy",
            f"WARNING: Booster Energy does nothing for {ability_name}.",
            "Use Booster Energy only on Protosynthesis or Quark Drive users, or switch to another item.",
            severity="warning", pokemon=sp,
        ))
        score -= 10
    return {
        "ability": ability_name,
        "score": max(0.0, min(100.0, score)),
        "reasons": reasons[:4],
        "warnings": warnings,
    }


def evaluate_item(mon, item_name=None, ctx=None, fmt_info=None, rules=None, team=None, team_items=None, allow_warnings=True):
    """Score held-item suitability including Mega Stone / Z-Crystal / weather / role logic."""
    item_name = item_name if item_name is not None else (mon.get("item") or "")
    ctx = ctx or derive_context(team or [mon], (fmt_info or {}).get("playstyle", "any"))
    fmt_info = fmt_info or {}
    rules = rules or {}
    sp = mon.get("species") or mon.get("name") or ""
    item_key = normalize_key(item_name)
    item_data = get_item(item_name)
    reasons = []
    warnings = []
    score = 66.0
    if rules.get("allowItems", True) is False:
        if item_name:
            warnings.append(_warn("item_unavailable", f"WARNING: Held items do not exist in {fmt_info.get('name', 'this format')}.", "Remove the held item.", severity="error", pokemon=sp))
            return {"item": item_name, "score": 0.0, "reasons": [], "warnings": warnings}
        return {"item": "", "score": 85.0, "reasons": ["Held items are disabled in this generation."], "warnings": []}
    if not item_name:
        return {"item": "", "score": 50.0, "reasons": ["No held item."], "warnings": []}
    if not item_data:
        warnings.append(_warn("item_unknown", f"WARNING: {item_name} is not a known Pokémon Showdown item.", "Choose a legal competitive item.", severity="error", pokemon=sp))
        return {"item": item_name, "score": 5.0, "reasons": [], "warnings": warnings}
    eff = effective_mon(mon)
    types = eff.get("types") or []
    stats = eff.get("baseStats") or {}
    moves = list(mon.get("moves") or [])
    move_keys = {normalize_key(m) for m in moves}
    ability_key = normalize_key(eff.get("ability"))
    team_items_low = {str(x).lower() for x in (team_items or []) if x}
    # Mega Stones
    stone_info = mega_stone_info(item_name)
    if stone_info:
        stone_base = stone_info["base"]
        stone_forme = stone_info["forme"]
        if not rules.get("allowMega", False) and not fmt_info.get("allowMega", False):
            warnings.append(_warn(
                "mega_not_allowed",
                f"WARNING: Mega Evolution is not allowed in {fmt_info.get('name', 'this format')}, but {sp} holds {item_name}.",
                f"Remove {item_name} and use a legal item for {fmt_info.get('name', 'this format')}.",
                severity="critical", pokemon=sp,
            ))
            return {"item": item_name, "score": 0.0, "reasons": [], "warnings": warnings}
        forme_data = get_species(stone_forme) or {}
        if forme_data.get("isNonstandard") == "Future":
            warnings.append(_warn(
                "mega_future_unobtainable",
                f"WARNING: {stone_forme} is a future/unobtainable forme and cannot be used in standard play.",
                f"Replace {item_name} with a legal item.",
                severity="error", pokemon=sp,
            ))
            score -= 45
        elif normalize_key(stone_base) != normalize_key(base_species_name(sp)):
            matching = mega_stone_for_forme_map(sp)
            correct_stones = []
            for forme in matching:
                if (get_species(forme) or {}).get("isNonstandard") == "Future":
                    continue
                stone_name = mega_stone_for_forme(forme)
                if stone_name:
                    correct_stones.append(stone_name)
            if correct_stones:
                correct_text = " or ".join(correct_stones)
                rec_text = f"Use {correct_text} instead, or remove {item_name} and give {sp} a legal item."
            else:
                rec_text = f"Remove {item_name}: {base_species_name(sp)} has no Mega Evolution; use a legal item instead."
            correct = correct_stones[0] if correct_stones else None
            warnings.append(_warn(
                "wrong_mega_stone",
                f"WARNING: Wrong Mega Stone: {sp} cannot Mega Evolve with {item_name} (it is the Mega Stone for {stone_base}).",
                rec_text,
                severity="critical", pokemon=sp,
            ))
            return {"item": item_name, "score": 0.0, "reasons": [], "warnings": warnings}
        else:
            # Check for another Mega user on the team
            other_megas = []
            for tm in team or []:
                if tm is mon:
                    continue
                tkey = normalize_key((tm.get("species") or tm.get("name") or ""))
                if tkey == normalize_key(sp) and normalize_key(tm.get("item") or "") == item_key:
                    continue
                if mega_stone_info(tm.get("item") or "") or _is_mega_forme(get_species(tm.get("species") or ""), tm.get("species") or ""):
                    other_megas.append(tm.get("species") or tm.get("name"))
            if other_megas:
                warnings.append(_warn(
                    "multiple_mega_users",
                    f"WARNING: Only one Pokémon can Mega Evolve per battle, but both {sp} and {', '.join(other_megas)} can Mega Evolve.",
                    f"Keep {item_name} on one Mega user and give the other a different item.",
                    severity="error", pokemon=sp,
                ))
                score -= 40
            else:
                score = 90
                reasons.append(f"Mega Evolves {base_species_name(sp)} into {stone_forme} for {formes_ability(stone_forme)} and {formes_stats_summary(stone_forme)}")
            if mon.get("ability") and not eff.get("is_mega"):
                pass
        return {"item": item_name, "score": max(0.0, min(100.0, score)), "reasons": reasons, "warnings": warnings, "is_mega": True}
    # Mega forme without Mega Stone
    if _is_mega_forme(get_species(sp), sp):
        stone = mega_stone_for_forme(sp)
        if not stone or item_key != normalize_key(stone):
            warnings.append(_warn(
                "mega_forme_missing_stone",
                f"ERROR: {sp} requires {stone or 'its Mega Stone'} to Mega Evolve.",
                f"Give {sp} @ {stone or 'the matching Mega Stone'} or use the base forme.",
                severity="error", pokemon=sp,
            ))
            score -= 45
    # Z-Crystals
    if is_z_crystal(item_name):
        if not rules.get("allowZ", False) and not fmt_info.get("allowZ", False):
            warnings.append(_warn(
                "z_not_allowed",
                f"WARNING: Z-Moves are not allowed in {fmt_info.get('name', 'this format')}, but {sp} holds {item_name}.",
                f"Remove {item_name} and use a legal item for {fmt_info.get('name', 'this format')}.",
                severity="critical", pokemon=sp,
            ))
            return {"item": item_name, "score": 0.0, "reasons": [], "warnings": warnings}
        zinfo = z_move_for_mon(mon)
        if not zinfo.get("valid"):
            warnings.append(_warn(
                "z_crystal_incompatible",
                f"WARNING: {zinfo.get('warning') or (str(sp) + ' cannot use ' + str(item_name))}",
                f"Give {item_name} to a compatible user with the required move, or switch {sp} to a different held item.",
                severity="error", pokemon=sp,
            ))
            score -= 48
        else:
            score = float(zinfo.get("score", 78))
            reasons.append(f"{item_name} -> {zinfo.get('z_move')}" + (f" ({zinfo.get('power')} BP from {zinfo.get('base_move')})" if zinfo.get("power") else f" via {zinfo.get('base_move')}"))
            if zinfo.get("species_specific"):
                score += 4
                reasons.append("signature Z-Crystal matched to species and move")
            if zinfo.get("base_move") and zinfo["base_move"] in moves:
                pass
            primary = ctx.get("weather") not in (None,) and zinfo.get("type") in types
            if primary:
                score += 3
            item_data = {"z_analysis": zinfo}
        return {"item": item_name, "score": max(0.0, min(100.0, score)), "reasons": reasons, "warnings": warnings, "is_z": True, "z_analysis": z_move_for_mon(mon)}
    # Booster Energy
    if item_key == "boosterenergy":
        if ability_key in ("protosynthesis", "quarkdrive"):
            score += 16
            reasons.append(f"activates {eff.get('ability')} without needing weather/terrain")
        else:
            warnings.append(_warn(
                "booster_energy_no_synergy",
                f"WARNING: Booster Energy does nothing for {sp}'s {eff.get('ability') or 'ability'}.",
                "Use Booster Energy only on Protosynthesis or Quark Drive users.",
                severity="warning", pokemon=sp,
            ))
            score -= 25
    # Choice items
    setup_moves = [m for m in moves if m in SETUP_MOVES]
    if item_key in ("choiceband", "choicespecs", "choicescarf"):
        if setup_moves and allow_warnings:
            warnings.append(_warn(
                "choice_setup_conflict",
                f"WARNING: {sp} holds {item_name} while running the setup move {setup_moves[0]}; the Choice lock prevents using it.",
                f"Replace {item_name} with Life Orb/Leftovers/Heavy-Duty Boots or remove {setup_moves[0]}.",
                severity="warning", pokemon=sp,
            ))
            score -= 20
        damaging = [get_move(m) for m in moves if get_move(m) and get_move(m).get("category") != "Status"]
        phys = sum(1 for m in damaging if m.get("category") == "Physical")
        spec = sum(1 for m in damaging if m.get("category") == "Special")
        if item_key == "choiceband":
            if spec > phys or (stats.get("spa", 0) - stats.get("atk", 0)) >= 25:
                warnings.append(_warn(
                    "choice_wrong_stat",
                    f"WARNING: Choice Band boosts Attack but {sp} is primarily a Special attacker.",
                    "Use Choice Specs or Life Orb instead.",
                    severity="warning", pokemon=sp,
                ))
                score -= 24
            else:
                score += 12
                reasons.append("1.5x Attack for physical wallbreaking")
        elif item_key == "choicespecs":
            if phys > spec or (stats.get("atk", 0) - stats.get("spa", 0)) >= 25:
                warnings.append(_warn(
                    "choice_wrong_stat",
                    f"WARNING: Choice Specs boosts Special Attack but {sp} is primarily a Physical attacker.",
                    "Use Choice Band or Life Orb instead.",
                    severity="warning", pokemon=sp,
                ))
                score -= 24
            else:
                score += 12
                reasons.append("1.5x Special Attack for special wallbreaking")
        else:
            score += 12
            reasons.append("1.5x Speed for speed control / revenge killing")
    elif item_key == "assaultvest":
        status_moves = [m for m in moves if (get_move(m) or {}).get("category") == "Status"]
        if status_moves:
            warnings.append(_warn(
                "assault_vest_status_conflict",
                f"WARNING: Assault Vest prevents {sp} from using {status_moves[0]}.",
                "Replace Assault Vest with Leftovers/Heavy-Duty Boots or remove the status move.",
                severity="warning", pokemon=sp,
            ))
            score -= 18
        else:
            score += 10
            reasons.append("1.5x Sp. Def with no status moves to lose")
    elif item_key == "lifeorb":
        score += 10
        reasons.append("1.3x damage boost with move flexibility")
    elif item_key in ("leftovers", "blacksludge"):
        if item_key == "blacksludge" and "Poison" not in types:
            warnings.append(_warn("black_sludge_non_poison", f"WARNING: Black Sludge damages non-Poison {sp}.", "Use Leftovers instead.", severity="warning", pokemon=sp))
            score -= 25
        elif item_key == "blacksludge" and "Poison" not in types:
            score -= 20
        else:
            bulky = (stats.get("hp", 70) + stats.get("def", 70) + stats.get("spd", 70)) >= 250
            has_recovery = bool(move_keys & {normalize_key(m) for m in RECOVERY_MOVES})
            score += 10 if bulky or has_recovery else 4
            reasons.append("passive 1/16 HP recovery each turn")
    elif item_key in ("heavydutyboots",):
        rock_weak = type_multiplier("Rock", types) >= 2
        pivot = bool(move_keys & {normalize_key(m) for m in PIVOT_MOVES})
        if rock_weak:
            score += 14
            reasons.append("ignores Stealth Rock (2x+ Rock weakness) and Spikes on switch-in")
        elif pivot:
            score += 8
            reasons.append("ignores entry hazards when pivoting")
        else:
            score += 3
    elif item_key in ("focusash", "focussash"):
        score += 6
        reasons.append("survives one lethal hit at full HP")
    elif item_key == "eviolite":
        if not _is_mega_forme(get_species(sp), sp):
            score += 12
            reasons.append("1.5x Def/Sp. Def for NFE Pokémon")
    elif item_key in ("rockyhelmet",):
        bulky = (stats.get("hp", 70) + stats.get("def", 70) + stats.get("spd", 70)) >= 250
        score += 8 if bulky else 3
        reasons.append("punishes contact attacks")
    elif item_key in ("sitrusberry",):
        score += 5
        reasons.append("burst healing at 50% HP")
    elif item_key in ("loadeddice",):
        if any(isinstance((get_move(m) or {}).get("multihit"), list) or (get_move(m) or {}).get("multihit") for m in moves):
            score += 12
            reasons.append("improves multi-hit move consistency")
        else:
            warnings.append(_warn("loaded_dice_no_synergy", f"WARNING: Loaded Dice does nothing for {sp} without a multi-hit move.", "Use Loaded Dice only with Scale Shot/Bullet Seed/Rock Blast etc.", severity="warning", pokemon=sp))
            score -= 15
    elif item_key in ("expertbelt",):
        score += 5
    elif item_key in ("weaknesspolicy",):
        bulky = (stats.get("hp", 70) + stats.get("def", 70) + stats.get("spd", 70)) >= 260
        score += 8 if bulky else 3
    elif item_key in ("powerherb",):
        if any(normalize_key(m) in ("solarbeam", "solarblade", "meteorbeam", "electroshot", "skullbash", "skyattack", "geomancy") for m in moves):
            score += 10
            reasons.append("skips the charge turn of a two-turn move")
        else:
            score -= 10
    # Weather rocks / terrain extender
    rock_weather = WEATHER_ROCK_NAMES.get(item_name) or WEATHER_ROCK_NAMES.get(str(item_name))
    if rock_weather:
        has_ability_setter = ability_key in WEATHER_SETTER_ABILITIES and WEATHER_SETTER_ABILITIES[ability_key] == rock_weather
        has_move_setter = any(
            WEATHER_SETTER_MOVES.get(normalize_key(m)) == rock_weather for m in moves
        )
        if has_ability_setter or has_move_setter:
            score += 16
            reasons.append(f"extends {WEATHER_NAMES[rock_weather]} to 8 turns for the team's setter")
        else:
            warnings.append(_warn(
                "weather_rock_no_synergy",
                f"WARNING: {item_name} only extends {WEATHER_NAMES[rock_weather]} and {sp} cannot set it.",
                f"Put {item_name} on your {WEATHER_NAMES[rock_weather]} setter or use a different item.",
                severity="warning", pokemon=sp,
            ))
            score -= 20
    if item_key == "terrainextender":
        if ability_key in TERRAIN_SETTER_ABILITIES or any(normalize_key(m) in TERRAIN_SETTER_MOVES for m in moves):
            score += 14
            reasons.append("extends the team's terrain to 8 turns")
        else:
            warnings.append(_warn("terrain_extender_no_synergy", f"WARNING: Terrain Extender does nothing for {sp} without a terrain-setting ability or move.", "Put Terrain Extender on your terrain setter.", severity="warning", pokemon=sp))
            score -= 20
    seed_map = {"grassyseed": "grassy", "electricseed": "electric", "psychicseed": "psychic", "mistyseed": "misty"}
    if item_key in seed_map:
        needed_t = seed_map[item_key]
        if ctx.get("terrain") == needed_t:
            score += 16
            reasons.append(f"+1 Defense from {TERRAIN_NAMES[needed_t]} seed activation")
        else:
            warnings.append(_warn("seed_no_terrain", f"WARNING: {item_name} requires {TERRAIN_NAMES[needed_t]} to activate.", f"Add a {TERRAIN_NAMES[needed_t]} setter or use another item.", severity="warning", pokemon=sp))
            score -= 15
    if item_key in ("roomservice",):
        if any(normalize_key(m) == "trickroom" for m in moves):
            score += 8
        else:
            score -= 8
    if item_key in ("throatspray",):
        if any((get_move(m) or {}).get("flags", {}).get("sound") for m in moves):
            score += 6
    if item_key in ("adrenalineorb", "redcard", "airballoon", "ejectbutton", "ejectpack", "safetygoggles", "covertcloak", "clearamulet", "mentalherb", "mirrorherb", "abilityshield", "protectivepads", "punchingglove", "muscleband", "wiseglasses", "charcoal", "mysticwater", "miracleseed", "magnet", "nevermeltice", "blackbelt", "poisonbarb", "softsand", "sharpbeak", "twistedspoon", "silverpowder", "hardstone", "spelltag", "dragonfang", "blackglasses", "metalcoat", "silkscarf", "fairyfeather", "dracoplate", "flameplate", "splashplate", "zapplate", "meadowplate", "icicleplate", "fistplate", "toxicplate", "earthplate", "skyplate", "mindplate", "insectplate", "stoneplate", "spookyplate", "dreadplate", "ironplate", "pixieplate"):
        score += 3
    # Item clause duplicate handled by legality criterion but flag lightly
    if normalize_key(item_name) in {normalize_key(x) for x in team_items_low}:
        pass
    return {
        "item": item_name,
        "score": max(0.0, min(100.0, score)),
        "reasons": reasons[:4],
        "warnings": warnings,
    }


def mega_stone_for_forme_map(species_name):
    """Return matching Mega formes for a base species."""
    out = []
    data = _load_data()
    for stone, info in data["mega_stones"].items():
        if normalize_key(info["base"]) == normalize_key(base_species_name(species_name)):
            out.append(info["forme"])
    return out


def formes_ability(forme_name):
    sp = get_species(forme_name) or {}
    names = _species_ability_names(sp)
    return names[0] if names else "a new ability"


def formes_stats_summary(forme_name):
    sp = get_species(forme_name) or {}
    stats = sp.get("baseStats") or {}
    if not stats:
        return "new base stats"
    return f"{stats.get('atk')} Atk / {stats.get('spa')} SpA / {stats.get('spe')} Spe"


def infer_roles(mon, is_doubles=False, ctx=None):
    """Return coherent multi-role tags using the requested 16-role taxonomy."""
    mvs = set(mon.get("moves") or [])
    mv_keys = {normalize_key(m) for m in mvs}
    eff = effective_mon(mon)
    stats = eff.get("baseStats") or {}
    types = eff.get("types") or []
    ability = eff.get("ability") or ""
    ability_key = normalize_key(ability)
    item = mon.get("item") or ""
    item_key = normalize_key(item)
    atk = int(stats.get("atk", 70) or 70)
    spa = int(stats.get("spa", 70) or 70)
    spe = int(stats.get("spe", 70) or 70)
    bulk = int(stats.get("hp", 70) or 70) + int(stats.get("def", 70) or 70) + int(stats.get("spd", 70) or 70)
    ctx = ctx or derive_context([mon], mon.get("playstyle", "any"))
    roles = []
    setup = mvs & SETUP_MOVES
    recovery = mvs & RECOVERY_MOVES
    hazards = mvs & HAZARD_MOVES
    removal = mvs & REMOVAL_MOVES
    pivot = mvs & PIVOT_MOVES
    priority = mvs & PRIORITY_MOVES
    status = mvs & STATUS_MOVES
    screens = mvs & SCREEN_MOVES
    has_z = is_z_crystal(item)
    is_mega = eff.get("is_mega")
    # Speed-control and weather/terrain jobs
    if mvs & SPEED_CONTROL_MOVES or item_key == "choicescarf" or ability_key in WEATHER_SPEED_ABILITIES or ability_key in ("speedboost", "surgesurfer") or is_doubles and mvs & {"Tailwind", "Trick Room", "Icy Wind", "Electroweb"}:
        roles.append("Speed Control")
    if ability_key in WEATHER_SETTER_ABILITIES or any(k in mv_keys for k in WEATHER_SETTER_MOVES):
        roles.append("Weather Setter")
    if ability_key in TERRAIN_SETTER_ABILITIES or any(k in mv_keys for k in TERRAIN_SETTER_MOVES):
        roles.append("Terrain Setter")
    weather = ctx.get("weather")
    weather_abuser = False
    if ability_key in WEATHER_SPEED_ABILITIES and WEATHER_SPEED_ABILITIES[ability_key] in ("rain", "sun", "sand", "snow"):
        # Weather speed abilities define a weather abuser even before a setter is added;
        # the quality checker warns separately when the required weather is missing.
        weather_abuser = True
    if ability_key in ("protosynthesis", "solarpower", "raindish", "dryskin", "icebody", "sandforce", "sandveil", "snowcloak", "sandspit"):
        weather_abuser = True
    for wk, wcfg in WEATHER_ABUSERS.items():
        if weather == wk and ((mvs & wcfg["moves"]) or (set(types) & wcfg["types"] and any(get_move(m) and get_move(m).get("basePower", 0) for m in mvs))):
            weather_abuser = True
    if weather_abuser:
        roles.append("Weather Abuser")
    # Offensive roles — determine attacking side from actual damaging moves when present
    damaging = []
    for mv_name in mvs:
        mv_obj = get_move(mv_name)
        if mv_obj and mv_obj.get("category") != "Status" and (mv_obj.get("basePower") or 0) > 0:
            damaging.append(mv_obj)
    phys_moves = [m for m in damaging if m.get("category") == "Physical"]
    spec_moves = [m for m in damaging if m.get("category") == "Special"]
    if phys_moves or spec_moves:
        physical_bias = len(phys_moves) > len(spec_moves)
        special_bias = len(spec_moves) >= len(phys_moves)
        if not phys_moves and spec_moves:
            physical_bias, special_bias = False, True
        elif phys_moves and not spec_moves:
            physical_bias, special_bias = True, False
    else:
        physical_bias = atk >= spa
        special_bias = spa >= atk
    if item_key == "choicespecs" and spec_moves:
        physical_bias, special_bias = False, True
    elif item_key == "choiceband" and phys_moves:
        physical_bias, special_bias = True, False
    if hazards and not is_doubles:
        roles.append("Hazard Setter")
    if removal and not is_doubles:
        roles.append("Hazard Remover")
    if pivot or ability_key == "regenerator":
        roles.append("Pivot")
    if setup:
        roles.append("Setup Sweeper")
    boosting_item = item_key in ("choiceband", "choicespecs", "lifeorb", "expertbelt")
    if (
        item_key in ("choiceband", "choicespecs")
        or (max(atk, spa) >= 120 and (setup or boosting_item))
        or max(atk, spa) >= 140
        or (has_z and max(atk, spa) >= 110)
    ):
        roles.append("Wallbreaker")
    if item_key == "choicescarf" or (priority and spe >= 55) or (priority and max(atk, spa) >= 90):
        roles.append("Revenge Killer")
    fast = spe >= 100 or item_key == "choicescarf" or ability_key in WEATHER_SPEED_ABILITIES or ability_key == "speedboost"
    if physical_bias and atk >= 95 and (fast or setup or item_key in ("choiceband", "lifeorb") or has_z) and (phys_moves or not damaging):
        roles.append("Physical Sweeper")
    if special_bias and spa >= 95 and (fast or setup or item_key in ("choicespecs", "lifeorb") or has_z) and (spec_moves or not damaging):
        roles.append("Special Sweeper")
    if max(atk, spa) >= 105 and (priority or ability_key in WEATHER_SPEED_ABILITIES or item_key == "choicescarf") and (physical_bias and atk >= 95 or special_bias and spa >= 95):
        roles.append("Cleaner")
    # Defensive roles: require genuine defensive investment/kit, not merely balanced base stats
    evs = mon.get("evs") or {}
    if not isinstance(evs, dict):
        evs = {}
    def_ev = int(evs.get("def", 0) or 0)
    spd_ev = int(evs.get("spd", 0) or 0)
    hp_ev = int(evs.get("hp", 0) or 0)
    defense = int(stats.get("def", 0) or 0)
    spdef = int(stats.get("spd", 0) or 0)
    defensive_item = item_key in ("leftovers", "blacksludge", "rockyhelmet", "eviolite", "heavydutyboots")
    recovery_kit = bool(recovery) or ability_key in ("regenerator", "poisonheal", "naturalcure", "waterabsorb", "voltabsorb", "dryskin", "magicguard", "unaware", "magicbounce", "multiscale", "intimidate")
    def_wall = (
        (defense >= 100 and bulk >= 260 and (recovery_kit or defensive_item or def_ev >= 120 or (hp_ev + def_ev) >= 250))
        or (defense >= 115 and bulk >= 320)
        or (defense >= 90 and bulk >= 290 and (def_ev >= 120 or hp_ev >= 200))
    )
    spd_wall = (
        (spdef >= 100 and bulk >= 260 and (recovery_kit or defensive_item or spd_ev >= 120 or (hp_ev + spd_ev) >= 250))
        or (spdef >= 115 and bulk >= 320)
        or (spdef >= 90 and bulk >= 290 and (spd_ev >= 120 or hp_ev >= 200))
    )
    if def_wall:
        roles.append("Defensive Wall")
    if spd_wall:
        roles.append("Special Wall")
    if recovery_kit and bulk >= 300 and not def_wall and not spd_wall:
        roles.append("Defensive Wall" if defense >= spdef else "Special Wall")
    # Support / disruption
    support_moves = {"Fake Out", "Follow Me", "Rage Powder", "Helping Hand", "Wide Guard", "Quick Guard", "Coaching", "Ally Switch", "Will-O-Wisp", "Snarl", "Parting Shot", "Encore", "Taunt", "Reflect", "Light Screen", "Aurora Veil", "Heal Bell", "Aromatherapy", "Wish", "Healing Wish", "Lunar Dance", "Tailwind", "Trick Room", "Haze"}
    if mvs & support_moves or screens or ability_key in ("intimidate", "friendguard", "healer", "aromatherapy") or (is_doubles and mvs & {"Protect", "Detect"}):
        roles.append("Support")
    if mvs & {"Taunt", "Encore", "Trick", "Switcheroo", "Knock Off"} or ability_key in ("unaware", "moldbreaker", "teravolt", "turboblaze") or (setup and max(atk, spa) >= 110):
        roles.append("Stallbreaker")
    if is_doubles:
        if mvs & {"Fake Out", "Follow Me", "Rage Powder", "Helping Hand", "Wide Guard", "Quick Guard", "Coaching"}:
            roles.append("Doubles Support")
        if mvs & {"Heat Wave", "Earthquake", "Dazzling Gleam", "Make It Rain", "Blizzard", "Rock Slide", "Hyper Voice", "Bleakwind Storm", "Astral Barrage", "Eruption", "Water Spout", "Muddy Water", "Expanding Force", "Snarl", "Icy Wind", "Electroweb", "Glacial Lance", "Precipice Blades", "Origin Pulse", "Surf", "Lava Plume", "Sandsear Storm", "Springtide Storm"}:
            roles.append("Spread Attacker")
    # De-dupe while preserving order
    return list(dict.fromkeys(roles)) or ["Flex Threat"]


def _prior_value(mapping, name):
    if not isinstance(mapping, dict) or not name:
        return 0.0
    target = normalize_key(name)
    for k, v in mapping.items():
        if normalize_key(k) == target:
            try:
                return float(v or 0)
            except (TypeError, ValueError):
                return 0.0
    return 0.0


def pick_best_item(mon, rec, ctx, rules, fmt_info, used_items=None, forced_item=None, extra_candidates=None, allow_warnings=True, block_mega=False, block_z=False):
    """Choose the best legal held item for a set and explain why."""
    used_low = {str(x).lower() for x in (used_items or []) if x}
    item_clause = bool(rules.get("itemClause"))
    if forced_item and ((block_mega and mega_stone_info(forced_item)) or (block_z and is_z_crystal(forced_item))):
        forced_item = None
    if rules.get("allowItems", True) is False:
        return "", "Held items do not exist in this generation.", {"item": "", "score": 85.0, "warnings": [], "reasons": [], "item_clause": item_clause}
    if forced_item is not None:
        ev = evaluate_item(mon, forced_item, ctx, fmt_info, rules, team=None, allow_warnings=allow_warnings)
        reason = (ev.get("reasons") or ["Format-legal competitive item selected to satisfy legality."])[0]
        return forced_item, reason, ev
    items_map = (rec or {}).get("items") or {}
    candidates = []
    for name, val in sorted(items_map.items(), key=lambda kv: -float(kv[1] or 0)):
        if not name or normalize_key(name) == "nothing":
            continue
        if item_clause and name.lower() in used_low:
            continue
        if block_mega and mega_stone_info(name):
            continue
        if block_z and is_z_crystal(name):
            continue
        candidates.append((name, float(val or 0)))
    seen = {normalize_key(n) for n, _ in candidates}
    for extra in extra_candidates or []:
        if block_mega and mega_stone_info(extra):
            continue
        if block_z and is_z_crystal(extra):
            continue
        if extra and normalize_key(extra) not in seen and not (item_clause and extra.lower() in used_low):
            data = get_item(extra)
            if data:
                candidates.append((extra, 0.02))
                seen.add(normalize_key(extra))
    # Always allow omitting an item when there is no item (gen1/2) - handled above.
    if not candidates:
        return "", "No legal held item available under current clauses.", {"item": "", "score": 40.0, "warnings": [], "reasons": []}
    best = None
    for name, usage in candidates[:9]:
        ev = evaluate_item(mon, name, ctx, fmt_info, rules, allow_warnings=allow_warnings)
        usage_score = min(100.0, usage * 145.0) if usage else 45.0
        score = ev["score"] * 0.72 + usage_score * 0.28
        if ev.get("warnings"):
            for w in ev["warnings"]:
                if w["severity"] in ("error", "critical"):
                    score -= 35
                else:
                    score -= 6
        # Format-specific legality guard for items added by the intelligence layer
        data = get_item(name) or {}
        if data.get("isNonstandard") == "Future":
            score -= 60
        if best is None or score > best[0]:
            best = (score, name, ev, usage)
    _, item_name, ev, usage = best
    if ev.get("is_mega") or ev.get("is_z"):
        reason = (ev.get("reasons") or ["Strategic item selected by the intelligence engine."])[0]
    elif ev.get("warnings"):
        reason = (ev.get("reasons") or ["Best available legal item under format clauses."])[0]
    elif ev.get("reasons"):
        reason = ev["reasons"][0]
    elif usage >= 0.05:
        reason = "High-usage competitive Smogon ladder item that fits this set."
    else:
        reason = "Best available format-legal item for this role."
    return item_name, reason, ev


def pick_best_ability(mon, rec, dex_info, ctx, rules, fmt_info, mode="auto"):
    """Choose the most coherent legal ability for a set."""
    sp = mon.get("species") or mon.get("name") or ""
    eff_pre = effective_mon(mon)
    if rules.get("allowAbilities", True) is False:
        return "", "Abilities do not exist in this generation.", {"ability": "", "score": 85.0, "warnings": [], "reasons": []}
    if eff_pre.get("is_mega"):
        mega_abilities = eff_pre.get("mega_abilities") or []
        if mega_abilities:
            chosen = mega_abilities[0]
            ev = evaluate_ability(mon, chosen, ctx, None, fmt_info, rules)
            return chosen, f"Post-Mega ability of {eff_pre.get('mega_forme')}: {chosen}.", ev
    candidates = []
    abilities_map = (rec or {}).get("abilities") or {}
    for name, val in sorted(abilities_map.items(), key=lambda kv: -float(kv[1] or 0)):
        if name:
            candidates.append((name, float(val or 0)))
    dex_abilities = _species_ability_names(get_species(sp) or dex_info)
    seen = {normalize_key(n) for n, _ in candidates}
    for name in dex_abilities:
        if name and normalize_key(name) not in seen:
            candidates.append((name, 0.05))
            seen.add(normalize_key(name))
    if not candidates:
        return "", "No ability available.", {"ability": "", "score": 40.0, "warnings": [], "reasons": []}
    best = None
    for name, usage in candidates[:6]:
        if mode == "mega" and dex_abilities:
            pass
        ev = evaluate_ability(mon, name, ctx, None, fmt_info, rules)
        usage_score = min(100.0, usage * 130.0) if usage else 45.0
        score = ev["score"] * 0.72 + usage_score * 0.28
        for w in ev.get("warnings") or []:
            score -= 30 if w["severity"] in ("error", "critical") else 6
        if best is None or score > best[0]:
            best = (score, name, ev, usage)
    _, ability_name, ev, usage = best
    reasons = ev.get("reasons") or []
    if reasons:
        reason = reasons[0]
        if usage >= 0.15:
            reason = f"{reason}; {round(usage * 100)}% ladder usage"
    elif usage >= 0.05:
        reason = "Most common competitive ability on this species."
    else:
        reason = "Best ability for this set's role."
    return ability_name, reason, ev


def select_best_moves(mon, rec, dex_info, ctx, rules, fmt_info, is_doubles=False, forced_moves=None):
    """Pick up to 4 coherent moves using Showdown mechanics + usage priors."""
    sp = mon.get("species") or mon.get("name") or ""
    moves_map = (rec or {}).get("moves") or {}
    candidates = []
    for name, val in sorted(moves_map.items(), key=lambda kv: -float(kv[1] or 0)):
        if not name or normalize_key(name) == "nothing":
            continue
        mv = get_move(name)
        if not mv or mv.get("isZ") or mv.get("isMax"):
            continue
        candidates.append((mv["name"], float(val or 0)))
    # Add move_options if supplied and missing
    for opt_list in (rec or {}).get("move_options") or []:
        if isinstance(opt_list, list):
            for mv_name in opt_list:
                mv = get_move(mv_name)
                if mv and not mv.get("isZ") and not mv.get("isMax") and normalize_key(mv["name"]) not in {normalize_key(c[0]) for c in candidates}:
                    candidates.append((mv["name"], 0.02))
    if not candidates:
        return list(forced_moves or [])[:4], {}, []
    if forced_moves:
        return list(forced_moves)[:4], {}, []
    item_key = normalize_key(mon.get("item") or "")
    zinfo = z_move_for_mon(mon)
    z_base = zinfo.get("base_move") if zinfo.get("is_z") and zinfo.get("valid") else None
    chosen = []
    evals = {}
    chosen_priors = {}
    chosen_keys = set()
    # Pre-boost guaranteed Z-move base move and doubles staples
    while len(chosen) < 4:
        best = None
        for name, usage in candidates:
            key = normalize_key(name)
            if key in chosen_keys:
                continue
            mv = get_move(name)
            usage_pct = usage
            # Dynamic team redundancy for same type/category
            tmp_mon = dict(mon)
            tmp_mon["moves"] = list(chosen) + [name]
            ev = evaluate_move(name, tmp_mon, ctx, team_moves=chosen, usage_pct=usage_pct, is_doubles=is_doubles)
            score = ev["score"]
            if z_base and normalize_key(name) == normalize_key(z_base):
                score += 22
            if mv.get("category") != "Status" and mv.get("type") in (effective_mon(mon).get("types") or []) and not any(get_move(c) and get_move(c).get("category") != "Status" and get_move(c).get("type") == mv.get("type") for c in chosen):
                score += 4
            # Encourage defensive utility when no setup/hazard/recovery yet
            if mv.get("category") == "Status" and len(chosen) >= 2:
                if any(normalize_key(c) in {normalize_key(x) for x in SETUP_MOVES} for c in chosen) and mv["name"] in SETUP_MOVES:
                    score -= 12
                if any(c in HAZARD_MOVES for c in chosen) and mv["name"] in HAZARD_MOVES:
                    score -= 8
                if any(c in RECOVERY_MOVES for c in chosen) and mv["name"] in RECOVERY_MOVES:
                    score -= 8
            # doubles staples
            if is_doubles and mv["name"] in ("Protect", "Fake Out", "Tailwind", "Trick Room", "Icy Wind", "Follow Me", "Rage Powder", "Helping Hand", "Wide Guard") and not any(c in chosen for c in ("Protect", "Fake Out", "Tailwind", "Trick Room", "Icy Wind", "Follow Me", "Rage Powder", "Helping Hand", "Wide Guard")):
                score += 8
            # don't fill all 4 slots with status moves
            if mv.get("category") == "Status" and sum(1 for c in chosen if (get_move(c) or {}).get("category") == "Status") >= 2:
                score -= 18
            if mv.get("category") != "Status" and not any((get_move(c) or {}).get("category") != "Status" for c in chosen) and len(chosen) == 3:
                score += 15
            if best is None or score > best[0]:
                best = (score, name, ev, usage)
        if best is None:
            break
        _, name, ev, usage = best
        chosen.append(name)
        chosen_keys.add(normalize_key(name))
        evals[name] = ev
        chosen_priors[name] = usage
    # Re-evaluate final chosen moves with full team context and usage prior
    output_evals = {}
    for name in chosen:
        final_ev = evaluate_move(name, dict(mon, moves=chosen), ctx, team_moves=[c for c in chosen if c != name], usage_pct=chosen_priors.get(name), is_doubles=is_doubles)
        output_evals[name] = final_ev
    # If a Z crystal is held but its required move could not be included, align crystal compatibility info
    return chosen, output_evals, []


def _move_reason_line(name, ev):
    mv = get_move(name) or {}
    reasons = ev.get("reasons") or []
    base = []
    if mv.get("category") == "Status":
        base.append("utility")
    elif mv.get("basePower"):
        base.append(f"{mv.get('type')} {mv.get('category')} {mv.get('basePower')} BP")
    if reasons:
        line = f"{name} ({'; '.join(reasons[:2])})"
    elif base:
        line = f"{name} ({'; '.join(base)})"
    else:
        line = name
    return line


def check_format_legality(team, fmt_info=None, rules=None, ctx=None, validator_problems=None):
    """Check format-level legality for Mega Evolution, Z-Moves, clauses and items."""
    fmt_info = fmt_info or {}
    rules = rules or {}
    allow_mega = bool(fmt_info.get("allowMega") or rules.get("allowMega"))
    allow_z = bool(fmt_info.get("allowZ") or rules.get("allowZ"))
    allow_items = rules.get("allowItems", True) is not False
    allow_abilities = rules.get("allowAbilities", True) is not False
    fmt_name = fmt_info.get("shortName") or fmt_info.get("name") or "this format"
    issues = []
    team = list(team or [])
    # Basic clauses
    max_size = int(rules.get("maxTeamSize") or fmt_info.get("maxTeamSize") or 6)
    if len(team) > max_size:
        issues.append(_warn("team_size", f"ERROR: Team has {len(team)} Pokémon but {fmt_name} allows at most {max_size}.", f"Remove {len(team) - max_size} Pokémon."))
    if rules.get("speciesClause"):
        seen_sp = {}
        for mon in team:
            key = normalize_key(base_species_name(mon.get("species") or mon.get("name") or ""))
            if key in seen_sp:
                issues.append(_warn("species_clause", f"WARNING: Species Clause violated: duplicate {base_species_name(mon.get('species') or '')}.", "Use six distinct species."))
                break
            seen_sp[key] = True
    if rules.get("itemClause") and allow_items:
        seen_items = {}
        for mon in team:
            it = str(mon.get("item") or "").strip()
            if not it:
                continue
            low = it.lower()
            if low in seen_items:
                issues.append(_warn("item_clause", f"WARNING: Item Clause violated: duplicate {it}.", "Give each Pokémon a different held item."))
                break
            seen_items[low] = True
    mega_users = []
    z_users = []
    for mon in team:
        sp = mon.get("species") or mon.get("name") or ""
        item = mon.get("item") or ""
        ability = mon.get("ability") or ""
        if not allow_items and item:
            issues.append(_warn("items_unavailable", f"WARNING: Held items are not available in {fmt_name} ({sp} holds {item}).", "Remove the held item.", severity="critical", pokemon=sp))
        if not allow_abilities and ability:
            issues.append(_warn("abilities_unavailable", f"WARNING: Abilities are not available in {fmt_name} ({sp} has {ability}).", "Remove the ability.", severity="critical", pokemon=sp))
        stone = mega_stone_info(item)
        sp_data = get_species(sp) or {}
        is_mega_species = _is_mega_forme(sp_data, sp)
        if stone or is_mega_species:
            mega_users.append(sp)
            if not allow_mega:
                issues.append(_warn(
                    "mega_disallowed",
                    f"CRITICAL: Mega Evolution is not allowed in {fmt_name}, but {sp} uses {item or 'a Mega forme'}.",
                    f"Remove {item or 'the Mega forme'} and use a legal set for {fmt_name}.",
                    severity="critical", pokemon=sp,
                ))
                continue
            if stone:
                target_forme = stone["forme"]
                target_data = get_species(target_forme) or {}
                if normalize_key(stone["base"]) != normalize_key(base_species_name(sp)):
                    correct = None
                    correct_stones = []
                    for forme in mega_stone_for_forme_map(sp):
                        if (get_species(forme) or {}).get("isNonstandard") == "Future":
                            continue
                        stone_name = mega_stone_for_forme(forme)
                        if stone_name:
                            correct_stones.append(stone_name)
                    correct = " or ".join(correct_stones) if correct_stones else None
                    rec_text = (
                        f"Use {correct} instead, or remove {item} and give {sp} a legal item."
                        if correct else
                        f"Remove {item}: {sp} has no Mega Evolution; use a legal item instead."
                    )
                    issues.append(_warn(
                        "wrong_mega_stone",
                        f"CRITICAL: Wrong Mega Stone: {sp} cannot Mega Evolve with {item} (that stone is for {stone['base']}).",
                        rec_text,
                        severity="critical", pokemon=sp,
                    ))
                if target_data.get("isNonstandard") == "Future":
                    issues.append(_warn(
                        "mega_future_unobtainable",
                        f"ERROR: {target_forme} is an unobtainable future Mega forme.",
                        f"Replace {item} with a legal item.",
                        severity="error", pokemon=sp,
                    ))
                eff = effective_mon(mon)
                if eff.get("is_mega") and eff.get("mega_abilities"):
                    if normalize_key(ability) not in {normalize_key(a) for a in (eff.get("mega_abilities") or []) + (eff.get("base_abilities") or [])}:
                        issues.append(_warn("mega_ability_invalid", f"ERROR: {ability} is not a legal ability for {sp} or {target_forme}.", f"Use {eff['mega_abilities'][0]} or a legal base ability.", severity="error", pokemon=sp))
            elif is_mega_species:
                required = mega_stone_for_forme(sp)
                if not required or normalize_key(item) != normalize_key(required):
                    issues.append(_warn(
                        "mega_forme_missing_stone",
                        f"ERROR: {sp} requires {required or 'its Mega Stone'} to Mega Evolve.",
                        f"Give {sp} @ {required or 'the matching Mega Stone'} or use its base forme.",
                        severity="error", pokemon=sp,
                    ))
        z_info = z_move_for_mon(mon) if is_z_crystal(item) else {"is_z": False}
        if z_info.get("is_z"):
            z_users.append(sp)
            if not allow_z:
                issues.append(_warn(
                    "z_disallowed",
                    f"CRITICAL: Z-Moves are not allowed in {fmt_name}, but {sp} holds {item}.",
                    f"Remove {item} and use a legal item for {fmt_name}.",
                    severity="critical", pokemon=sp,
                ))
            elif not z_info.get("valid"):
                issues.append(_warn(
                    "z_crystal_incompatible",
                    f"ERROR: {z_info.get('warning') or (sp + ' cannot use ' + item)}",
                    f"Give {item} to a compatible user with the required move or use a different item on {sp}.",
                    severity="error", pokemon=sp,
                ))
    if len(mega_users) > 1:
        issues.append(_warn(
            "multiple_mega_users",
            f"ERROR: Only one Pokémon can Mega Evolve per battle, but {len(mega_users)} Pokémon ({', '.join(mega_users)}) hold Mega Stones/can Mega Evolve.",
            f"Keep a Mega Stone on only one of {', '.join(mega_users)} and give the others different items.",
            severity="error",
        ))
    if validator_problems:
        for prob in validator_problems:
            issues.append(_warn(
                "showdown_validator",
                f"CRITICAL: Pokémon Showdown legality: {prob}",
                "Adjust the set so Pokémon Showdown's TeamValidator accepts the team.",
                severity="critical",
            ))
    if not issues:
        score = 100.0
    else:
        score = 100.0
        for w in issues:
            sev = w.get("severity")
            if sev == "critical":
                score = 0.0
                break
            score -= 40 if w.get("code") in ("wrong_mega_stone", "mega_disallowed", "z_disallowed", "multiple_mega_users", "showdown_validator", "mega_forme_missing_stone", "z_crystal_incompatible", "mega_future_unobtainable") else (20 if sev == "error" else 8)
        score = max(0.0, score)
    return score, issues


def _dedupe_warnings(warnings):
    seen = set()
    out = []
    team_level_codes = {
        "multiple_mega_users", "item_clause", "species_clause",
        "weather_setter_conflict", "terrain_setter_conflict",
        "missing_weather_setter", "missing_hazards", "missing_hazard_removal",
        "missing_speed_control", "missing_win_condition", "shared_weakness",
        "stealth_rock_weakness", "unchecked_meta_threats",
    }
    for w in warnings:
        code = w.get("code")
        key = (code,) if code in team_level_codes else (code, w.get("pokemon"), w.get("message"))
        if key in seen:
            continue
        seen.add(key)
        out.append(w)
    order = {"critical": 0, "error": 1, "warning": 2}
    out.sort(key=lambda w: (order.get(w.get("severity"), 3), str(w.get("pokemon") or ""), w.get("message") or ""))
    return out


def _evaluate_team_components(team, fmt_info, rules, ctx, is_doubles=False):
    """Evaluate moves, abilities and items once per member; return evals and warnings."""
    warnings = []
    mon_evals = []
    all_moves = []
    team_members = list(team or [])
    for mon in team_members:
        sp = mon.get("species") or mon.get("name") or ""
        moves = [m for m in (mon.get("moves") or []) if m]
        all_moves.extend(moves)
        move_evals = {}
        for mv_name in moves:
            ev = evaluate_move(mv_name, mon, ctx, team_moves=[m for m in moves if m != mv_name], usage_pct=None, is_doubles=is_doubles)
            move_evals[mv_name] = ev
            warnings.extend(ev.get("warnings") or [])
        # Redundant move analysis: two damaging moves of same type (count)
        dmg_by_type = {}
        for mv_name in moves:
            mv = get_move(mv_name)
            if mv and mv.get("category") != "Status":
                dmg_by_type.setdefault(mv.get("type"), []).append(mv_name)
        redundancies = {t: ms for t, ms in dmg_by_type.items() if len(ms) > 1}
        for t, ms in redundancies.items():
            if len(ms) >= 2:
                warnings.append(_warn(
                    "redundant_moves",
                    f"WARNING: {sp} has redundant {t} attacks ({', '.join(ms)}).",
                    f"Replace one of {', '.join(ms)} with a different coverage type so more matchups are covered.",
                    severity="warning", pokemon=sp,
                ))
                for nm in ms:
                    if nm in move_evals:
                        move_evals[nm]["redundant"] = True
        # No STAB damaging move
        eff = effective_mon(mon)
        has_stab_damage = any(
            get_move(mv) and get_move(mv).get("category") != "Status" and get_move(mv).get("type") in (eff.get("types") or [])
            for mv in moves
        )
        if moves and not has_stab_damage:
            warnings.append(_warn(
                "no_stab_move",
                f"WARNING: {sp} has no same-type attacking move for its {'/'.join(eff.get('types') or []) or 'typing'}.",
                f"Add a STAB attack such as a {('/'.join(eff.get('types') or []) or 'same-type')} move instead of weaker coverage.",
                severity="warning", pokemon=sp,
            ))
        ability_ev = evaluate_ability(mon, mon.get("ability"), ctx, team_members, fmt_info, rules)
        warnings.extend(ability_ev.get("warnings") or [])
        item_ev = evaluate_item(mon, mon.get("item"), ctx, fmt_info, rules, team=team_members, team_items=[m.get("item") for m in team_members], allow_warnings=True)
        warnings.extend(item_ev.get("warnings") or [])
        mon_evals.append({
            "species": sp, "mon": mon, "eff": eff, "moves": moves,
            "move_evals": move_evals, "ability_eval": ability_ev, "item_eval": item_ev,
            "redundancies": redundancies, "has_stab_damage": has_stab_damage,
        })
    return mon_evals, warnings


def check_team_quality(team, fmt_info=None, rules=None, stats_pokemon=None, playstyle="any", ctx=None, validator_problems=None, meta_threats=None, is_doubles=None):
    """Return actionable quality warnings with recommendations for a whole team."""
    fmt_info = fmt_info or {}
    rules = rules or {}
    team = list(team or [])
    if is_doubles is None:
        is_doubles = (fmt_info.get("gameType") == "doubles")
    ctx = ctx or derive_context(team, playstyle)
    warnings = []
    legality_score, legal_issues = check_format_legality(team, fmt_info, rules, ctx, validator_problems=validator_problems)
    warnings.extend(legal_issues)
    warnings.extend(ctx.get("weather_conflicts") or [])
    warnings.extend(ctx.get("terrain_conflicts") or [])
    mon_evals, comp_warnings = _evaluate_team_components(team, fmt_info, rules, ctx, is_doubles=is_doubles)
    warnings.extend(comp_warnings)
    all_moves = {m for mon in team for m in (mon.get("moves") or []) if m}
    all_mv_keys = {normalize_key(m) for m in all_moves}
    all_roles = []
    for me in mon_evals:
        all_roles.extend(infer_roles(me["mon"], is_doubles=is_doubles, ctx=ctx))
    role_set = set(all_roles)
    weather = ctx.get("weather")
    # Weather / terrain plan warnings
    if ctx.get("playstyle_weather"):
        if not any(s["weather"] == ctx["playstyle_weather"] for s in ctx.get("weather_sources") or []):
            warnings.append(_warn(
                "missing_weather_setter",
                f"WARNING: {WEATHER_NAMES[ctx['playstyle_weather']]} playstyle requested but no {WEATHER_NAMES[ctx['playstyle_weather']]} setter is on the team.",
                f"Add Drizzle/Swift Swim" if ctx["playstyle_weather"] == "rain" else f"Add a {WEATHER_NAMES[ctx['playstyle_weather']]} ability user or {WEATHER_NAMES[ctx['playstyle_weather']]} move setter.",
                severity="warning",
            ))
        elif len(ctx.get("weather_types") or []) > 1:
            pass
    if weather and not any(s["weather"] == weather for s in ctx.get("weather_sources") or []):
        warnings.append(_warn("missing_weather_setter", f"WARNING: Team relies on {WEATHER_NAMES[weather]} effects without a {WEATHER_NAMES[weather]} setter.", f"Add a Pokémon with a {WEATHER_NAMES[weather]} ability or weather move.", severity="warning"))
    if ctx.get("terrain") and len(ctx.get("terrain_types") or []) == 1:
        pass
    terrain = ctx.get("terrain")
    for me in mon_evals:
        sp = me["species"]
        eff = me["eff"]
        ability_key = normalize_key(eff.get("ability"))
        # Weather abusers without weather
        if ability_key in WEATHER_SPEED_ABILITIES:
            needed = WEATHER_SPEED_ABILITIES[ability_key]
            if needed != "electric" and weather != needed and not (ctx.get("playstyle_weather") == needed):
                pass  # already reported by evaluate_ability with recommendation
        # Weather rock item on non-setter etc already covered by item eval
        # Weather-based moves needing a supporting setter are covered in evaluate_move.
    # Team structure warnings (only for constructed 6v6-ish teams)
    team_size = len(team)
    if team_size >= 4 and not is_doubles:
        if not (all_moves & HAZARD_MOVES):
            warnings.append(_warn("missing_hazards", "WARNING: Team has no entry hazard setter.", "Add Stealth Rock (or Spikes) on a bulky/pivot Pokémon to pressure switches.", severity="warning"))
        if not (all_moves & REMOVAL_MOVES):
            rock_weak = [m.get("species") or m.get("name") for m in team if get_multiplier_local("Rock", effective_mon(m).get("types")) >= 2]
            if rock_weak:
                warnings.append(_warn("missing_hazard_removal", f"WARNING: Team has no hazard removal while {', '.join(rock_weak[:3])} {'is' if len(rock_weak) == 1 else 'are'} weak to Stealth Rock.", "Add Rapid Spin/Defog/Mortal Spin or give hazard-weak members Heavy-Duty Boots.", severity="warning"))
    if team_size >= 4:
        has_speed = bool(all_moves & SPEED_CONTROL_MOVES) or bool(all_moves & PRIORITY_MOVES) or any(
            normalize_key(m.get("item") or "") == "choicescarf" or normalize_key(m.get("ability") or "") in WEATHER_SPEED_ABILITIES or infer_roles(m, is_doubles, ctx).count("Speed Control")
            for m in team
        )
        if not has_speed:
            warnings.append(_warn("missing_speed_control", "WARNING: Team lacks speed control (no Choice Scarf, priority, weather speed ability, or Tailwind/Thunder Wave).", "Add one fast Choice Scarf/priority user or a speed-control move so faster threats cannot sweep freely.", severity="warning"))
        if not (all_moves & SETUP_MOVES) and not (all_moves & PRIORITY_MOVES) and not any(normalize_key(m.get("item") or "") == "choicescarf" for m in team):
            warnings.append(_warn("missing_win_condition", "WARNING: Team has no clear setup sweeper or priority/Scarf cleaner as a win condition.", "Add Swords Dance/Nasty Plot/Calm Mind/Dragon Dance or a strong priority/Choice Scarf cleaner.", severity="warning"))
        if not is_doubles and "Hazard Setter" in role_set and "Hazard Remover" not in role_set:
            pass
    # Shared weakness / Stealth Rock warnings
    weak_counts = {}
    for atk_t in ALL_TYPES:
        weak = [m.get("species") or m.get("name") for m in team if get_multiplier_local(atk_t, effective_mon(m).get("types")) >= 2]
        resist = [m.get("species") or m.get("name") for m in team if get_multiplier_local(atk_t, effective_mon(m).get("types")) <= 0.5]
        weak_counts[atk_t] = (weak, resist)
        if len(weak) >= 3 and len(resist) == 0:
            warnings.append(_warn(
                "shared_weakness",
                f"WARNING: {len(weak)} teammates ({', '.join(weak[:4])}) are weak to {atk_t} with no resistance on the team.",
                f"Add a {atk_t}-resistant Pokémon or Tera/ability counterplay, or replace one of {', '.join(weak[:2])}.",
                severity="warning",
            ))
        elif len(weak) >= 4 and len(resist) <= 1:
            warnings.append(_warn(
                "shared_weakness",
                f"WARNING: {len(weak)} teammates share a {atk_t} weakness.",
                f"Strengthen the {atk_t} matchup with a resist/immunity or coverage move.",
                severity="warning",
            ))
    rock_weak = weak_counts.get("Rock", ([], []))[0]
    if len(rock_weak) >= 2 and not (all_moves & REMOVAL_MOVES) and not any(normalize_key(m.get("item") or "") == "heavydutyboots" for m in team):
        warnings.append(_warn(
            "stealth_rock_weakness",
            f"WARNING: {len(rock_weak)} teammates ({', '.join(rock_weak[:4])}) are weak to Stealth Rock with no removal or Heavy-Duty Boots.",
            "Add hazard removal or Heavy-Duty Boots on the Rock-weak members to avoid losing to entry hazards.",
            severity="warning",
        ))
    # Item clause duplicates (extra guard if check_format_legality skipped certain cases)
    if rules.get("itemClause"):
        seen = {}
        for mon in team:
            it = (mon.get("item") or "").strip().lower()
            if it and it in seen:
                warnings.append(_warn("item_clause", f"WARNING: Item Clause violated: duplicate {mon.get('item')}.", "Give each Pokémon a unique held item.", severity="warning"))
                break
            if it:
                seen[it] = True
    # Meta threat warning
    if meta_threats:
        threat_names = []
        for t in meta_threats[:15]:
            if isinstance(t, dict):
                nm = t.get("species") or t.get("name")
            elif isinstance(t, (tuple, list)):
                nm = t[0]
            else:
                nm = t
            if nm:
                threat_names.append(nm)
        uncovered = []
        for tsp in threat_names:
            t_data = get_species(tsp) or {}
            t_types = t_data.get("types") or []
            if not t_types:
                continue
            checked = False
            for mon in team:
                eff = effective_mon(mon)
                if any(get_multiplier_local(tt, eff.get("types")) <= 0.5 for tt in t_types):
                    checked = True
                    break
                for mv_name in mon.get("moves") or []:
                    mv = get_move(mv_name)
                    if mv and mv.get("category") != "Status" and any(get_multiplier_local(mv.get("type"), t_types) >= 2 for _ in [0]):
                        checked = True
                        break
                if checked:
                    break
            if not checked:
                uncovered.append(tsp)
        if uncovered:
            warnings.append(_warn(
                "unchecked_meta_threats",
                f"WARNING: Top meta threats with no clear offensive or defensive answer: {', '.join(uncovered[:4])}.",
                f"Add a check/counter (resistance or super-effective coverage) for {uncovered[0]}.",
                severity="warning",
            ))
    return _dedupe_warnings(warnings)


def get_multiplier_local(attacking_type, defending_types):
    return type_multiplier(attacking_type, defending_types or [])


def score_team_intelligence(
    team,
    stats_pokemon=None,
    chart=None,
    playstyle="any",
    needs=None,
    is_doubles=False,
    fmt_info=None,
    rules=None,
    validator_problems=None,
    meta_threats=None,
    ctx=None,
):
    """Transparent 14-criterion team score with hard legality/synergy caps."""
    fmt_info = fmt_info or {}
    rules = rules or {}
    team = list(team or [])
    if not team:
        empty = {k: 0 for k in WEIGHTS}
        return {
            "combined": {"score": 0}, "defensive": {"score": 0}, "offensive": {"score": 0},
            "speed": 0, "synergy": 0, "roles": 0, "overall": 0, "playstyle_fit": 0,
            "weights": dict(WEIGHTS), "criteria": {k: {"label": CRITERIA_LABELS[k], "weight": WEIGHTS[k], "score": 0, "weighted": 0, "reason": "Empty team."} for k in WEIGHTS},
            "quality_warnings": [], "hard_penalties": [], "legality_issues": [],
        }
    ctx = ctx or derive_context(team, playstyle)
    stats_pokemon = stats_pokemon or {}
    warnings = check_team_quality(team, fmt_info, rules, stats_pokemon=stats_pokemon, playstyle=playstyle, ctx=ctx, validator_problems=validator_problems, meta_threats=meta_threats, is_doubles=is_doubles)
    mon_evals, _ = _evaluate_team_components(team, fmt_info, rules, ctx, is_doubles=is_doubles)
    criteria = {}
    # 1. Format legality
    legality_score, legal_issues = check_format_legality(team, fmt_info, rules, ctx, validator_problems=validator_problems)
    criteria["format_legality"] = {
        "score": round(legality_score, 1),
        "reason": "All format rules satisfied (Mega/Z/clauses/legality)." if legality_score >= 100 else "; ".join(w["message"] for w in legal_issues[:3]) or "Legality conflicts detected.",
    }
    # 2. Synergy (Smogon teammate data + weather/terrain cores)
    pair_sum = 0.0
    pairs = 0
    for i in range(len(team)):
        sp_i = team[i].get("species") or team[i].get("name") or ""
        tm_map = (stats_pokemon.get(sp_i) or {}).get("teammates") or {}
        for j in range(i + 1, len(team)):
            sp_j = team[j].get("species") or team[j].get("name") or ""
            w = float(tm_map.get(sp_j, 0) or 0)
            pair_sum += min(1.0, w * 4.5)
            pairs += 1
    syn_score = min(100.0, (pair_sum / max(1, pairs)) * 115 + 25) if pairs else 55.0
    weather_plan_weather = ctx.get("playstyle_weather") or ctx.get("weather")
    if weather_plan_weather:
        has_setter = any(s["weather"] == weather_plan_weather for s in ctx.get("weather_sources") or [])
        abusers = sum(1 for me in mon_evals if "Weather Abuser" in infer_roles(me["mon"], is_doubles, ctx) or "Weather Setter" in infer_roles(me["mon"], is_doubles, ctx))
        if has_setter:
            syn_score += min(10, abusers * 3)
        else:
            syn_score -= 12
    if len(ctx.get("weather_types") or []) > 1:
        syn_score -= 10
    if ctx.get("terrain"):
        t_users = sum(1 for me in mon_evals if normalize_key(me["eff"].get("ability")) in TERRAIN_ABUSERS.get(ctx["terrain"], {}).get("abilities", set()) or bool(set(me["moves"]) & TERRAIN_ABUSERS.get(ctx["terrain"], {}).get("moves", set())))
        if t_users:
            syn_score += min(6, t_users * 2)
    syn_score = max(10.0, min(100.0, syn_score))
    criteria["synergy"] = {"score": round(syn_score, 1), "reason": "Real Smogon teammate co-occurrence plus weather/terrain core pairing." if pairs else "Type-chart synergy (no ladder teammate data available)."}
    # 3. Weather strategy
    w_score = 72.0
    w_reasons = []
    play_weather = ctx.get("playstyle_weather")
    weather_types = ctx.get("weather_types") or []
    weather_setters = ctx.get("weather_sources") or []
    if play_weather:
        has_setter = any(s["weather"] == play_weather for s in weather_setters)
        abusers = sum(1 for me in mon_evals if "Weather Abuser" in infer_roles(me["mon"], is_doubles, ctx))
        w_score = 45.0 if has_setter else 12.0
        w_score += min(42.0, abusers * 11.0)
        if len(weather_types) > 1:
            w_score -= 18
        w_reasons.append(f"{WEATHER_NAMES[play_weather]} plan with {'setter' if has_setter else 'no setter'} and {abusers} abuser(s).")
    elif weather_types:
        abusers = sum(1 for me in mon_evals if "Weather Abuser" in infer_roles(me["mon"], is_doubles, ctx))
        w_score = 78.0 + min(14.0, abusers * 4.0)
        if len(weather_types) > 1:
            w_score -= 16
            w_reasons.append("Multiple conflicting weather setters.")
        else:
            w_reasons.append(f"{WEATHER_NAMES.get(weather_types[0], weather_types[0]).title()} setter with {abusers} abuser(s) and {len(weather_setters)} source(s).")
        # Anti-synergy abilities/moves
        bad_abusers = 0
        for me in mon_evals:
            ak = normalize_key(me["eff"].get("ability"))
            if ak in WEATHER_SPEED_ABILITIES and WEATHER_SPEED_ABILITIES[ak] != weather_types[0]:
                bad_abusers += 1
        w_score -= min(24.0, bad_abusers * 10.0)
        if bad_abusers:
            w_reasons.append(f"{bad_abusers} ability(ies) do not benefit from the team's weather.")
    else:
        no_weather_warn = sum(1 for w in warnings if w.get("code") in ("ability_weather_missing", "weather_solar_charge", "weather_aurora_veil", "weather_accuracy_blizzard"))
        w_score -= min(20.0, no_weather_warn * 5.0)
        w_reasons.append("No weather plan; neutral baseline adjusted for unsupported weather moves/abilities.")
    w_score = max(0.0, min(100.0, w_score))
    criteria["weather"] = {"score": round(w_score, 1), "reason": " ".join(w_reasons).strip() or "No dedicated weather plan."}
    # 4. Terrain strategy
    terrain = ctx.get("terrain")
    terrain_types = ctx.get("terrain_types") or []
    t_score = 70.0
    if terrain:
        abusers = 0
        for me in mon_evals:
            ab = TERRAIN_ABUSERS.get(terrain, {})
            if normalize_key(me["eff"].get("ability")) in {normalize_key(a) for a in ab.get("abilities", set())} or bool(set(me["moves"]) & ab.get("moves", set())):
                abusers += 1
        t_score = 78.0 + min(18.0, abusers * 5.0)
        if len(terrain_types) > 1:
            t_score -= 18
        reason = f"{TERRAIN_NAMES[terrain]} setter with {abusers} terrain beneficiary(ies)."
    else:
        unsupported = sum(1 for w in warnings if str(w.get("code", "")).startswith("terrain_"))
        t_score -= min(20.0, unsupported * 5.0)
        reason = "No terrain plan; small adjustment for unsupported terrain moves/abilities."
    criteria["terrain"] = {"score": round(max(0.0, min(100.0, t_score)), 1), "reason": reason}
    # 5. Offensive coverage
    move_types = set()
    for mon in team:
        eff = effective_mon(mon)
        for mv_name in mon.get("moves") or []:
            mv = get_move(mv_name)
            if mv and mv.get("category") != "Status":
                move_types.add(mv.get("type"))
                if mv.get("type") in (eff.get("types") or []):
                    move_types.add(mv.get("type"))
    off_hits = sum(1 for dt in ALL_TYPES if any(type_multiplier(mt, [dt]) >= 2.0 for mt in move_types if mt))
    off_score = max(10.0, min(100.0, (off_hits / 18.0) * 95.0 + 5.0))
    criteria["offensive_coverage"] = {"score": round(off_score, 1), "reason": f"Team's damaging move types hit {off_hits}/18 defending types super-effectively."}
    # 6. Defensive coverage
    weak_counts = {}
    covered_types = 0
    for atk_t in ALL_TYPES:
        resists = 0
        weaks = 0
        for mon in team:
            mult = type_multiplier(atk_t, effective_mon(mon).get("types"))
            if mult <= 0.5:
                resists += 1
            elif mult >= 2.0:
                weaks += 1
        weak_counts[atk_t] = (weaks, resists)
        if resists >= 1:
            covered_types += 1
    stack_penalty = sum(max(0, c - 2) * 8 for c, _ in weak_counts.values())
    def_score = max(10.0, min(100.0, (covered_types / 18.0) * 95.0 - stack_penalty + 10.0))
    criteria["defensive_coverage"] = {"score": round(def_score, 1), "reason": f"Resists/immunities cover {covered_types}/18 attack types; stacked-weakness penalty {stack_penalty}."}
    # 7. Speed control
    effs = [effective_mon(m) for m in team]
    spes = [int((e.get("baseStats") or {}).get("spe", 70) or 70) for e in effs]
    top_spe = max(spes) if spes else 70
    avg_spe = sum(spes) / len(spes) if spes else 70
    spe_score = max(15.0, min(100.0, (top_spe * 0.55 + avg_spe * 0.45) * 0.78))
    all_moves = {m for mon in team for m in (mon.get("moves") or []) if m}
    all_abs = {normalize_key(e.get("ability")) for e in effs}
    speed_bonus = 0.0
    if any(normalize_key(m.get("item") or "") == "choicescarf" for m in team):
        speed_bonus += 8
    if all_moves & (SPEED_CONTROL_MOVES | PRIORITY_MOVES):
        speed_bonus += 7
    if weather_plan_weather and any(WEATHER_SPEED_ABILITIES.get(a) == weather_plan_weather or (a == "surgesurfer" and terrain == "electric") for a in all_abs):
        speed_bonus += 8
    if terrain == "electric" and "surgesurfer" in all_abs:
        speed_bonus += 5
    spe_total = max(10.0, min(100.0, spe_score + min(16.0, speed_bonus)))
    criteria["speed_control"] = {"score": round(spe_total, 1), "reason": f"Top base Speed {top_spe}, average {round(avg_spe)}; speed-control package bonus +{round(min(16.0, speed_bonus))}."}
    # 8. Role balance
    all_roles = []
    for me in mon_evals:
        all_roles.extend(infer_roles(me["mon"], is_doubles=is_doubles, ctx=ctx))
    role_counts = {}
    for r in all_roles:
        role_counts[r] = role_counts.get(r, 0) + 1
    role_pts = 46.0
    if is_doubles:
        protect_count = sum(1 for m in team if set(m.get("moves") or []) & {"Protect", "Detect", "Spiky Shield", "Baneful Bunker", "Silk Trap", "King's Shield", "Burning Bulwark"})
        if protect_count >= 2: role_pts += 12
        elif protect_count == 1: role_pts += 6
        if role_counts.get("Speed Control"): role_pts += 12
        if role_counts.get("Support"): role_pts += 10
        if role_counts.get("Spread Attacker"): role_pts += 8
        if "intimidate" in all_abs: role_pts += 5
    else:
        if role_counts.get("Hazard Setter"): role_pts += 10
        if role_counts.get("Hazard Remover"): role_pts += 9
        if role_counts.get("Pivot"): role_pts += 7
        if role_counts.get("Setup Sweeper"): role_pts += 9
        if role_counts.get("Speed Control") or role_counts.get("Revenge Killer"): role_pts += 7
        if role_counts.get("Defensive Wall") or role_counts.get("Special Wall"): role_pts += 8
        if any(set(m.get("moves") or []) & RECOVERY_MOVES for m in team): role_pts += 5
    if role_counts.get("Weather Setter") and role_counts.get("Weather Abuser"):
        role_pts += 8
    if role_counts.get("Terrain Setter"):
        role_pts += 4
    # playstyle/needs adjustments (mirrors legacy semantics)
    ps = str(playstyle or "any").lower()
    if ps == "stall":
        role_pts += sum(4 for m in team if set(m.get("moves") or []) & RECOVERY_MOVES)
        role_pts += 5 if any(role_counts.get(r) for r in ("Defensive Wall", "Special Wall")) else -6
    elif ps == "hyper_offense":
        role_pts += sum(3 for m in team if set(m.get("moves") or []) & SETUP_MOVES)
        role_pts += 4 if role_counts.get("Speed Control") else -4
    elif ps == "trick_room" or ps == "trickroom":
        role_pts += 12 if "trickroom" in all_mv_keys else -18
    elif ps == "hazard_stack":
        role_pts += 10 if len(all_moves & HAZARD_MOVES) >= 2 else -6
    elif ps == "volt_turn":
        role_pts += min(12, role_counts.get("Pivot", 0) * 5)
    elif ps in ("rain", "sun", "sand", "snow"):
        role_pts += 8 if role_counts.get("Weather Setter") else -10
        role_pts += min(12, role_counts.get("Weather Abuser", 0) * 4)
    for nd in needs or []:
        if nd == "hazards" and not (all_moves & HAZARD_MOVES): role_pts -= 10
        elif nd == "hazard_removal" and not (all_moves & REMOVAL_MOVES): role_pts -= 10
        elif nd == "priority" and not (all_moves & PRIORITY_MOVES): role_pts -= 8
        elif nd == "setup" and not (all_moves & SETUP_MOVES): role_pts -= 8
        elif nd == "recovery" and not (all_moves & RECOVERY_MOVES): role_pts -= 8
        elif nd == "pivot" and not (all_moves & PIVOT_MOVES): role_pts -= 8
        elif nd == "speed_control" and not ((all_moves & SPEED_CONTROL_MOVES) or any(normalize_key(m.get("item") or "") == "choicescarf" for m in team)): role_pts -= 8
        elif nd == "status" and not (all_moves & STATUS_MOVES): role_pts -= 6
        elif nd == "screens" and not (all_moves & SCREEN_MOVES): role_pts -= 6
    role_score = max(10.0, min(100.0, role_pts))
    criteria["role_balance"] = {
        "score": round(role_score, 1),
        "reason": "Roles present: " + (", ".join(f"{r} x{c}" for r, c in sorted(role_counts.items())) or "none detected") + ".",
    }
    # 9. Move quality
    move_scores = []
    move_warn_count = 0
    for me in mon_evals:
        for mv_name in me["moves"]:
            ev = me["move_evals"].get(mv_name)
            if not ev:
                continue
            s = ev["score"]
            if ev.get("redundant"):
                s -= 8
            for w in ev.get("warnings") or []:
                move_warn_count += 1
                s -= 10 if w.get("severity") in ("critical", "error") else 4
            move_scores.append(max(0.0, s))
    move_quality = round(sum(move_scores) / len(move_scores), 1) if move_scores else 50.0
    move_quality = max(5.0, min(100.0, move_quality))
    criteria["move_quality"] = {
        "score": move_quality,
        "reason": f"Average move suitability {move_quality}/100 across {len(move_scores)} moves; {move_warn_count} weather/accuracy/redundancy warning(s).",
    }
    # 10. Item suitability
    item_scores = []
    item_penalty = 0.0
    for me in mon_evals:
        ev = me["item_eval"]
        s = ev.get("score", 60.0)
        for w in ev.get("warnings") or []:
            if w.get("severity") in ("critical", "error"):
                s -= 30
                item_penalty += 1
            else:
                s -= 5
        item_scores.append(max(0.0, s))
    item_quality = round(sum(item_scores) / len(item_scores), 1) if item_scores else 55.0
    item_quality = max(5.0, min(100.0, item_quality))
    criteria["item_suitability"] = {
        "score": item_quality,
        "reason": f"Average item suitability {item_quality}/100" + (f" with {int(item_penalty)} critical item conflict(s)." if item_penalty else ", aligned to role, weather and Mega/Z plan."),
    }
    # 11. Ability compatibility
    ability_scores = []
    ability_warns = 0
    for me in mon_evals:
        ev = me["ability_eval"]
        s = ev.get("score", 60.0)
        for w in ev.get("warnings") or []:
            ability_warns += 1
            s -= 25 if w.get("severity") in ("critical", "error") else 6
        ability_scores.append(max(0.0, s))
    ability_quality = round(sum(ability_scores) / len(ability_scores), 1) if ability_scores else 55.0
    ability_quality = max(5.0, min(100.0, ability_quality))
    criteria["ability_compatibility"] = {
        "score": ability_quality,
        "reason": f"Average ability compatibility {ability_quality}/100; {ability_warns} ability warning(s).",
    }
    # 12. Mega strategy
    allow_mega = bool(fmt_info.get("allowMega") or rules.get("allowMega"))
    mega_mons = []
    for me in mon_evals:
        mon = me["mon"]
        if mega_stone_info(mon.get("item") or "") or _is_mega_forme(get_species(mon.get("species") or ""), mon.get("species") or ""):
            mega_mons.append(me)
    if allow_mega:
        if not mega_mons:
            mega_score = 76.0
            mega_reason = "Mega Evolution allowed but no Mega user selected (not forced; kept flexible)."
        elif any(w.get("code") == "multiple_mega_users" for w in legal_issues):
            mega_score = 10.0
            mega_reason = "Multiple Pokémon can Mega Evolve; only one Mega slot is allowed."
        else:
            me = mega_mons[0]
            ev = me["item_eval"]
            if any(w.get("code") in ("wrong_mega_stone", "mega_future_unobtainable", "mega_ability_invalid", "mega_forme_missing_stone") for w in ev.get("warnings") or []):
                mega_score = 5.0
                mega_reason = "Mega set has an invalid stone/ability configuration."
            else:
                eff = me["eff"]
                mega_score = 88.0
                mega_reason = f"{me['species']} Mega Evolves into {eff.get('mega_forme')} ({eff.get('post_mega_ability')}); stats/types/ability change evaluated post-Mega."
                if any(s["species"] == me["species"] for s in ctx.get("weather_sources") or []):
                    mega_score += 5
                    mega_reason += " Its ability sets weather immediately on Mega Evolution."
                if ctx.get("playstyle_weather") and normalize_key(eff.get("post_mega_ability")) in WEATHER_SETTER_ABILITIES and WEATHER_SETTER_ABILITIES[normalize_key(eff.get("post_mega_ability"))] == ctx["playstyle_weather"]:
                    mega_score += 4
                if not eff.get("post_mega_ability"):
                    mega_score -= 10
                mega_score = min(100.0, mega_score)
    else:
        if mega_mons:
            mega_score = 0.0
            mega_reason = "Mega Evolution is disallowed in this format."
        else:
            mega_score = 100.0
            mega_reason = "No illegal Mega items; Mega Evolution is disabled in this format."
    criteria["mega_strategy"] = {"score": round(mega_score, 1), "reason": mega_reason}
    # 13. Z-Move strategy
    allow_z = bool(fmt_info.get("allowZ") or rules.get("allowZ"))
    z_mons = []
    for me in mon_evals:
        if is_z_crystal(me["mon"].get("item") or ""):
            z_mons.append(me)
    if allow_z:
        if not z_mons:
            z_score = 76.0
            z_reason = "Z-Moves allowed but no Z-Crystal selected (not forced; kept flexible)."
        else:
            valid_scores = []
            invalid = False
            details = []
            for me in z_mons:
                zi = z_move_for_mon(me["mon"])
                if not zi.get("valid"):
                    invalid = True
                    details.append(zi.get("warning") or "incompatible crystal")
                else:
                    valid_scores.append(zi.get("score", 78))
                    details.append(f"{me['species']} {zi.get('item')} -> {zi.get('z_move')} ({zi.get('power')} BP via {zi.get('base_move')})")
            if invalid:
                z_score = 8.0
                z_reason = "Invalid/incompatible Z-Crystal: " + "; ".join(details[:3])
            else:
                z_score = min(100.0, sum(valid_scores) / len(valid_scores) + 2)
                z_reason = "; ".join(details[:3])
                if len(z_mons) > 1:
                    z_reason += " Multiple crystals held (only one Z-Move can be used per battle)."
    else:
        if z_mons:
            z_score = 0.0
            z_reason = "Z-Moves are disallowed in this format."
        else:
            z_score = 100.0
            z_reason = "No illegal Z-Crystals; Z-Moves are disabled in this format."
    criteria["z_strategy"] = {"score": round(z_score, 1), "reason": z_reason}
    # 14. Matchup
    if meta_threats:
        names = []
        for t in meta_threats[:15]:
            if isinstance(t, dict):
                names.append(t.get("species") or t.get("name"))
            elif isinstance(t, (tuple, list)):
                names.append(t[0])
            else:
                names.append(t)
        covered = 0
        considered = 0
        for tsp in names:
            if not tsp:
                continue
            t_types = (get_species(tsp) or {}).get("types") or []
            if not t_types:
                continue
            considered += 1
            if any(get_multiplier_local(tt, effective_mon(m).get("types")) <= 0.5 for tt in t_types for m in team):
                covered += 1
                continue
            if any(
                (get_move(mv) or {}).get("category") != "Status" and any(get_multiplier_local((get_move(mv) or {}).get("type"), t_types) >= 2 for _ in [0])
                for m in team for mv in (m.get("moves") or [])
            ):
                covered += 1
        cov = (covered / considered) if considered else 0.7
        matchup_score = max(15.0, min(100.0, 30.0 + cov * 70.0))
        criteria["matchup"] = {"score": round(matchup_score, 1), "reason": f"Checks/answers for {covered}/{considered} top meta threats ({round(cov * 100)}%)."}
    else:
        matchup_score = max(15.0, min(100.0, 0.5 * off_score + 0.5 * def_score))
        criteria["matchup"] = {"score": round(matchup_score, 1), "reason": f"Matchup proxy from offensive/defensive coverage ({round(matchup_score)}/100)."}
    # Weighted combination
    weighted_total = 0.0
    for key, weight in WEIGHTS.items():
        c = criteria[key]
        c["label"] = CRITERIA_LABELS[key]
        c["weight"] = weight
        c["weighted"] = round(c["score"] * weight / 100.0, 2)
        weighted_total += c["score"] * weight / 100.0
    combined = round(weighted_total)
    hard_penalties = []
    critical_issues = [w for w in warnings if w.get("severity") in ("critical", "error")]
    for w in legal_issues:
        if w.get("severity") in ("critical", "error"):
            hard_penalties.append({"code": w.get("code"), "severity": w.get("severity"), "message": w.get("message"), "penalty": 0})
    if legality_score < 50:
        cap = int(20 + legality_score * 0.25)
        if combined > cap:
            combined = cap
        hard_penalties.append({"code": "legality_cap", "severity": "critical", "message": f"Illegal/critical conflicts cap overall score at {cap}.", "penalty": cap})
    elif critical_issues:
        penalty = min(35, 10 * len(critical_issues))
        combined = max(0, combined - penalty)
        hard_penalties.append({"code": "critical_conflict_penalty", "severity": "critical", "message": f"{len(critical_issues)} critical conflict(s) reduce the overall score by {penalty}.", "penalty": penalty})
    # Additional hard cap when combined exceeds legal team bounds due to critical conflicts
    if any(w.get("code") in ("multiple_mega_users", "wrong_mega_stone", "mega_disallowed", "z_disallowed", "z_crystal_incompatible", "mega_future_unobtainable") for w in warnings):
        combined = min(combined, 42)
    combined = max(0, min(100, combined))
    result = {
        "combined": {"score": combined},
        "defensive": {"score": round(def_score, 1)},
        "offensive": {"score": round(off_score, 1)},
        "synergy": round(syn_score, 1),
        "speed": round(spe_total, 1),
        "roles": round(role_score, 1),
        "overall": combined,
        "playstyle_fit": round(role_score, 1),
        "weights": dict(WEIGHTS),
        "criteria": criteria,
        "quality_warnings": warnings,
        "hard_penalties": hard_penalties,
        "legality_issues": legal_issues,
        "context": {
            "weather": ctx.get("weather"),
            "weather_setters": ctx.get("weather_setters"),
            "terrain": ctx.get("terrain"),
            "terrain_setters": ctx.get("terrain_setters"),
            "mega_users": [m.get("species") for m in mega_mons],
            "z_users": [m.get("species") for m in z_mons],
        },
    }
    return result


# End of module
