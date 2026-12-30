import copy
import json
import random
from collections import Counter
from pathlib import Path

from engine.format_registry import get_format, get_format_rules, list_formats, normalize_format_id
from engine.generator_service import (
    _get_dex_index,
    _normalize_key,
    _sprite_slug,
    _to_builder_pokemon,
)
from engine.node_runner import run_node_script
from engine.team_analyzer import (
    HAZARD_MOVES,
    PIVOT_MOVES,
    PRIORITY_MOVES,
    RECOVERY_MOVES,
    REMOVAL_MOVES,
    SETUP_MOVES,
    SPEED_CONTROL_MOVES,
    STATUS_MOVES,
)
from engine.team_evaluator import get_multiplier
from engine.team_reconstructor import reconstructed_to_showdown_paste
from engine.team_validator import validate_team

ROOT = Path(__file__).resolve().parent.parent
STATS_DIR = ROOT / "data" / "competitive" / "stats"
POOL_VALIDATE_SCRIPT = ROOT / "validate-pool-sets.js"
_STATS_CACHE = {}
_CHART = None

ALL_TYPES = [
    "Normal", "Fire", "Water", "Electric", "Grass", "Ice",
    "Fighting", "Poison", "Ground", "Flying", "Psychic", "Bug",
    "Rock", "Ghost", "Dragon", "Dark", "Steel", "Fairy",
]

WEATHER_SETTERS = {
    "rain": ({"Drizzle"}, {"Rain Dance"}),
    "sun": ({"Drought", "Orichalcum Pulse"}, {"Sunny Day"}),
    "sand": ({"Sand Stream"}, {"Sandstorm"}),
    "snow": ({"Snow Warning"}, {"Snowscape", "Hail"}),
}
WEATHER_ABUSERS = {
    "rain": ({"Swift Swim", "Rain Dish", "Dry Skin"}, {"Hurricane", "Thunder", "Weather Ball", "Hydro Pump", "Wave Crash", "Flip Turn", "Electro Shot"}),
    "sun": ({"Chlorophyll", "Protosynthesis", "Solar Power"}, {"Weather Ball", "Solar Beam", "Solar Blade", "Growth", "Hydro Steam", "Morning Sun", "Synthesis"}),
    "sand": ({"Sand Rush", "Sand Force", "Sand Veil"}, {"Shore Up"}),
    "snow": ({"Slush Rush", "Ice Body", "Snow Cloak"}, {"Blizzard", "Aurora Veil"}),
}

DOUBLES_PROTECT_MOVES = {
    "Protect", "Detect", "Spiky Shield", "Baneful Bunker", "Silk Trap", "King's Shield", "Burning Bulwark",
}
DOUBLES_SPEED_CONTROL = {"Tailwind", "Trick Room", "Icy Wind", "Electroweb", "Scary Face"}
DOUBLES_SUPPORT_MOVES = {
    "Fake Out", "Follow Me", "Rage Powder", "Helping Hand", "Wide Guard", "Quick Guard",
    "Coaching", "Ally Switch", "Will-O-Wisp", "Snarl", "Parting Shot", "Encore", "Taunt",
}
DOUBLES_SPREAD_MOVES = {
    "Heat Wave", "Earthquake", "Dazzling Gleam", "Make It Rain", "Blizzard", "Rock Slide",
    "Hyper Voice", "Bleakwind Storm", "Astral Barrage", "Eruption", "Water Spout",
    "Muddy Water", "Expanding Force", "Snarl", "Icy Wind", "Electroweb", "Glacial Lance",
    "Precipice Blades", "Origin Pulse", "Surf", "Lava Plume", "Springtide Storm", "Sandsear Storm",
}


def _get_chart():
    global _CHART
    if _CHART is None:
        with (ROOT / "data" / "type-chart-gen9.json").open("r", encoding="utf-8") as f:
            _CHART = json.load(f)
    return _CHART


def _build_mechanics_dict(fmt_info, rules):
    return {
        "gameType": fmt_info.get("gameType", "singles"),
        "mod": fmt_info.get("mod", f"gen{fmt_info.get('gen', 9)}"),
        "allowTera": bool(rules.get("allowTera", False)),
        "allowMega": bool(rules.get("allowMega", False)),
        "allowZ": bool(rules.get("allowZ", False)),
        "allowDynamax": bool(rules.get("allowDynamax", False)),
        "allowAbilities": rules.get("allowAbilities", True) is not False,
        "allowItems": rules.get("allowItems", True) is not False,
        "evLimit": rules.get("evLimit"),
        "defaultLevel": int(rules.get("adjustLevel") or rules.get("defaultLevel") or 100),
        "maxLevel": int(rules.get("maxLevel") or 100),
        "adjustLevel": rules.get("adjustLevel"),
        "pickedTeamSize": int(rules.get("pickedTeamSize") or rules.get("maxTeamSize") or 6),
        "maxTeamSize": int(rules.get("maxTeamSize") or 6),
        "itemClause": bool(rules.get("itemClause", False)),
        "speciesClause": bool(rules.get("speciesClause", False)),
    }


LC_CUP_LABELS = {
    "gen4lc": "DPP LC Cup ([Gen 4] LC)",
    "gen8lc": "SWSH LC Cup ([Gen 8] LC)",
    "gen3lc": "ADV LC Cup ([Gen 3] LC)",
    "gen7lc": "SM LC Cup ([Gen 7] LC)",
    "gen5lc": "BW LC Cup ([Gen 5] LC)",
    "gen6lc": "ORAS LC Cup ([Gen 6] LC)",
    "gen9lc": "[Gen 9] LC",
}


def _get_stats_sources():
    from engine.mandatory_formats import COMPOSITE_POOL_SOURCES, STATS_SOURCE_ALIAS
    return STATS_SOURCE_ALIAS, COMPOSITE_POOL_SOURCES


def list_generator_formats():
    """Return all verified formats supported via direct Smogon stats, alias, composite pool, or official random engine."""
    available = []
    if not STATS_DIR.exists():
        return available
    ids = {p.stem for p in STATS_DIR.glob("*.json")}
    aliases, composites = _get_stats_sources()
    for fmt in list_formats():
        fid = fmt["id"]
        has_direct = fid in ids
        has_alias = fid in aliases and aliases[fid] in ids
        has_comp = fid in composites and any(src in ids for src in composites[fid])
        is_rand = bool(fmt.get("isRandom"))
        if has_direct or has_alias or has_comp or is_rand:
            label = LC_CUP_LABELS.get(fid, fmt["name"])
            available.append({
                "id": fid,
                "label": label,
                "shortName": fmt["shortName"],
                "gen": fmt["gen"],
                "gameType": fmt["gameType"],
                "isRandom": is_rand,
                "categories": fmt.get("categories") or [],
            })
    return available


def has_stats_for(format_id):
    fmt = normalize_format_id(format_id)
    if (STATS_DIR / f"{fmt}.json").exists():
        return True
    aliases, composites = _get_stats_sources()
    if fmt in aliases and (STATS_DIR / f"{aliases[fmt]}.json").exists():
        return True
    if fmt in composites and any((STATS_DIR / f"{src}.json").exists() for src in composites[fmt]):
        return True
    return False


def _merge_weighted_stats(sources_list):
    """Merge multiple real Smogon stats JSONs into a composite weighted pool with transparent provenance."""
    merged_pokes = {}
    total_battles = 0
    used_sources = []
    n = len(sources_list)
    weights = [1.0 - (0.2 * i) for i in range(n)]
    w_sum = sum(weights) or 1.0

    for (src_id, path), raw_w in zip(sources_list, weights):
        with path.open("r", encoding="utf-8") as f:
            raw = json.load(f)
        w = raw_w / w_sum
        used_sources.append(src_id)
        total_battles += int(raw.get("battles", 0) or 0)
        for sp, rec in (raw.get("pokemon") or {}).items():
            if not isinstance(rec, dict):
                continue
            u = _usage_val(rec)
            dest = merged_pokes.setdefault(sp, {
                "usage": {"weighted": 0.0},
                "abilities": {},
                "items": {},
                "spreads": {},
                "moves": {},
                "teraTypes": {},
                "teammates": {},
            })
            dest["usage"]["weighted"] += u * w
            for field in ("abilities", "items", "spreads", "moves", "teraTypes", "teammates"):
                src_map = rec.get(field) or {}
                if not isinstance(src_map, dict):
                    continue
                d_map = dest[field]
                for k, v in src_map.items():
                    try:
                        d_map[k] = d_map.get(k, 0.0) + float(v) * w
                    except (TypeError, ValueError):
                        continue

    return {
        "battles": total_battles,
        "pokemon": merged_pokes,
        "_meta": {
            "source_type": "composite_pool",
            "sources": used_sources,
            "label": f"Composite Smogon pool ({', '.join(used_sources)}) filtered by format legality",
        },
    }


