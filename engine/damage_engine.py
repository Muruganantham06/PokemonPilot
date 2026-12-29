import json
from engine.node_runner import run_node_script
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CALC_SCRIPT = ROOT / "damage-calculator.js"

STAT_KEYS = ("hp", "atk", "def", "spa", "spd", "spe")

WEATHER_OPTIONS = ["None", "Sun", "Rain", "Sand", "Snow", "Harsh Sunshine", "Heavy Rain"]
TERRAIN_OPTIONS = ["None", "Electric", "Grassy", "Psychic", "Misty"]
STATUS_OPTIONS = [
    {"id": "", "label": "Healthy"},
    {"id": "brn", "label": "Burned"},
    {"id": "par", "label": "Paralyzed"},
    {"id": "psn", "label": "Poisoned"},
    {"id": "tox", "label": "Badly Poisoned"},
    {"id": "slp", "label": "Asleep"},
    {"id": "frz", "label": "Frozen"},
]


def _normalize_spread(value, default):
    if isinstance(value, list):
        value = value[0] if value else {}
    if not isinstance(value, dict):
        return {s: default for s in STAT_KEYS}
    out = {}
    for s in STAT_KEYS:
        try:
            n = int(value.get(s, default))
        except (TypeError, ValueError):
            n = default
        out[s] = max(0, min(252 if default == 0 else 31, n))
    return out


def _normalize_pokemon(raw):
    if not isinstance(raw, dict):
        raise ValueError("Pokémon configuration must be an object.")
    species = str(raw.get("species") or raw.get("name") or "").strip()
    if not species:
        raise ValueError("Pokémon species is required.")

    boosts = {}
    raw_boosts = raw.get("boosts") or {}
    if isinstance(raw_boosts, dict):
        for s in ("atk", "def", "spa", "spd", "spe"):
            try:
                b = int(raw_boosts.get(s, 0) or 0)
            except (TypeError, ValueError):
                b = 0
            if b != 0:
                boosts[s] = max(-6, min(6, b))

    cleaned = {
        "species": species,
        "level": max(1, min(100, int(raw.get("level", 100) or 100))),
        "nature": str(raw.get("nature") or "Serious").strip(),
        "evs": _normalize_spread(raw.get("evs"), 0),
        "ivs": _normalize_spread(raw.get("ivs"), 31),
        "boosts": boosts,
    }
    if raw.get("ability"):
        cleaned["ability"] = str(raw["ability"]).strip()
    if raw.get("item"):
        cleaned["item"] = str(raw["item"]).strip()
    tera = raw.get("teraType") or raw.get("tera")
    if tera and str(tera).strip() and str(tera).strip() != "Nothing":
        cleaned["teraType"] = str(tera).strip()
    if raw.get("status"):
        cleaned["status"] = str(raw["status"]).strip()
    if raw.get("curHP") not in (None, ""):
        cleaned["curHP"] = int(raw["curHP"])
    elif raw.get("hpPercent") not in (None, ""):
        cleaned["hpPercent"] = float(raw["hpPercent"])
    return cleaned


def _run_calc(payload, timeout=20):
    proc = run_node_script(CALC_SCRIPT, json.dumps(payload), timeout=timeout, cwd=ROOT)
    if not proc.stdout.strip():
        raise RuntimeError(proc.stderr.strip() or "Damage calculator returned no output.")
    data = json.loads(proc.stdout)
    if proc.returncode != 0 and not data.get("success"):
        raise RuntimeError(data.get("error") or proc.stderr.strip() or "Damage calculation failed.")
    return data


def get_calculator_options():
    return {
        "generations": list(range(9, 0, -1)),
        "game_types": ["Singles", "Doubles"],
        "weathers": WEATHER_OPTIONS,
        "terrains": TERRAIN_OPTIONS,
        "statuses": STATUS_OPTIONS,
    }


def calculate_single(attacker, defender, move, generation=9, field=None, options=None):
    """Calculate a single move matchup using @smogon/calc."""
    opts = options or {}
    payload = {
        "generation": int(generation or 9),
        "attacker": _normalize_pokemon(attacker),
        "defender": _normalize_pokemon(defender),
        "move": str(move or "").strip(),
        "field": field or {},
        "isCrit": bool(opts.get("isCrit", False)),
        "useZ": bool(opts.get("useZ", False)),
        "hits": opts.get("hits"),
    }
    return _run_calc(payload)


def calculate_moves(attacker, defender, moves, generation=9, field=None, options=None, defender_moves=None, include_reverse=False):
    """Calculate up to 6 moves at once in a single @smogon/calc call (optionally bidirectional)."""
    if not isinstance(moves, list) or not [m for m in moves if str(m or "").strip()]:
        raise ValueError("At least one move is required.")
    payload = {
        "generation": int(generation or 9),
        "attacker": _normalize_pokemon(attacker),
        "defender": _normalize_pokemon(defender),
        "moves": [str(m).strip() for m in moves if str(m or "").strip()][:6],
        "field": field or {},
        "options": options or {},
    }
    if include_reverse and isinstance(defender_moves, list):
        payload["includeReverse"] = True
        payload["defenderMoves"] = [str(m).strip() for m in defender_moves if str(m or "").strip()][:4]
    return _run_calc(payload)


def calculate_vs_team(attacker, defender_team, moves, generation=9, field=None, options=None):
    """Calculate an attacker's moves against an entire team of up to 6 defenders."""
    if not isinstance(defender_team, list) or not defender_team:
        raise ValueError("At least one defending Pokémon is required.")
    if not isinstance(moves, list) or not [m for m in moves if str(m or "").strip()]:
        raise ValueError("At least one move is required.")
    payload = {
        "generation": int(generation or 9),
        "attacker": _normalize_pokemon(attacker),
        "defenderTeam": [_normalize_pokemon(m) for m in defender_team[:6]],
        "moves": [str(m).strip() for m in moves if str(m or "").strip()][:4],
        "field": field or {},
        "options": options or {},
    }
    return _run_calc(payload)
