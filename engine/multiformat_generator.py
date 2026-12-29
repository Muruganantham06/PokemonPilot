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


def _get_chart():
    global _CHART
    if _CHART is None:
        with (ROOT / "data" / "type-chart-gen9.json").open("r", encoding="utf-8") as f:
            _CHART = json.load(f)
    return _CHART


LC_CUP_LABELS = {
    "gen4lc": "DPP LC Cup ([Gen 4] LC)",
    "gen8lc": "SWSH LC Cup ([Gen 8] LC)",
    "gen3lc": "ADV LC Cup ([Gen 3] LC)",
    "gen7lc": "SM LC Cup ([Gen 7] LC)",
    "gen5lc": "BW LC Cup ([Gen 5] LC)",
    "gen6lc": "ORAS LC Cup ([Gen 6] LC)",
    "gen9lc": "[Gen 9] LC",
}


def list_generator_formats():
    """Return all verified formats that have real downloaded Smogon usage stats."""
    available = []
    if not STATS_DIR.exists():
        return available
    ids = {p.stem for p in STATS_DIR.glob("*.json")}
    for fmt in list_formats():
        if fmt["id"] in ids:
            label = LC_CUP_LABELS.get(fmt["id"], fmt["name"])
            available.append({
                "id": fmt["id"],
                "label": label,
                "shortName": fmt["shortName"],
                "gen": fmt["gen"],
                "gameType": fmt["gameType"],
                "categories": fmt.get("categories") or [],
            })
    return available


def has_stats_for(format_id):
    fmt = normalize_format_id(format_id)
    return (STATS_DIR / f"{fmt}.json").exists()


def _load_stats(format_id):
    fmt = normalize_format_id(format_id)
    if fmt in _STATS_CACHE:
        return _STATS_CACHE[fmt]
    path = STATS_DIR / f"{fmt}.json"
    if not path.exists():
        raise FileNotFoundError(f"No downloaded Smogon stats found for '{fmt}'.")
    with path.open("r", encoding="utf-8") as f:
        raw = json.load(f)
    _STATS_CACHE[fmt] = raw
    return raw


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
    # Champions formats use evLimit=66 (scale proportionally cleanly)
    total = sum(max(0, int(v)) for v in evs.values())
    if total <= ev_limit or total <= 0:
        return evs
    scaled = {k: max(0, int((int(v) / total) * ev_limit)) for k, v in evs.items()}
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


def _build_mon_set(species, stats_pokemon, dex, rule_flags, used_items=None, rng=None, vary=False):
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
    if vary and len(ranked_moves) > 4:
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


def _score_team(team, stats_pokemon, chart, playstyle, needs):
    """Comprehensive synergy evaluator: teammate correlations + def/off type coverage + role fit + speed."""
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

    # 5. Roles & playstyle alignment
    all_moves = {mv for m in team for mv in (m.get("moves") or [])}
    all_abs = {m.get("ability") for m in team if m.get("ability")}
    role_pts = 50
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


def _roles_present(team):
    mvs = {mv for m in team for mv in (m.get("moves") or [])}
    out = []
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
    if mvs & SPEED_CONTROL_MOVES:
        out.append("Speed Control")
    if mvs & STATUS_MOVES:
        out.append("Status")
    return out