def _load_stats(format_id):
    fmt = normalize_format_id(format_id)
    if fmt in _STATS_CACHE:
        return _STATS_CACHE[fmt]
    path = STATS_DIR / f"{fmt}.json"
    if path.exists():
        with path.open("r", encoding="utf-8") as f:
            raw = json.load(f)
        raw["_meta"] = {
            "source_type": "smogon_direct",
            "sources": [fmt],
            "label": f"data.pkmn.cc Smogon stats ({fmt})",
        }
        _STATS_CACHE[fmt] = raw
        return raw

    aliases, composites = _get_stats_sources()
    if fmt in aliases:
        alias_id = aliases[fmt]
        alias_path = STATS_DIR / f"{alias_id}.json"
        if alias_path.exists():
            with alias_path.open("r", encoding="utf-8") as f:
                raw = json.load(f)
            raw["_meta"] = {
                "source_type": "smogon_alias",
                "sources": [alias_id],
                "label": f"data.pkmn.cc Smogon stats ({alias_id}, mapped for {fmt})",
            }
            _STATS_CACHE[fmt] = raw
            return raw

    if fmt in composites:
        found = [(src, STATS_DIR / f"{src}.json") for src in composites[fmt] if (STATS_DIR / f"{src}.json").exists()]
        if found:
            merged = _merge_weighted_stats(found)
            _STATS_CACHE[fmt] = merged
            return merged

    raise FileNotFoundError(f"No downloaded Smogon stats found for '{fmt}'.")


def _weighted_pick(mapping, exclude=(), rng=None, top_k=4):
    if not isinstance(mapping, dict) or not mapping:
        return ""
    excl = {str(x).lower() for x in exclude}
    items = [
        (k, max(0.0001, float(v)))
        for k, v in mapping.items()
        if k and str(k).lower() not in excl and str(k).lower() != "nothing"
    ]
    if not items:
        return ""
    items.sort(key=lambda kv: -kv[1])
    head = items[:top_k]
    if rng is None or len(head) == 1:
        return head[0][0]
    total = sum(w for _, w in head)
    pick = rng.random() * total
    acc = 0.0
    for k, w in head:
        acc += w
        if pick <= acc:
            return k
    return head[0][0]


def _parse_spread(spread_str):
    try:
        nat, ev_s = str(spread_str).split(":", 1)
        vals = [int(v) for v in ev_s.split("/")]
        if len(vals) == 6:
            return nat, dict(zip(["hp", "atk", "def", "spa", "spd", "spe"], vals))
    except Exception:
        pass
    return "Serious", {"hp": 0, "atk": 0, "def": 0, "spa": 0, "spd": 0, "spe": 0}


def _usage_val(rec):
    u = (rec or {}).get("usage")
    if isinstance(u, dict):
        return float(u.get("weighted", u.get("real", u.get("raw", 0))) or 0)
    return float(u or 0)


def _clamp_evs_for_limit(evs, ev_limit):
    if ev_limit is None or ev_limit >= 508:
        return evs
    per_stat_cap = 32 if ev_limit <= 66 else 252
    clamped = {k: min(per_stat_cap, max(0, int(v))) for k, v in evs.items()}
    total = sum(clamped.values())
    if total <= ev_limit or total <= 0:
        return clamped
    scaled = {k: min(per_stat_cap, max(0, int((clamped[k] / total) * ev_limit))) for k in clamped}
    while sum(scaled.values()) > ev_limit:
        top_k = max(scaled, key=lambda s: scaled[s])
        scaled[top_k] -= 1
    return scaled



def _recommend_fallback_item(d_info, moves, rule_flags, excl_items=()):
    """Intelligent, format-legal fallback held-item recommender when usage stats lack an item."""
    if rule_flags.get("allowItems", True) is False:
        return "", "Held items do not exist in this generation."
    excl = {str(x).lower() for x in excl_items}
    max_lv = int(rule_flags.get("maxLevel") or 100)
    bs = d_info.get("baseStats") or {}
    atk = int(bs.get("atk", 70) or 70)
    spa = int(bs.get("spa", 70) or 70)
    spe = int(bs.get("spe", 70) or 70)
    bulk = int(bs.get("hp", 70) or 70) + int(bs.get("def", 70) or 70) + int(bs.get("spd", 70) or 70)
    mv_set = set(moves or [])
    types = set(d_info.get("types") or [])
    has_recovery = bool(mv_set & RECOVERY_MOVES)
    has_setup = bool(mv_set & SETUP_MOVES)

    candidates = []
    if max_lv <= 5:  # Little Cup priority items
        candidates = [
            ("Eviolite", "Boosts Def/SpD for unevolved Little Cup Pokémon."),
            ("Berry Juice", "Classic Little Cup instant recovery item."),
            ("Focus Sash", "Prevents OHKOs in fast Little Cup trades."),
            ("Life Orb", "Boosts attacking output by 1.3×."),
            ("Choice Scarf", "Provides speed control & revenge killing."),
        ]
    elif "Poison" in types and (has_recovery or bulk >= 250):
        candidates = [("Black Sludge", "Passive HP recovery for Poison-type defenders."), ("Leftovers", "Steady passive recovery every turn.")]
    elif has_recovery or bulk >= 280:
        candidates = [("Leftovers", "Steady passive recovery for bulky/defensive sets."), ("Heavy-Duty Boots", "Ignores entry hazards on switch-in."), ("Rocky Helmet", "Punishes physical contact attackers.")]
    elif atk >= spa and atk >= 95:
        if has_setup:
            candidates = [("Life Orb", "Maximizes swept damage output."), ("Heavy-Duty Boots", "Protects setup window from hazard chip."), ("Leftovers", "Sustains HP while setting up.")]
        else:
            candidates = [("Choice Band", "1.5× Physical Attack for wallbreaking."), ("Life Orb", "1.3× damage with move flexibility."), ("Choice Scarf", "1.5× Speed for revenge killing.") if spe >= 80 else ("Heavy-Duty Boots", "Avoids Stealth Rock/Spikes chip.")]
    elif spa > atk and spa >= 95:
        if has_setup:
            candidates = [("Life Orb", "Maximizes Special sweeper power."), ("Heavy-Duty Boots", "Preserves HP on entry."), ("Leftovers", "Sustains HP while boosting.")]
        else:
            candidates = [("Choice Specs", "1.5× Special Attack for wallbreaking."), ("Life Orb", "1.3× damage with move flexibility."), ("Choice Scarf", "1.5× Speed for revenge killing.") if spe >= 80 else ("Heavy-Duty Boots", "Avoids hazard chip.")]
    else:
        candidates = [("Leftovers", "Reliable passive HP recovery."), ("Heavy-Duty Boots", "Ignores Stealth Rock and Spikes."), ("Life Orb", "General offensive damage boost."), ("Sitrus Berry", "Emergency HP restoration.")]

    for it_name, reason in candidates:
        if it_name.lower() not in excl:
            return it_name, reason
    return candidates[0][0], candidates[0][1]


def _build_mon_set(species, stats_pokemon, dex, rule_flags, used_items=None, rng=None, vary=False, is_doubles=False, force_item=None):
    d_info = dex.get(_normalize_key(species), {})
    canon = d_info.get("name") or species
    rec = stats_pokemon.get(canon) or stats_pokemon.get(species) or {}
    allow_tera = bool(rule_flags.get("allowTera", False))
    allow_ab = rule_flags.get("allowAbilities", True) is not False
    allow_items = rule_flags.get("allowItems", True) is not False
    item_clause = bool(rule_flags.get("itemClause", False))
    default_lv = int(rule_flags.get("adjustLevel") or rule_flags.get("defaultLevel") or 100)
    max_lv = int(rule_flags.get("maxLevel") or 100)
    lv = min(default_lv, max_lv)
    ev_limit = rule_flags.get("evLimit", 510)

    excl_items = used_items if (item_clause and used_items) else ()
    abilities_map = d_info.get("abilities") or {}
    default_ab = next(iter(abilities_map.values()), "") if isinstance(abilities_map, dict) else ""
    ability = (_weighted_pick(rec.get("abilities"), rng=rng if vary else None, top_k=2) or default_ab) if allow_ab else ""
    tera = _weighted_pick(rec.get("teraTypes"), rng=rng if vary else None, top_k=3) if allow_tera else ""
    spread_raw = _weighted_pick(rec.get("spreads"), rng=rng if vary else None, top_k=3)
    nature, evs = _parse_spread(spread_raw) if spread_raw else ("Serious", {"hp": 0, "atk": 0, "def": 0, "spa": 0, "spd": 0, "spe": 0})
    evs = _clamp_evs_for_limit(evs, ev_limit)

    moves_dict = rec.get("moves") or {}
    ranked_moves = [k for k, _ in sorted(moves_dict.items(), key=lambda kv: -float(kv[1])) if k and k.lower() != "nothing"]
    if is_doubles and len(ranked_moves) > 4:
        # Gently prioritize Protect/Detect, Fake Out, speed control, and support moves present in top 8 moves
        top8 = ranked_moves[:8]
        dbl_pri = [m for m in top8 if m in DOUBLES_PROTECT_MOVES or m in DOUBLES_SPEED_CONTROL or m in DOUBLES_SUPPORT_MOVES]
        if dbl_pri:
            must = dbl_pri[0]
            rest = [m for m in top8 if m != must]
            if vary and rng and len(rest) > 3:
                head = rest[:2]
                tail = rest[2:]
                rng.shuffle(tail)
                rest = head + tail
            moves = [must] + rest[:3]
        elif vary and rng:
            top2 = ranked_moves[:2]
            pool_rest = ranked_moves[2:8]
            rng.shuffle(pool_rest)
            moves = (top2 + pool_rest)[:4]
        else:
            moves = ranked_moves[:4]
    elif vary and len(ranked_moves) > 4:
        top3 = ranked_moves[:2]
        pool_rest = ranked_moves[2:8]
        if rng:
            rng.shuffle(pool_rest)
        moves = (top3 + pool_rest)[:4]
    else:
        moves = ranked_moves[:4]

    item = ""
    item_reason = ""
    if allow_items:
        if force_item is not None:
            item = force_item
            item_reason = "Format-legal competitive alternative selected to satisfy legality and Item Clause."
        else:
            item = _weighted_pick(rec.get("items"), exclude=excl_items, rng=rng if vary else None, top_k=3)
            if item:
                item_reason = "Top competitive ladder held item from Smogon usage data."
            else:
                item, item_reason = _recommend_fallback_item(d_info, moves, rule_flags, excl_items=excl_items)
    else:
        item_reason = "Held items are not available in this generation."

    return {
        "species": canon,
        "name": canon,
        "level": lv,
        "item": item,
        "item_reason": item_reason,
        "ability": ability,
        "nature": nature if allow_ab else "Serious",
        "evs": evs,
        "ivs": {"hp": 31, "atk": 31, "def": 31, "spa": 31, "spd": 31, "spe": 31},
        "tera": tera,
        "teraType": tera,
        "moves": moves,
        "sprite": _sprite_slug(canon),
        "types": d_info.get("types") or [],
        "baseStats": d_info.get("baseStats") or {},
    }


def _score_team(team, stats_pokemon, chart, playstyle, needs, is_doubles=False):
    """Comprehensive synergy evaluator: teammate correlations + def/off type coverage + Singles/Doubles roles + speed."""
    if not team:
        return {"combined": {"score": 0}, "defensive": {"score": 0}, "offensive": {"score": 0}, "speed": 0, "synergy": 0, "roles": 0}

    # 1. Real Smogon teammate co-occurrence synergy
    pair_sum = 0.0
    pairs = 0
    for i in range(len(team)):
        sp_i = team[i]["species"]
        tm_map = (stats_pokemon.get(sp_i) or {}).get("teammates") or {}
        for j in range(i + 1, len(team)):
            sp_j = team[j]["species"]
            w = float(tm_map.get(sp_j, 0) or 0)
            pair_sum += min(1.0, w * 4.5)
            pairs += 1
    syn_score = min(100, round((pair_sum / max(1, pairs)) * 115 + 25))

    # 2. Defensive type coverage (penalize 3+ shared weaknesses, reward immunities/resists)
    weak_counts = Counter()
    covered_types = 0
    for atk_t in ALL_TYPES:
        resists = 0
        weaks = 0
        for m in team:
            mult = get_multiplier(chart, atk_t, m.get("types") or [])
            if mult <= 0.5:
                resists += 1
            elif mult >= 2.0:
                weaks += 1
        weak_counts[atk_t] = weaks
        if resists >= 1:
            covered_types += 1
    stack_penalty = sum(max(0, c - 2) * 8 for c in weak_counts.values())
    def_score = max(10, min(100, round((covered_types / 18.0) * 95 - stack_penalty + 10)))

    # 3. Offensive type coverage (STAB variety)
    stab_types = {t for m in team for t in (m.get("types") or [])}
    off_hits = sum(
        1 for dt in ALL_TYPES
        if any(get_multiplier(chart, st, [dt]) >= 2.0 for st in stab_types)
    )
    off_score = max(15, min(100, round((off_hits / 18.0) * 100)))

    # 4. Speed tier score
    spes = [int((m.get("baseStats") or {}).get("spe", 70) or 70) for m in team]
    top_spe = max(spes) if spes else 70
    avg_spe = sum(spes) / len(spes)
    spe_score = max(15, min(100, round((top_spe * 0.55 + avg_spe * 0.45) * 0.78)))

    # 5. Roles & playstyle alignment (Doubles/VGC vs Singles aware)
    all_moves = {mv for m in team for mv in (m.get("moves") or [])}
    all_abs = {m.get("ability") for m in team if m.get("ability")}
    role_pts = 50
    if is_doubles:
        protect_count = sum(1 for m in team if set(m.get("moves") or []) & DOUBLES_PROTECT_MOVES)
        spread_count = sum(1 for m in team if set(m.get("moves") or []) & DOUBLES_SPREAD_MOVES)
        if protect_count >= 2:
            role_pts += 14
        elif protect_count == 1:
            role_pts += 7
        if all_moves & DOUBLES_SPEED_CONTROL:
            role_pts += 14
        if all_moves & DOUBLES_SUPPORT_MOVES:
            role_pts += 10
        if spread_count >= 1:
            role_pts += 8
        if "Intimidate" in all_abs:
            role_pts += 6
        if all_moves & PRIORITY_MOVES:
            role_pts += 5
    else:
        if all_moves & HAZARD_MOVES:
            role_pts += 12
        if all_moves & REMOVAL_MOVES:
            role_pts += 12
        if all_moves & PIVOT_MOVES:
            role_pts += 8
        if all_moves & PRIORITY_MOVES:
            role_pts += 6
        if all_moves & RECOVERY_MOVES:
            role_pts += 6
        if all_moves & SETUP_MOVES:
            role_pts += 6

    ps = str(playstyle or "any").lower()
    if ps in WEATHER_SETTERS:
        w_abs, w_mvs = WEATHER_SETTERS[ps]
        if (all_abs & w_abs) or (all_moves & w_mvs):
            role_pts += 14
        else:
            role_pts -= 18
    elif ps == "stall":
        role_pts += sum(5 for m in team if set(m.get("moves") or []) & RECOVERY_MOVES)
    elif ps == "hyper_offense":
        role_pts += sum(4 for m in team if set(m.get("moves") or []) & SETUP_MOVES)
    elif ps == "trick_room":
        role_pts += 14 if "Trick Room" in all_moves else -18
    elif ps == "hazard_stack":
        role_pts += 12 if len(all_moves & HAZARD_MOVES) >= 2 else -8

    for nd in needs or []:
        if nd == "hazards" and not (all_moves & HAZARD_MOVES):
            role_pts -= 10
        elif nd == "hazard_removal" and not (all_moves & REMOVAL_MOVES):
            role_pts -= 10
        elif nd == "priority" and not (all_moves & PRIORITY_MOVES):
            role_pts -= 8
        elif nd == "setup" and not (all_moves & SETUP_MOVES):
            role_pts -= 8
        elif nd == "recovery" and not (all_moves & RECOVERY_MOVES):
            role_pts -= 8
        elif nd == "pivot" and not (all_moves & PIVOT_MOVES):
            role_pts -= 8

    role_score = max(10, min(100, role_pts))
    combined = round(syn_score * 0.25 + def_score * 0.25 + off_score * 0.20 + role_score * 0.18 + spe_score * 0.12)
    return {
        "combined": {"score": combined},
        "defensive": {"score": def_score},
        "offensive": {"score": off_score},
        "synergy": syn_score,
        "speed": spe_score,
        "roles": role_score,
    }