def generate_multiformat_teams(
    format_id,
    seed_species=None,
    exclude_species=None,
    playstyle="any",
    needs=None,
    count=3,
    attempts=18,
    validate=True,
):
    """Best-in-class multi-format team generator grounded in real Smogon stats + teammate graph + TeamValidator."""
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
    allow_tera = bool(rules.get("allowTera", False))
    count = max(1, min(8, int(count or 3)))
    attempts = max(count * 3, min(40, int(attempts or 18)))

    seeds = [str(s).strip() for s in (seed_species or []) if str(s).strip()]
    excludes = {_normalize_key(x) for x in (exclude_species or []) if str(x).strip()}
    needs = list(needs or [])
    ps = str(playstyle or "any").lower()

    # Rank viable pool by real ladder weighted usage
    pool = [
        (sp, rec, _usage_val(rec))
        for sp, rec in stats_pokemon.items()
        if isinstance(rec, dict) and _normalize_key(sp) not in excludes
    ]
    pool.sort(key=lambda x: -x[2])
    pool = pool[:95]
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

    rng = random.Random(42 + len(seeds) * 7 + len(pool))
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
            mon = _build_mon_set(s_sp, stats_pokemon, dex, rules, used_items=used_items, rng=rng, vary=(attempt_idx > 0))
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
                mon = _build_mon_set(pick, stats_pokemon, dex, rules, used_items=used_items, rng=rng, vary=(attempt_idx > 0))
                if mon["item"]:
                    used_items.add(mon["item"])
                chosen_sets.append(mon)
                chosen_keys.add(_normalize_key(mon["species"]))

        # 3. Pick a diverse lead if no seed yet
        if not chosen_sets:
            top_cands = [sp for sp in pool_names[:24] if eligible(sp, chosen_keys)]
            if top_cands:
                pick = top_cands[attempt_idx % len(top_cands)]
                mon = _build_mon_set(pick, stats_pokemon, dex, rules, used_items=used_items, rng=rng, vary=(attempt_idx > 0))
                if mon["item"]:
                    used_items.add(mon["item"])
                chosen_sets.append(mon)
                chosen_keys.add(_normalize_key(mon["species"]))

        # 4. Iteratively fill remaining slots using Smogon teammate correlation + defensive synergy
        while len(chosen_sets) < team_size:
            scored_next = []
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
                total_w = tm_bonus + def_bonus + u * 22.0 + rng.uniform(0, 1.8)
                scored_next.append((total_w, sp))
            if not scored_next:
                break
            scored_next.sort(key=lambda x: -x[0])
            pick_pool = scored_next[: min(5, len(scored_next))]
            chosen_sp = pick_pool[rng.randrange(len(pick_pool))][1]
            mon = _build_mon_set(chosen_sp, stats_pokemon, dex, rules, used_items=used_items, rng=rng, vary=(attempt_idx > 0))
            if mon["item"]:
                used_items.add(mon["item"])
            chosen_sets.append(mon)
            chosen_keys.add(_normalize_key(mon["species"]))

        sig = tuple(sorted(_normalize_key(m["species"]) for m in chosen_sets))
        if sig in seen_sigs or len(chosen_sets) < team_size:
            continue
        seen_sigs.add(sig)

        scores = _score_team(chosen_sets, stats_pokemon, chart, ps, needs)
        candidates.append((scores["combined"]["score"], chosen_sets, scores))

    candidates.sort(key=lambda x: -x[0])

    # Validate top candidates using official pokemon-showdown TeamValidator
    teams_out = []
    for idx, (comb, team_sets, scores) in enumerate(candidates):
        if len(teams_out) >= count:
            break
        val = {"valid": True, "errors": []}
        if validate:
            try:
                val = validate_team(team_sets, fmt)
            except Exception as exc:
                val = {"valid": False, "errors": [str(exc)]}
        paste = reconstructed_to_showdown_paste(team_sets, allow_tera=allow_tera)
        ps_label = ps.replace("_", " ").title()
        # Real meta matchup count against top 15 threats of this format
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
                    or (nd == "speed_control" and (all_mvs & SPEED_CONTROL_MOVES))
                    or (nd == "status" and (all_mvs & STATUS_MOVES))
                ),
            }
            for nd in needs
        ]
        overall = scores["combined"]["score"]
        teams_out.append({
            "rank": len(teams_out) + 1,
            "name": f"{fmt_info['shortName']} {ps_label} #{len(teams_out) + 1}" + (f" ({mono_type})" if mono_type else ""),
            "format": fmt,
            "format_label": fmt_info["name"],
            "source": f"Smogon stats ({fmt}) + synergy engine",
            "playstyle": {
                "playstyle": ps,
                "playstyle_label": ps_label,
                "needs_results": needs_results,
            },
            "roles": _roles_present(team_sets),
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
            "pokemon": [_to_builder_pokemon(m, dex, fmt) for m in team_sets],
            "showdown_paste": paste,
        })

    return {
        "format": fmt,
        "format_label": fmt_info["name"],
        "playstyle_label": ps.replace("_", " ").title(),
        "battles": int(stats_raw.get("battles", 0) or 0),
        "generated_count": len(teams_out),
        "candidates_evaluated": len(candidates),
        "playstyle": ps,
        "teams": teams_out,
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