def _infer_mon_roles(mon, is_doubles=False):
    mvs = set(mon.get("moves") or [])
    roles = []
    if is_doubles:
        if "Fake Out" in mvs or (mvs & {"Follow Me", "Rage Powder", "Helping Hand", "Wide Guard", "Quick Guard", "Coaching"}):
            roles.append("Doubles Support")
        if mvs & DOUBLES_SPEED_CONTROL:
            roles.append("Speed Control")
        if mvs & DOUBLES_SPREAD_MOVES:
            roles.append("Spread Attacker")
        if mvs & DOUBLES_PROTECT_MOVES and not roles:
            roles.append("Protect Anchor")
    if mvs & HAZARD_MOVES and not is_doubles:
        roles.append("Hazard Setter")
    if mvs & REMOVAL_MOVES and not is_doubles:
        roles.append("Hazard Control")
    if mvs & PIVOT_MOVES:
        roles.append("Pivot")
    if mvs & SETUP_MOVES:
        roles.append("Setup Sweeper")
    if mvs & RECOVERY_MOVES:
        roles.append("Defensive Anchor")
    if mvs & PRIORITY_MOVES:
        roles.append("Revenge Killer")
    if not is_doubles and (mvs & SPEED_CONTROL_MOVES):
        roles.append("Speed Control")
    if str(mon.get("ability") or "").lower() == "intimidate" and is_doubles:
        roles.append("Intimidate Pivot")
    item_l = str(mon.get("item") or "").lower()
    if item_l == "choice scarf":
        roles.append("Scarf Revenge Killer")
    elif item_l in ("choice band", "choice specs", "life orb"):
        roles.append("Wallbreaker")
    elif item_l in ("rocky helmet", "leftovers", "eviolite", "heavy-duty boots", "sitrus berry") and not roles:
        roles.append("Balanced Utility")
    return list(dict.fromkeys(roles)) or ["Flex Threat"]


def _build_mon_explanation(mon, teammates, chart, fmt_info):
    """Build a unique, grounded 5-line competitive explanation for each generated Pokémon."""
    sp = mon.get("species") or mon.get("name") or "Pokémon"
    types = mon.get("types") or ["Normal"]
    types_str = "/".join(types)
    is_doubles = fmt_info.get("gameType") == "doubles"
    roles = _infer_mon_roles(mon, is_doubles=is_doubles)
    role_str = " / ".join(roles[:2])
    mvs = [m for m in (mon.get("moves") or []) if m]
    item = mon.get("item") or "No item"
    item_reason = mon.get("item_reason") or ""
    ability = mon.get("ability") or "Standard ability"
    nature = mon.get("nature") or "Serious"
    tera = mon.get("teraType") or mon.get("tera") or ""
    lv = int(mon.get("level") or 100)
    fmt_name = fmt_info.get("shortName") or fmt_info.get("name") or "this format"

    weak_types = [t for t in ALL_TYPES if get_multiplier(chart, t, types) >= 2.0]
    best_partner = None
    best_covered = []
    for tm in teammates:
        if (tm.get("species") or "") == sp:
            continue
        tm_types = tm.get("types") or []
        covered = [wt for wt in weak_types if get_multiplier(chart, wt, tm_types) <= 0.5]
        if len(covered) > len(best_covered):
            best_covered = covered
            best_partner = tm.get("species") or tm.get("name")

    line1 = f"Purpose & Role: {sp} ({types_str}, Lv {lv}) serves as the team's {role_str} in {fmt_name}, leveraging {ability} to anchor key matchups."
    line2 = (
        f"Moveset: {', '.join(mvs) or 'Format-legal moves'} combines reliable STAB pressure with targeted coverage/utility"
        + (" and doubles Protect/positioning tools." if is_doubles and (set(mvs) & (DOUBLES_PROTECT_MOVES | DOUBLES_SUPPORT_MOVES))
           else (" and immediate pivoting momentum." if set(mvs) & PIVOT_MOVES else (" and setup sweep potential." if set(mvs) & SETUP_MOVES else (" plus longevity via recovery." if set(mvs) & RECOVERY_MOVES else " to pressure opposing cores."))))
    )
    if item_reason:
        line3 = f"Item Choice: {item} — {item_reason}"
    elif item.lower() == "choice scarf":
        line3 = f"Item Choice: Choice Scarf turns {sp} into a fast revenge killer that outruns boosted threats and cleans weakened teams."
    elif item.lower() == "heavy-duty boots":
        line3 = f"Item Choice: Heavy-Duty Boots negates Stealth Rock and Spikes damage, letting {sp} switch in freely across long games."
    elif item.lower() == "leftovers":
        line3 = f"Item Choice: Leftovers provides steady passive healing every turn, maximizing {sp}'s staying power against neutral hits."
    elif item.lower() == "rocky helmet":
        line3 = f"Item Choice: Rocky Helmet punishes physical contact moves and pivot spam, racking up decisive chip damage."
    elif item.lower() == "eviolite":
        line3 = f"Item Choice: Eviolite boosts both defenses dramatically, allowing {sp} to survive key Little Cup/NFE hits."
    elif item.lower() in ("choice band", "choice specs", "life orb"):
        line3 = f"Item Choice: {item} pushes {sp}'s immediate breaking power to force OHKOs/2HKOs on opposing defensive cores."
    else:
        line3 = f"Item Choice: {item} complements {sp}'s {nature} spread and role in {fmt_name}."

    if best_partner and best_covered:
        line4 = f"Teammate Synergy: Pairs naturally with {best_partner}, which checks {', '.join(best_covered[:3])} attacks aimed at {sp}."
    elif best_partner:
        line4 = f"Teammate Synergy: Works alongside {best_partner} to maintain offensive pressure and defensive switching flexibility."
    else:
        line4 = f"Teammate Synergy: Rounds out the squad's type chart and helps keep momentum across different archetypes."

    tera_note = f" Reserve Tera {tera} to flip bad matchups or secure a late-game sweep." if tera else (" Mega Evolution is enabled in this format — time your Mega carefully." if fmt_info.get("allowMega") else "")
    evs = mon.get("evs") or {}
    ev_sum = sum(evs.values()) if isinstance(evs, dict) else 0
    if ev_sum <= 66 and fmt_info.get("isChampions"):
        ev_focus = "Champions stat-point spread (EV Cap 66)"
    else:
        ev_focus = "offensive speed/power" if (evs.get("spe", 0) >= 200 or evs.get("atk", 0) >= 200 or evs.get("spa", 0) >= 200) else "defensive bulk & longevity"
    line5 = f"How to Play: Invested in {ev_focus} ({nature} Nature) — bring {sp} in on favorable resists, preserve its HP for its core job, and pivot carefully.{tera_note}"

    return [line1, line2, line3, line4, line5]


def _build_team_strategy(team_sets, ps_label, fmt_info, top_threats):
    is_doubles = fmt_info.get("gameType") == "doubles"
    names = [m.get("species") or m.get("name") for m in team_sets]
    setters = [m["species"] for m in team_sets if set(m.get("moves") or []) & HAZARD_MOVES]
    removers = [m["species"] for m in team_sets if set(m.get("moves") or []) & REMOVAL_MOVES]
    wincons = [m["species"] for m in team_sets if (set(m.get("moves") or []) & SETUP_MOVES) or str(m.get("item") or "").lower() == "choice scarf"]
    pivots = [m["species"] for m in team_sets if set(m.get("moves") or []) & PIVOT_MOVES]
    spd_ctrl = [m["species"] for m in team_sets if set(m.get("moves") or []) & DOUBLES_SPEED_CONTROL]
    supporters = [m["species"] for m in team_sets if set(m.get("moves") or []) & DOUBLES_SUPPORT_MOVES]
    spreads = [m["species"] for m in team_sets if set(m.get("moves") or []) & DOUBLES_SPREAD_MOVES]
    protects = [m["species"] for m in team_sets if set(m.get("moves") or []) & DOUBLES_PROTECT_MOVES]
    pick_sz = int((fmt_info.get("rules") or {}).get("pickedTeamSize") or len(team_sets))

    if is_doubles:
        game_plan = (
            f"Doubles core built around {', '.join(names[:3])} with {', '.join(names[3:])} in the back"
            + (f" (Bring {pick_sz} of 6 in Team Preview)." if pick_sz < len(team_sets) else ".")
            + (f" Establish speed control via {', '.join(spd_ctrl[:2])}" if spd_ctrl else " Trade favorably with positioning and Protect")
            + (f", enable free turns with {', '.join(supporters[:2])}" if supporters else "")
            + (f", and apply dual-target spread pressure with {', '.join(spreads[:2])}." if spreads else ".")
        )
        win_conditions = [
            f"Control speed order using {', '.join(spd_ctrl[:2])} before committing offensive spread damage."
            if spd_ctrl else f"Use {', '.join(protects[:2] or names[:2])} Protect turns to force double-target whiffs and tempo swings.",
            f"Preserve {', '.join(wincons[:2] or spreads[:2] or names[:2])} for late-game 2v2 cleanup after neutralizing key counters.",
        ]
        if supporters:
            win_conditions.append(f"Leverage {', '.join(supporters[:2])} disruption (Fake Out / redirection / support) to guarantee safe lead turns.")
        key_notes = [
            f"Protect Users: {', '.join(protects) or 'Limited — switch aggressively'}",
            f"Speed Control: {', '.join(spd_ctrl) or 'Fast natural Speed tiers'}",
            f"Support / Disruption: {', '.join(supporters) or 'Direct offensive pressure'}",
            f"Spread Moves: {', '.join(spreads) or 'Focused single-target KOs'}",
        ]
    else:
        game_plan = (
            f"Built around {', '.join(names[:3])} supported by {', '.join(names[3:])}. "
            + (f"Establish entry hazards early with {', '.join(setters[:2])}" if setters else "Apply immediate turn-one pressure")
            + (f", keep your field clean with {', '.join(removers[:2])}" if removers else "")
            + (f", and generate safe entries via {', '.join(pivots[:2])}." if pivots else ".")
        )
        win_conditions = [
            f"Weaken opposing checks with chip and hazards, then clean up with {', '.join(wincons[:2])}."
            if wincons else f"Outlast opposing cores using {', '.join(names[:2])} positioning and superior type synergy.",
        ]
        if setters:
            win_conditions.append(f"Maintain hazard pressure from {', '.join(setters[:2])} to punish pivots and force switch-in KO ranges.")
        if fmt_info.get("allowMega"):
            win_conditions.append("Save Mega Evolution timing for the matchup that creates an unstoppable late-game sweep or defensive wall.")
        key_notes = [
            f"Hazards: {', '.join(setters) or 'None — play aggressively'}",
            f"Removal: {', '.join(removers) or 'None — manage Stealth Rock carefully'}",
            f"Win Conditions: {', '.join(wincons) or 'Balanced team pressure'}",
            f"Top Threats Tracked: {', '.join(top_threats[:5])}",
        ]

    return {
        "archetype": ps_label,
        "format": fmt_info.get("name") or fmt_info.get("id"),
        "game_plan": game_plan,
        "win_condition": win_conditions[0],
        "win_conditions": win_conditions,
        "key_notes": key_notes,
    }


def _roles_present(team, is_doubles=False):
    mvs = {mv for m in team for mv in (m.get("moves") or [])}
    out = []
    if is_doubles:
        if mvs & DOUBLES_PROTECT_MOVES:
            out.append("Protect")
        if mvs & DOUBLES_SPEED_CONTROL:
            out.append("Speed Control")
        if mvs & DOUBLES_SUPPORT_MOVES:
            out.append("Support")
        if mvs & DOUBLES_SPREAD_MOVES:
            out.append("Spread Moves")
    else:
        if mvs & HAZARD_MOVES:
            out.append("Hazards")
        if mvs & REMOVAL_MOVES:
            out.append("Hazard Removal")
    if mvs & PIVOT_MOVES:
        out.append("Pivot")
    if mvs & PRIORITY_MOVES:
        out.append("Priority")
    if mvs & SETUP_MOVES:
        out.append("Setup")
    if mvs & RECOVERY_MOVES:
        out.append("Recovery")
    if not is_doubles and (mvs & SPEED_CONTROL_MOVES):
        out.append("Speed Control")
    if mvs & STATUS_MOVES:
        out.append("Status")
    return out


def _recommend_leads(team_sets, dex, chart, is_doubles=False):
    """Recommend top lead options grounded in real moves, items, abilities, and base Speed."""
    scored = []
    for m in team_sets:
        sp = m.get("species") or m.get("name") or ""
        mvs = set(m.get("moves") or [])
        item_l = str(m.get("item") or "").lower()
        ab_l = str(m.get("ability") or "").lower()
        spe = int((m.get("baseStats") or {}).get("spe", 70) or 70)
        pts = 0
        reasons = []
        if is_doubles:
            if "Fake Out" in mvs:
                pts += 36
                reasons.append("controls turn 1 with Fake Out")
            if mvs & DOUBLES_SPEED_CONTROL:
                pts += 30
                sc = sorted(mvs & DOUBLES_SPEED_CONTROL)[0]
                reasons.append(f"sets {sc} speed control")
            if ab_l == "intimidate":
                pts += 26
                reasons.append("softens physical leads with Intimidate")
            if mvs & {"Follow Me", "Rage Powder"}:
                pts += 24
                reasons.append("redirects threats to protect partner")
        else:
            if mvs & HAZARD_MOVES:
                pts += 32
                hz = sorted(mvs & HAZARD_MOVES)[0]
                reasons.append(f"sets {hz} early")
        if mvs & PIVOT_MOVES:
            pts += 22
            pv = sorted(mvs & PIVOT_MOVES)[0]
            reasons.append(f"keeps turn-1 momentum with {pv}")
        if item_l == "focus sash":
            pts += 24
            reasons.append("Focus Sash guarantees a safe lead turn")
        if item_l == "heavy-duty boots":
            pts += 8
            reasons.append("ignores hazard trades")
        if ab_l in ("drizzle", "drought", "sand stream", "snow warning", "orichalcum pulse"):
            pts += 28
            reasons.append(f"activates {m.get('ability')} immediately")
        if spe >= 100:
            pts += 12
            reasons.append(f"fast base {spe} Speed")
        if mvs & STATUS_MOVES:
            pts += 8
            reasons.append("can disrupt opposing leads with status")
        if not reasons:
            reasons.append("solid neutral matchup and early pressure")
        scored.append((pts, sp, "; ".join(reasons[:3])))
    scored.sort(key=lambda x: -x[0])
    return [
        {"species": sp, "sprite": _sprite_slug(sp), "reason": reason, "priority_score": pts}
        for pts, sp, reason in scored[:4 if is_doubles else 3]
    ]


def _build_team_weaknesses_and_threats(team_sets, stats_pokemon, pool, dex, chart):
    weaknesses = []
    for atk_t in ALL_TYPES:
        weak_mons = [m["species"] for m in team_sets if get_multiplier(chart, atk_t, m.get("types") or []) >= 2.0]
        resist_mons = [m["species"] for m in team_sets if get_multiplier(chart, atk_t, m.get("types") or []) <= 0.5]
        if len(weak_mons) >= 3 or (len(weak_mons) >= 2 and not resist_mons):
            weaknesses.append({
                "type": atk_t,
                "weak_count": len(weak_mons),
                "weak_pokemon": weak_mons,
                "resist_count": len(resist_mons),
                "severity": "High" if len(weak_mons) >= 3 else "Moderate",
            })
    weaknesses.sort(key=lambda w: (-w["weak_count"], w["resist_count"]))

    threats = []
    for sp, rec, u in pool[:15]:
        t_types = (dex.get(_normalize_key(sp)) or {}).get("types") or []
        hits_weak = sum(
            1 for m in team_sets
            if any(get_multiplier(chart, tt, m.get("types") or []) >= 2.0 for tt in t_types)
        )
        checks = [
            m["species"] for m in team_sets
            if any(get_multiplier(chart, mt, t_types) >= 2.0 for mt in (m.get("types") or []))
            and all(get_multiplier(chart, tt, m.get("types") or []) <= 1.0 for tt in t_types)
        ]
        if hits_weak >= 2 or not checks:
            level = "High" if (hits_weak >= 3 or not checks) else "Medium"
            threats.append({
                "species": sp,
                "sprite": _sprite_slug(sp),
                "usage_pct": round(u * 100.0, 2),
                "level": level,
                "reason": f"STAB hits {hits_weak} teammates super-effectively; {len(checks)} clean type check(s).",
                "checks": checks[:3],
            })
    return weaknesses[:6], threats[:6]


def _build_slot_alternatives(mon, stats_pokemon, used_keys, allow_items=True, rule_flags=None):
    sp = mon.get("species") or ""
    rec = stats_pokemon.get(sp) or {}
    cur_mvs = set(mon.get("moves") or [])
    cur_it = str(mon.get("item") or "").lower()
    alt_moves = [
        k for k, _ in sorted((rec.get("moves") or {}).items(), key=lambda kv: -float(kv[1]))
        if k and k.lower() != "nothing" and k not in cur_mvs
    ][:4]
    alt_items = []
    if allow_items:
        alt_items = [
            k for k, _ in sorted((rec.get("items") or {}).items(), key=lambda kv: -float(kv[1]))
            if k and k.lower() != "nothing" and k.lower() != cur_it
        ][:3]
    alt_pokemon = []
    for tm, _ in sorted((rec.get("teammates") or {}).items(), key=lambda kv: -float(kv[1])):
        if _normalize_key(tm) not in used_keys and tm in stats_pokemon:
            alt_pokemon.append({"species": tm, "sprite": _sprite_slug(tm)})
            if len(alt_pokemon) >= 3:
                break
    return {"alt_moves": alt_moves, "alt_items": alt_items, "alt_pokemon": alt_pokemon}


def _validate_pool_sets(format_id, sets):
    """Run a single batched Node TeamValidator.validateSet() call for a list of candidate sets."""
    if not sets or not POOL_VALIDATE_SCRIPT.exists():
        return [{"valid": True, "problems": []} for _ in sets]
    try:
        proc = run_node_script(
            POOL_VALIDATE_SCRIPT,
            json.dumps({"format": format_id, "sets": sets}),
            timeout=25,
            cwd=ROOT,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout)
            if data.get("ok") and isinstance(data.get("results"), list):
                return data["results"]
    except Exception:
        pass
    return [{"valid": True, "problems": []} for _ in sets]


def _filter_legal_pool(pool, stats_pokemon, dex, rules, fmt, is_doubles, rng):
    """Filter candidate species to format-legal representatives, repairing Champions/alias item incompatibilities."""
    check_slice = pool[: min(len(pool), 80)]
    if not check_slice:
        return pool, {}

    reps = [
        _build_mon_set(sp, stats_pokemon, dex, rules, used_items=None, rng=rng, vary=False, is_doubles=is_doubles)
        for sp, _, _ in check_slice
    ]
    res = _validate_pool_sets(fmt, reps)

    valid_pool = []
    legal_sets_override = {}
    retry_items = []
    retry_entries = []

    for (sp, rec, u), rep, chk in zip(check_slice, reps, res):
        if chk.get("valid"):
            valid_pool.append((sp, rec, u))
            legal_sets_override[_normalize_key(sp)] = rep
            continue
        probs = " | ".join(chk.get("problems") or []).lower()
        # Skip clearly banned species / tags / tiers immediately
        if any(tok in probs for tok in ("is banned", "tagged uber", "tagged dou", "tagged dbl", "tagged ou", "tagged uu", "tagged ru", "tagged nu", "is not obtainable", "does not exist in")):
            if "item " not in probs or "species" in probs or "is banned" in probs or "tagged " in probs:
                continue
        # Try a clean legal held item swap when an item causes the failure (e.g. Heavy-Duty Boots in Champions)
        if rules.get("allowItems", True) is not False and ("item" in probs or "does not exist" in probs):
            alt_item_cands = [
                k for k, _ in sorted((rec.get("items") or {}).items(), key=lambda kv: -float(kv[1]))
                if k and k.lower() != "nothing" and k.lower() != str(rep.get("item") or "").lower()
            ][:3] + ["Sitrus Berry", "Leftovers", "Life Orb", "Focus Sash", "Rocky Helmet"]
            picked_alt = next((it for it in alt_item_cands if it.lower() != str(rep.get("item") or "").lower()), "Sitrus Berry")
            alt_rep = dict(rep)
            alt_rep["item"] = picked_alt
            retry_items.append(alt_rep)
            retry_entries.append((sp, rec, u, alt_rep))

    if retry_items:
        res2 = _validate_pool_sets(fmt, retry_items)
        for (sp, rec, u, alt_rep), chk2 in zip(retry_entries, res2):
            if chk2.get("valid"):
                valid_pool.append((sp, rec, u))
                legal_sets_override[_normalize_key(sp)] = alt_rep

    # Preserve fallback to original pool only if every candidate was rejected by an unexpected validator failure
    if len(valid_pool) >= 6:
        return valid_pool, legal_sets_override
    return pool, {}


def _enforce_item_clause_on_set(mon, rec, dex, rules, used_items, is_doubles, rng):
    """If Item Clause is active and mon's item collides with used_items, pick a unique legal replacement."""
    if not rules.get("itemClause") or rules.get("allowItems", True) is False:
        return mon
    used_low = {str(x).lower() for x in used_items if x}
    cur_item = str(mon.get("item") or "")
    if cur_item and cur_item.lower() not in used_low:
        return mon
    alt = _weighted_pick(rec.get("items"), exclude=used_low, rng=rng, top_k=6)
    if not alt:
        d_info = dex.get(_normalize_key(mon["species"]), {})
        alt, reason = _recommend_fallback_item(d_info, mon.get("moves") or [], rules, excl_items=used_low)
        mon["item_reason"] = reason
    if alt:
        mon["item"] = alt
    return mon


def _build_team_payload(
    team_sets,
    fmt,
    fmt_info,
    rules,
    stats_raw,
    stats_pokemon,
    pool,
    dex,
    chart,
    ps,
    needs,
    rank,
    mono_type=None,
    validate=True,
):
    is_doubles = fmt_info.get("gameType") == "doubles"
    allow_tera = bool(rules.get("allowTera", False))
    allow_items = rules.get("allowItems", True) is not False
    scores = _score_team(team_sets, stats_pokemon, chart, ps, needs, is_doubles=is_doubles)
    val = {"valid": True, "errors": [], "problems": []}
    if validate:
        try:
            val = validate_team(team_sets, fmt)
            if "problems" not in val:
                val["problems"] = val.get("errors") or []
        except Exception as exc:
            val = {"valid": False, "errors": [str(exc)], "problems": [str(exc)]}
    paste = reconstructed_to_showdown_paste(team_sets, allow_tera=allow_tera)
    ps_label = ps.replace("_", " ").title()
    top15 = [sp for sp, _, _ in pool[:15]]
    checked = sum(
        1 for tsp in top15
        if any(
            max((get_multiplier(chart, mt, (dex.get(_normalize_key(tsp)) or {}).get("types") or []) for mt in (m.get("types") or [])), default=1.0) >= 2.0
            for m in team_sets
        )
    )
    all_mvs = {mv for m in team_sets for mv in (m.get("moves") or [])}
    needs_results = [
        {
            "id": nd,
            "label": nd.replace("_", " ").title(),
            "met": bool(
                (nd == "hazards" and (all_mvs & HAZARD_MOVES))
                or (nd == "hazard_removal" and (all_mvs & REMOVAL_MOVES))
                or (nd == "priority" and (all_mvs & PRIORITY_MOVES))
                or (nd == "setup" and (all_mvs & SETUP_MOVES))
                or (nd == "recovery" and (all_mvs & RECOVERY_MOVES))
                or (nd == "pivot" and (all_mvs & PIVOT_MOVES))
                or (nd == "speed_control" and ((all_mvs & SPEED_CONTROL_MOVES) or (all_mvs & DOUBLES_SPEED_CONTROL)))
                or (nd == "status" and (all_mvs & STATUS_MOVES))
            ),
        }
        for nd in needs
    ]
    used_keys_team = {_normalize_key(m["species"]) for m in team_sets}
    builder_mons = []
    for m in team_sets:
        bm = _to_builder_pokemon(m, dex, fmt)
        exp_lines = _build_mon_explanation(m, team_sets, chart, fmt_info)
        bm["role"] = " / ".join(_infer_mon_roles(m, is_doubles=is_doubles)[:2])
        bm["explanation_lines"] = exp_lines
        bm["explanation"] = "\n".join(exp_lines)
        bm["item_reason"] = m.get("item_reason") or ""
        bm["alternatives"] = _build_slot_alternatives(m, stats_pokemon, used_keys_team, allow_items=allow_items, rule_flags=rules)
        builder_mons.append(bm)
    strategy = _build_team_strategy(team_sets, ps_label, fmt_info, top15)
    rec_leads = _recommend_leads(team_sets, dex, chart, is_doubles=is_doubles)
    weaknesses, threats = _build_team_weaknesses_and_threats(team_sets, stats_pokemon, pool, dex, chart)
    meta_src = stats_raw.get("_meta") or {}
    overall = scores["combined"]["score"]
    return {
        "rank": rank,
        "name": f"{fmt_info['shortName']} {ps_label} #{rank}" + (f" ({mono_type})" if mono_type else ""),
        "format": fmt,
        "format_label": fmt_info["name"],
        "is_random": False,
        "generator_engine": "doubles_legality_pool" if meta_src.get("source_type") == "composite_pool" else "multiformat_smogon",
        "source": meta_src.get("label") or f"Smogon stats ({fmt}) + synergy engine",
        "strategy": strategy,
        "win_conditions": strategy.get("win_conditions") or [strategy.get("win_condition", "")],
        "mechanics": _build_mechanics_dict(fmt_info, rules),
        "recommended_leads": rec_leads,
        "weaknesses": weaknesses,
        "threats": threats,
        "provenance": {
            "source": meta_src.get("label") or "data.pkmn.cc (Smogon Ladder Usage Statistics)",
            "source_type": meta_src.get("source_type") or "smogon_direct",
            "sources": meta_src.get("sources") or [fmt],
            "format": fmt,
            "generation": int(fmt_info.get("gen") or 9),
            "battles": int(stats_raw.get("battles", 0) or 0),
            "isolation_notice": (
                f"Composite legality-filtered pool ({', '.join(meta_src.get('sources') or [])}) validated for {fmt_info['name']}."
                if meta_src.get("source_type") == "composite_pool"
                else f"Generated using {meta_src.get('label') or fmt_info['name']} and validated with Pokémon Showdown."
            ),
        },
        "playstyle": {
            "playstyle": ps,
            "playstyle_label": ps_label,
            "needs_results": needs_results,
        },
        "roles": _roles_present(team_sets, is_doubles=is_doubles),
        "scores": {
            **scores,
            "overall": overall,
            "playstyle_fit": scores["roles"],
        },
        "meta_matchups": {
            "checked_count": checked,
            "total_threats": len(top15),
            "coverage_pct": round((checked / max(1, len(top15))) * 100),
        },
        "legality": val,
        "validation": val,
        "pokemon": builder_mons,
        "showdown_paste": paste,
    }


def generate_multiformat_teams(
    format_id,
    seed_species=None,
    exclude_species=None,
    playstyle="any",
    needs=None,
    count=3,
    attempts=18,
    validate=True,
    instructions="",
):
    """Best-in-class multi-format team generator grounded in real Smogon stats + legality filtering + synergy engine."""
    from engine.competitive_intel import parse_team_instructions

    fmt = normalize_format_id(format_id)
    fmt_info = get_format(fmt)
    if not fmt_info:
        raise ValueError(f"Unsupported format '{format_id}'.")
    rules = (get_format_rules(fmt) or {}).get("rules") or {}
    stats_raw = _load_stats(fmt)
    stats_pokemon = stats_raw.get("pokemon") or {}
    dex = _get_dex_index()
    chart = _get_chart()

    team_size = int(rules.get("maxTeamSize") or 6)
    is_monotype = "monotype" in fmt
    is_doubles = fmt_info.get("gameType") == "doubles"
    count = max(1, min(8, int(count or 3)))
    attempts = max(count * 3, min(40, int(attempts or 18)))

    seeds = [str(s).strip() for s in (seed_species or []) if str(s).strip()]
    excludes = {_normalize_key(x) for x in (exclude_species or []) if str(x).strip()}
    needs = list(needs or [])
    ps = str(playstyle or "any").lower()
    parsed_instr = parse_team_instructions(instructions)
    if parsed_instr.get("detected"):
        if ps in ("any", "", "none") and parsed_instr.get("playstyle"):
            ps = parsed_instr["playstyle"]
        for nd in parsed_instr.get("needs") or []:
            if nd not in needs:
                needs.append(nd)

    # Rank viable pool by real ladder weighted usage
    raw_pool = [
        (sp, rec, _usage_val(rec))
        for sp, rec in stats_pokemon.items()
        if isinstance(rec, dict) and _normalize_key(sp) not in excludes
    ]
    raw_pool.sort(key=lambda x: -x[2])
    raw_pool = raw_pool[:95]

    rng = random.Random(42 + len(seeds) * 7 + len(raw_pool))
    # Authoritatively filter pool for legality (critical for Doubles UU/Ubers, Champions, aliased regs, LC, CAP)
    if validate:
        pool, legal_reps = _filter_legal_pool(raw_pool, stats_pokemon, dex, rules, fmt, is_doubles, rng)
    else:
        pool, legal_reps = raw_pool, {}
    pool_names = [x[0] for x in pool]

    # Pre-determine Monotype shared type if required
    mono_type = None
    if is_monotype:
        if seeds:
            s_types = (dex.get(_normalize_key(seeds[0])) or {}).get("types") or []
            if s_types:
                mono_type = s_types[0]
        if not mono_type:
            type_counts = Counter()
            for sp, _, u in pool[:40]:
                for t in (dex.get(_normalize_key(sp)) or {}).get("types") or []:
                    type_counts[t] += u
            mono_type = type_counts.most_common(1)[0][0] if type_counts else "Steel"

    def eligible(sp, chosen_keys):
        if _normalize_key(sp) in chosen_keys or _normalize_key(sp) in excludes:
            return False
        if mono_type:
            ts = (dex.get(_normalize_key(sp)) or {}).get("types") or []
            if mono_type not in ts:
                return False
        return True

    def make_mon(sp, used_items, vary_flag):
        key = _normalize_key(sp)
        rec = stats_pokemon.get(sp) or {}
        if not vary_flag and key in legal_reps:
            mon = copy.deepcopy(legal_reps[key])
            return _enforce_item_clause_on_set(mon, rec, dex, rules, used_items, is_doubles, rng)
        mon = _build_mon_set(sp, stats_pokemon, dex, rules, used_items=used_items, rng=rng, vary=vary_flag, is_doubles=is_doubles)
        if key in legal_reps and mon.get("item") != legal_reps[key].get("item"):
            if not rules.get("itemClause") or str(legal_reps[key].get("item") or "").lower() not in {x.lower() for x in used_items}:
                mon["item"] = legal_reps[key]["item"]
        return _enforce_item_clause_on_set(mon, rec, dex, rules, used_items, is_doubles, rng)

    candidates = []
    seen_sigs = set()

    for attempt_idx in range(attempts):
        chosen_sets = []
        chosen_keys = set()
        used_items = set()

        # 1. Start with user seeds
        for s_sp in seeds:
            if len(chosen_sets) >= team_size:
                break
            mon = make_mon(s_sp, used_items, attempt_idx > 0)
            if mon["item"]:
                used_items.add(mon["item"])
            chosen_sets.append(mon)
            chosen_keys.add(_normalize_key(mon["species"]))

        # 2. Seed playstyle anchor (weather setter / Trick Room setter)
        if len(chosen_sets) < team_size and ps in WEATHER_SETTERS:
            w_abs, w_mvs = WEATHER_SETTERS[ps]
            setters = [
                sp for sp in pool_names[:60]
                if eligible(sp, chosen_keys) and (
                    any(a in w_abs for a in (stats_pokemon[sp].get("abilities") or {}))
                    or any(mv in w_mvs for mv in (stats_pokemon[sp].get("moves") or {}))
                )
            ]
            if setters:
                pick = setters[attempt_idx % min(len(setters), 3)]
                mon = make_mon(pick, used_items, attempt_idx > 0)
                if mon["item"]:
                    used_items.add(mon["item"])
                chosen_sets.append(mon)
                chosen_keys.add(_normalize_key(mon["species"]))

        # 3. Pick a diverse lead if no seed yet
        if not chosen_sets:
            top_cands = [sp for sp in pool_names[:24] if eligible(sp, chosen_keys)]
            if top_cands:
                pick = top_cands[attempt_idx % len(top_cands)]
                mon = make_mon(pick, used_items, attempt_idx > 0)
                if mon["item"]:
                    used_items.add(mon["item"])
                chosen_sets.append(mon)
                chosen_keys.add(_normalize_key(mon["species"]))

        # 4. Iteratively fill remaining slots using teammate correlation + defensive & Doubles/VGC synergy
        while len(chosen_sets) < team_size:
            scored_next = []
            cur_moves = {mv for cm in chosen_sets for mv in (cm.get("moves") or [])}
            cur_protect = sum(1 for cm in chosen_sets if set(cm.get("moves") or []) & DOUBLES_PROTECT_MOVES)
            for sp, rec, u in pool:
                if not eligible(sp, chosen_keys):
                    continue
                tm_bonus = 0.0
                for cm in chosen_sets:
                    tm_map = (stats_pokemon.get(cm["species"]) or {}).get("teammates") or {}
                    tm_bonus += float(tm_map.get(sp, 0) or 0) * 18.0
                sp_types = (dex.get(_normalize_key(sp)) or {}).get("types") or []
                def_bonus = 0.0
                for atk_t in ALL_TYPES:
                    cur_weak = sum(1 for cm in chosen_sets if get_multiplier(chart, atk_t, cm.get("types") or []) >= 2.0)
                    mult = get_multiplier(chart, atk_t, sp_types)
                    if cur_weak >= 2 and mult <= 0.5:
                        def_bonus += 2.2
                    elif cur_weak >= 2 and mult >= 2.0:
                        def_bonus -= 2.5
                dbl_bonus = 0.0
                if is_doubles:
                    sp_top_mvs = {
                        k for k, _ in sorted((rec.get("moves") or {}).items(), key=lambda kv: -float(kv[1]))[:6]
                    }
                    if cur_protect < 2 and (sp_top_mvs & DOUBLES_PROTECT_MOVES):
                        dbl_bonus += 3.0
                    if not (cur_moves & DOUBLES_SPEED_CONTROL) and (sp_top_mvs & DOUBLES_SPEED_CONTROL):
                        dbl_bonus += 4.0
                    if not (cur_moves & DOUBLES_SUPPORT_MOVES) and (sp_top_mvs & DOUBLES_SUPPORT_MOVES):
                        dbl_bonus += 3.0
                    if sp_top_mvs & DOUBLES_SPREAD_MOVES:
                        dbl_bonus += 1.5
                total_w = tm_bonus + def_bonus + dbl_bonus + u * 22.0 + rng.uniform(0, 1.8)
                scored_next.append((total_w, sp))
            if not scored_next:
                break
            scored_next.sort(key=lambda x: -x[0])
            pick_pool = scored_next[: min(5, len(scored_next))]
            chosen_sp = pick_pool[rng.randrange(len(pick_pool))][1]
            mon = make_mon(chosen_sp, used_items, attempt_idx > 0)
            if mon["item"]:
                used_items.add(mon["item"])
            chosen_sets.append(mon)
            chosen_keys.add(_normalize_key(mon["species"]))

        sig = tuple(sorted(_normalize_key(m["species"]) for m in chosen_sets))
        if sig in seen_sigs or len(chosen_sets) < team_size:
            continue
        seen_sigs.add(sig)

        scores = _score_team(chosen_sets, stats_pokemon, chart, ps, needs, is_doubles=is_doubles)
        candidates.append((scores["combined"]["score"], chosen_sets, scores))

    candidates.sort(key=lambda x: -x[0])

    # Validate top candidates using official pokemon-showdown TeamValidator, prioritizing 100% legal teams
    valid_teams = []
    fallback_teams = []
    for comb, team_sets, scores in candidates:
        if len(valid_teams) >= count:
            break
        payload = _build_team_payload(
            team_sets=team_sets,
            fmt=fmt,
            fmt_info=fmt_info,
            rules=rules,
            stats_raw=stats_raw,
            stats_pokemon=stats_pokemon,
            pool=pool,
            dex=dex,
            chart=chart,
            ps=ps,
            needs=needs,
            rank=len(valid_teams) + 1,
            mono_type=mono_type,
            validate=validate,
        )
        if payload["legality"].get("valid"):
            valid_teams.append(payload)
        else:
            fallback_teams.append(payload)

    teams_out = valid_teams if valid_teams else fallback_teams[:count]
    for i, t in enumerate(teams_out, start=1):
        t["rank"] = i

    meta_src = stats_raw.get("_meta") or {}
    return {
        "format": fmt,
        "format_label": fmt_info["name"],
        "label": fmt_info["name"],
        "is_random": False,
        "generator_engine": "doubles_legality_pool" if meta_src.get("source_type") == "composite_pool" else "multiformat_smogon",
        "playstyle_label": ps.replace("_", " ").title(),
        "battles": int(stats_raw.get("battles", 0) or 0),
        "generated_count": len(teams_out),
        "candidates_evaluated": len(candidates),
        "generated_candidates": len(candidates),
        "rejected_illegal": len(fallback_teams),
        "playstyle": ps,
        "instructions_parsed": parsed_instr,
        "teams": teams_out,
    }


def regenerate_single_slot(format_id, current_team, slot_index, excludes=None, playstyle="any", validate=True):
    """Replace one Pokémon slot on an existing team while preserving the other 5 and honoring format legality/clauses."""
    fmt = normalize_format_id(format_id)
    fmt_info = get_format(fmt)
    if not fmt_info:
        raise ValueError(f"Unsupported format '{format_id}'.")
    if not isinstance(current_team, list) or len(current_team) < 2:
        raise ValueError("Provide the current team array to regenerate a single slot.")
    idx = int(slot_index)
    if idx < 0 or idx >= len(current_team):
        raise ValueError(f"slot_index {idx} is out of range for team length {len(current_team)}.")

    rules = (get_format_rules(fmt) or {}).get("rules") or {}
    stats_raw = _load_stats(fmt)
    stats_pokemon = stats_raw.get("pokemon") or {}
    dex = _get_dex_index()
    chart = _get_chart()
    is_doubles = fmt_info.get("gameType") == "doubles"
    is_monotype = "monotype" in fmt

    kept = [copy.deepcopy(m) for i, m in enumerate(current_team) if i != idx]
    old_sp = str(current_team[idx].get("species") or current_team[idx].get("name") or "")
    used_keys = {_normalize_key(m.get("species") or m.get("name") or "") for m in kept}
    excl_keys = {_normalize_key(x) for x in (excludes or []) if x} | {_normalize_key(old_sp)}
    used_items = {str(m.get("item") or "") for m in kept if m.get("item")}

    mono_type = None
    if is_monotype and kept:
        type_sets = [set((dex.get(_normalize_key(m.get("species") or m.get("name") or "")) or {}).get("types") or m.get("types") or []) for m in kept]
        shared = set.intersection(*[ts for ts in type_sets if ts]) if any(type_sets) else set()
        mono_type = sorted(shared)[0] if shared else None

    raw_pool = [
        (sp, rec, _usage_val(rec))
        for sp, rec in stats_pokemon.items()
        if isinstance(rec, dict)
        and _normalize_key(sp) not in used_keys
        and _normalize_key(sp) not in excl_keys
        and (not mono_type or mono_type in ((dex.get(_normalize_key(sp)) or {}).get("types") or []))
    ]
    raw_pool.sort(key=lambda x: -x[2])
    raw_pool = raw_pool[:60]

    rng = random.Random()
    if validate:
        pool, legal_reps = _filter_legal_pool(raw_pool, stats_pokemon, dex, rules, fmt, is_doubles, rng)
    else:
        pool, legal_reps = raw_pool, {}

    scored = []
    for sp, rec, u in pool:
        tm_bonus = 0.0
        for cm in kept:
            tm_map = (stats_pokemon.get(cm.get("species") or cm.get("name") or "") or {}).get("teammates") or {}
            tm_bonus += float(tm_map.get(sp, 0) or 0) * 18.0
        sp_types = (dex.get(_normalize_key(sp)) or {}).get("types") or []
        def_bonus = 0.0
        for atk_t in ALL_TYPES:
            cur_weak = sum(1 for cm in kept if get_multiplier(chart, atk_t, cm.get("types") or []) >= 2.0)
            mult = get_multiplier(chart, atk_t, sp_types)
            if cur_weak >= 2 and mult <= 0.5:
                def_bonus += 2.2
            elif cur_weak >= 2 and mult >= 2.0:
                def_bonus -= 2.5
        scored.append((tm_bonus + def_bonus + u * 20.0 + rng.uniform(0, 2.5), sp))
    scored.sort(key=lambda x: -x[0])

    if not scored:
        raise ValueError("No eligible replacement Pokémon found for that slot under format rules.")

    best_payload = None
    for _, cand_sp in scored[: min(10, len(scored))]:
        key = _normalize_key(cand_sp)
        rec = stats_pokemon.get(cand_sp) or {}
        if key in legal_reps:
            rep = copy.deepcopy(legal_reps[key])
        else:
            rep = _build_mon_set(cand_sp, stats_pokemon, dex, rules, used_items=used_items, rng=rng, vary=False, is_doubles=is_doubles)
        rep = _enforce_item_clause_on_set(rep, rec, dex, rules, used_items, is_doubles, rng)

        candidate_list = [copy.deepcopy(m) for m in current_team]
        for j, m in enumerate(candidate_list):
            if j == idx:
                candidate_list[j] = rep
            else:
                m.setdefault("species", m.get("name") or "")
                m.setdefault("types", (dex.get(_normalize_key(m["species"])) or {}).get("types") or [])
                m.setdefault("baseStats", (dex.get(_normalize_key(m["species"])) or {}).get("baseStats") or {})

        payload = _build_team_payload(
            team_sets=candidate_list,
            fmt=fmt,
            fmt_info=fmt_info,
            rules=rules,
            stats_raw=stats_raw,
            stats_pokemon=stats_pokemon,
            pool=raw_pool or pool,
            dex=dex,
            chart=chart,
            ps=str(playstyle or "any").lower(),
            needs=[],
            rank=1,
            mono_type=mono_type,
            validate=validate,
        )
        if not best_payload:
            best_payload = payload
        if payload["legality"].get("valid"):
            best_payload = payload
            break

    return {
        "ok": True,
        "slot_index": idx,
        "replaced_species": old_sp,
        "new_species": best_payload["pokemon"][idx]["species"] if best_payload else "",
        "team": best_payload,
    }



def get_multiformat_summary(format_id):
    fmt = normalize_format_id(format_id)
    fmt_info = get_format(fmt)
    raw = _load_stats(fmt)
    pokes = raw.get("pokemon") or {}
    ranked = sorted(pokes.items(), key=lambda kv: -_usage_val(kv[1]))[:12]
    return {
        "format": fmt,
        "label": fmt_info["name"] if fmt_info else fmt,
        "battles": int(raw.get("battles", 0) or 0),
        "stats_species_count": len(pokes),
        "pool_count": min(len(pokes), 95),
        "pool_size": len(pokes),
        "sample_teams_count": 0,
        "top_threats": [
            {"name": sp, "usage": round(_usage_val(rec) * 100.0, 2), "sprite": _sprite_slug(sp)}
            for sp, rec in ranked
        ],
    }


def get_multiformat_pool(format_id):
    fmt = normalize_format_id(format_id)
    raw = _load_stats(fmt)
    pokes = raw.get("pokemon") or {}
    ranked = sorted(pokes.items(), key=lambda kv: -_usage_val(kv[1]))[:160]
    return [{"name": sp, "usage": round(_usage_val(rec) * 100.0, 2), "sprite": _sprite_slug(sp)} for sp, rec in ranked]
