"""Team Laboratory: transparent 8-category evaluation, Regenerate-One-Pokémon
solver, advanced Threat Analyzer, Learning Mode explanations, and two-team
uncertainty-aware Matchup Simulator.

Uses existing PokémonPilot data, format rules, Smogon usage stats, and the
shared @smogon/calc damage engine. Never produces unexplained arbitrary scores.
"""

import copy
from collections import Counter

from engine.competitive_intel import (
    ALL_TYPES,
    _format_provenance,
    _get_chart,
    _is_item_legal,
    _load_raw_stats,
    _usage_val,
    get_item_icon_num,
    get_learning_concepts,
    get_species_intel,
)
from engine.damage_engine import calculate_moves as calc_moves
from engine.data_engine import parse_showdown_team_paste
from engine.format_registry import get_format, get_format_rules, normalize_format_id
from engine.generator_service import _get_dex_index, _normalize_key, _sprite_slug
from engine.multiformat_generator import _build_mon_set, _infer_mon_roles, _recommend_leads
from engine.speed_evaluator import calculate_speed, get_item_speed, get_nature_data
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
from engine.generator_service import DEX_FILE, load_json

_NATURES_CACHE = None


def _get_natures():
    global _NATURES_CACHE
    if _NATURES_CACHE is None:
        _NATURES_CACHE = get_nature_data(load_json(DEX_FILE))
    return _NATURES_CACHE


def _parse_team_input(team_input, fmt):
    if isinstance(team_input, str):
        parsed = parse_showdown_team_paste(team_input, format_id=fmt)
        return parsed if isinstance(parsed, list) else []
    if isinstance(team_input, list):
        return copy.deepcopy(team_input)
    return []


def _enrich_team(team_raw, fmt):
    dex = _get_dex_index()
    natures = _get_natures()
    rules = (get_format_rules(fmt) or {}).get("rules") or {}
    default_lv = min(int(rules.get("adjustLevel") or rules.get("defaultLevel") or 100), int(rules.get("maxLevel") or 100))
    enriched = []
    for raw in team_raw:
        if not isinstance(raw, dict):
            continue
        sp = str(raw.get("species") or raw.get("name") or "").strip()
        if not sp:
            continue
        info = dex.get(_normalize_key(sp), {})
        canon = info.get("name") or sp
        types = raw.get("types") or info.get("types") or []
        bs = raw.get("baseStats") or info.get("baseStats") or {}
        evs = raw.get("evs") or {"hp": 0, "atk": 0, "def": 0, "spa": 0, "spd": 0, "spe": 0}
        ivs = raw.get("ivs") or {"hp": 31, "atk": 31, "def": 31, "spa": 31, "spd": 31, "spe": 31}
        nature = raw.get("nature") or "Serious"
        lv = int(raw.get("level") or default_lv)
        item = str(raw.get("item") or "").strip()
        moves = [str(m).strip() for m in (raw.get("moves") or []) if str(m).strip()][:4]
        base_spe = int(bs.get("spe", 70) or 70)
        try:
            raw_spe = calculate_speed(base_spe, evs=evs, nature=nature, level=lv, nature_data=natures)
            eff_spe = get_item_speed(item, raw_spe)
        except Exception:
            raw_spe = base_spe
            eff_spe = base_spe
        mon = {
            **raw,
            "species": canon,
            "name": raw.get("name") or canon,
            "sprite": _sprite_slug(canon),
            "types": types,
            "baseStats": bs,
            "evs": evs,
            "ivs": ivs,
            "nature": nature,
            "level": lv,
            "item": item,
            "item_icon": get_item_icon_num(item),
            "ability": raw.get("ability") or "",
            "teraType": raw.get("teraType") or raw.get("tera") or "",
            "moves": moves,
            "raw_speed": raw_spe,
            "effective_speed": eff_spe,
        }
        mon["roles"] = _infer_mon_roles(mon)
        enriched.append(mon)
    return enriched


def _cat_status(score):
    if score >= 80:
        return "Strong"
    if score >= 62:
        return "Solid"
    if score >= 45:
        return "Needs Attention"
    return "Weak"


def evaluate_team_transparent(team_input, format_id="gen9ou"):
    """Transparent 8-category competitive team evaluation with formulas & missing-info flags."""
    fmt = normalize_format_id(format_id)
    prov = _format_provenance(fmt)
    rules = (get_format_rules(fmt) or {}).get("rules") or {}
    chart = _get_chart()
    dex = _get_dex_index()
    team = _enrich_team(_parse_team_input(team_input, fmt), fmt)

    if not team:
        raise ValueError("Team must include at least 1 valid Pokémon.")

    raw_entry = _load_raw_stats(fmt)
    stats_pokemon = (raw_entry["data"].get("pokemon") or {}) if raw_entry else {}
    all_moves = {mv for m in team for mv in m["moves"]}
    n = len(team)

    missing_global = []
    if n < int(rules.get("maxTeamSize") or 6):
        missing_global.append(f"Team has {n}/{rules.get('maxTeamSize') or 6} Pokémon — scores reflect the partial roster.")
    if any(len(m["moves"]) < 4 for m in team):
        missing_global.append("One or more Pokémon have fewer than 4 moves configured.")
    if any(not m["item"] for m in team) and rules.get("allowItems", True) is not False:
        missing_global.append("One or more Pokémon have no held item set.")

    # 1. Offensive Coverage (STAB + move types)
    stab_types = {t for m in team for t in m["types"]}
    se_stab = [dt for dt in ALL_TYPES if any(get_multiplier(chart, st, [dt]) >= 2.0 for st in stab_types)]
    # Check move types via dex/moves index
    from engine.battle_assistant import _get_moves_index
    mv_idx = _get_moves_index()
    atk_move_types = set(stab_types)
    for mv in all_moves:
        mi = mv_idx.get(_normalize_key(mv))
        if mi and mi.get("category") in ("Physical", "Special"):
            atk_move_types.add(mi.get("type"))
    se_all = [dt for dt in ALL_TYPES if any(get_multiplier(chart, st, [dt]) >= 2.0 for st in atk_move_types)]
    off_score = min(100, round((len(se_stab) / 18.0) * 55 + (len(se_all) / 18.0) * 45))
    off_missing = [] if all_moves else ["No moves entered — evaluated using STAB typing only."]

    # 2. Defensive Coverage & Shared Weaknesses
    shared_weaknesses = []
    resisted_types = 0
    for atk_t in ALL_TYPES:
        weaks = [m["species"] for m in team if get_multiplier(chart, atk_t, m["types"]) >= 2.0]
        resists = [m["species"] for m in team if get_multiplier(chart, atk_t, m["types"]) <= 0.5]
        immunes = [m["species"] for m in team if get_multiplier(chart, atk_t, m["types"]) == 0]
        if resists or immunes:
            resisted_types += 1
        if len(weaks) >= 3 or (len(weaks) >= 2 and not resists and not immunes):
            shared_weaknesses.append({
                "type": atk_t,
                "weak_count": len(weaks),
                "weak_pokemon": weaks,
                "resist_count": len(resists),
                "immune_count": len(immunes),
                "severity": "High" if len(weaks) >= 3 else "Moderate",
            })
    shared_weaknesses.sort(key=lambda w: (-w["weak_count"], w["resist_count"]))
    stack_pen = sum(max(0, w["weak_count"] - 2) * 9 + (5 if (w["resist_count"] == 0 and w["immune_count"] == 0) else 0) for w in shared_weaknesses)
    def_score = max(10, min(100, round((resisted_types / 18.0) * 95 - stack_pen + 5)))

    # 3. Speed Control
    spes = sorted([m["effective_speed"] for m in team], reverse=True)
    top_spe = spes[0]
    has_scarf = any(m["item"].lower() == "choice scarf" for m in team)
    has_prio = bool(all_moves & PRIORITY_MOVES)
    has_sc = bool(all_moves & SPEED_CONTROL_MOVES)
    spe_base = min(55, round((top_spe / 390.0) * 55))
    spe_bonus = (18 if has_scarf else 0) + (15 if has_prio else 0) + (12 if has_sc else 0)
    spe_score = min(100, spe_base + spe_bonus)

    # 4. Hazard Management
    hz_setters = [m["species"] for m in team if set(m["moves"]) & HAZARD_MOVES]
    hz_removers = [m["species"] for m in team if set(m["moves"]) & REMOVAL_MOVES]
    boots_users = [m["species"] for m in team if m["item"].lower() == "heavy-duty boots"]
    hz_score = (38 if hz_setters else 0) + (38 if hz_removers else min(28, len(boots_users) * 14)) + (24 if len(all_moves & HAZARD_MOVES) >= 2 else (12 if hz_setters else 0))
    hz_score = min(100, hz_score)

    # 5. Role Distribution
    unique_roles = sorted({r for m in team for r in m["roles"]})
    key_role_hits = sum(1 for r in ("Hazard Setter", "Hazard Control", "Pivot", "Setup Sweeper", "Defensive Anchor", "Revenge Killer", "Wallbreaker") if r in unique_roles)
    role_score = min(100, round((key_role_hits / 6.0) * 100))

    # 6. Synergy (Smogon teammate co-occurrence when available, plus pivot/defensive pairing)
    pair_scores = []
    stats_pairs = 0
    for i in range(n):
        tm_map = (stats_pokemon.get(team[i]["species"]) or {}).get("teammates") or {}
        for j in range(i + 1, n):
            if team[j]["species"] in tm_map:
                pair_scores.append(min(1.0, float(tm_map[team[j]["species"]]) * 4.5))
                stats_pairs += 1
    pivot_bonus = 18 if (all_moves & PIVOT_MOVES) else 0
    syn_missing = []
    if stats_pairs > 0:
        syn_score = min(100, round((sum(pair_scores) / stats_pairs) * 85 + pivot_bonus + 10))
        syn_formula = f"Average Smogon co-occurrence across {stats_pairs} observed teammate pair(s) + pivot momentum bonus (+{pivot_bonus})."
    else:
        # Honest fallback based solely on type resistance cover between teammates
        covered_pairs = sum(
            1 for i in range(n) for j in range(n)
            if i != j and any(get_multiplier(chart, wt, team[j]["types"]) <= 0.5 for wt in ALL_TYPES if get_multiplier(chart, wt, team[i]["types"]) >= 2.0)
        )
        syn_score = min(100, round((covered_pairs / max(1, n * (n - 1))) * 85 + pivot_bonus))
        syn_formula = "Fallback defensive-type pairing cover + pivot bonus (Smogon teammate stats unavailable for this roster)."
        syn_missing.append("No Smogon teammate co-occurrence stats matched this roster; synergy uses type pairing only.")

    # 7. Win Conditions
    setup_mons = [m["species"] for m in team if set(m["moves"]) & SETUP_MOVES]
    cleaners = [m["species"] for m in team if m["item"].lower() in ("choice scarf", "booster energy") or (set(m["moves"]) & PRIORITY_MOVES)]
    breakers = [m["species"] for m in team if m["item"].lower() in ("choice band", "choice specs", "life orb")]
    wc_score = min(100, (40 if setup_mons else 0) + (30 if cleaners else 0) + (30 if breakers else 0))
    if not setup_mons and not cleaners and not breakers:
        wc_score = 25

    # 8. Matchup Flexibility (mix of phys/spec, recovery, status, Tera/utility)
    phys_atk = sum(1 for m in team if any((mv_idx.get(_normalize_key(mv)) or {}).get("category") == "Physical" for mv in m["moves"]))
    spec_atk = sum(1 for m in team if any((mv_idx.get(_normalize_key(mv)) or {}).get("category") == "Special" for mv in m["moves"]))
    has_rec = bool(all_moves & RECOVERY_MOVES)
    has_status = bool(all_moves & STATUS_MOVES)
    flex_pts = 0
    if phys_atk >= 2 and spec_atk >= 2:
        flex_pts += 35
    elif phys_atk >= 1 and spec_atk >= 1:
        flex_pts += 22
    flex_pts += 25 if has_rec else 0
    flex_pts += 20 if has_status else 0
    flex_pts += 20 if (all_moves & PIVOT_MOVES) else 0
    flex_score = min(100, flex_pts)

    categories = [
        {
            "id": "offensive_coverage",
            "label": "Offensive Coverage",
            "score": off_score,
            "status": _cat_status(off_score),
            "formula": "55% STAB super-effective coverage + 45% total attacking-move super-effective coverage across all 18 types.",
            "evidence": f"STAB hits {len(se_stab)}/18 types SE; all moves hit {len(se_all)}/18 types SE.",
            "missing_info": off_missing,
        },
        {
            "id": "defensive_coverage",
            "label": "Defensive Coverage",
            "score": def_score,
            "status": _cat_status(def_score),
            "formula": "Resist/immunity share across 18 attacking types minus penalties for 3+ stacked weaknesses or uncovered 2+ weaknesses.",
            "evidence": f"Resists/immune to {resisted_types}/18 types; {len(shared_weaknesses)} shared weakness alert(s).",
            "missing_info": [],
        },
        {
            "id": "speed_control",
            "label": "Speed Control",
            "score": spe_score,
            "status": _cat_status(spe_score),
            "formula": "Base effective top Speed (up to 55 pts) + Choice Scarf (+18) + Priority (+15) + Speed-control moves (+12).",
            "evidence": f"Top effective Speed: {top_spe}; Scarf: {'Yes' if has_scarf else 'No'}; Priority: {'Yes' if has_prio else 'No'}; Control: {'Yes' if has_sc else 'No'}.",
            "missing_info": [],
        },
        {
            "id": "hazard_management",
            "label": "Hazard Management",
            "score": hz_score,
            "status": _cat_status(hz_score),
            "formula": "Entry hazard setter (+38) + Removal (+38, or Heavy-Duty Boots fallback up to +28) + multi-hazard bonus (up to +24).",
            "evidence": f"Setters: {', '.join(hz_setters) or 'None'} | Removal: {', '.join(hz_removers) or 'None'} | Boots: {len(boots_users)}.",
            "missing_info": [],
        },
        {
            "id": "role_distribution",
            "label": "Role Distribution",
            "score": role_score,
            "status": _cat_status(role_score),
            "formula": "Share of 6 core competitive roles covered (Setter, Removal, Pivot, Setup, Anchor, Revenge/Breaker).",
            "evidence": f"Roles found: {', '.join(unique_roles) or 'None'}.",
            "missing_info": [],
        },
        {
            "id": "synergy",
            "label": "Synergy",
            "score": syn_score,
            "status": _cat_status(syn_score),
            "formula": syn_formula,
            "evidence": f"{stats_pairs} Smogon pair link(s); Pivots: {sum(1 for m in team if set(m['moves']) & PIVOT_MOVES)}.",
            "missing_info": syn_missing,
        },
        {
            "id": "win_conditions",
            "label": "Win Conditions",
            "score": wc_score,
            "status": _cat_status(wc_score),
            "formula": "Setup sweeper (+40) + Scarf/Booster/Priority cleaner (+30) + Wallbreaker item (+30).",
            "evidence": f"Setup: {', '.join(setup_mons) or 'None'} | Cleaners: {', '.join(cleaners) or 'None'} | Breakers: {', '.join(breakers) or 'None'}.",
            "missing_info": [],
        },
        {
            "id": "matchup_flexibility",
            "label": "Matchup Flexibility",
            "score": flex_score,
            "status": _cat_status(flex_score),
            "formula": "Physical/Special split (+35/+22) + Recovery (+25) + Status (+20) + Pivoting (+20).",
            "evidence": f"Physical attackers: {phys_atk}, Special attackers: {spec_atk}, Recovery: {'Yes' if has_rec else 'No'}, Status: {'Yes' if has_status else 'No'}.",
            "missing_info": [],
        },
    ]

    overall = round(sum(c["score"] for c in categories) / len(categories))

    # ---- ADVANCED THREAT ANALYZER ----
    threats = analyze_threats(team, fmt)

    # ---- ACTIONABLE INDIVIDUAL IMPROVEMENTS ----
    improvements = _build_improvements(team, shared_weaknesses, hz_setters, hz_removers, has_prio, has_scarf, fmt, rules)

    # ---- LEGALITY CHECK ----
    try:
        legality = validate_team(team, fmt)
    except Exception as exc:
        legality = {"valid": False, "errors": [str(exc)]}

    return {
        "provenance": prov,
        "overall_score": overall,
        "overall_label": _cat_status(overall),
        "categories": categories,
        "shared_weaknesses": shared_weaknesses,
        "threats": threats,
        "improvements": improvements,
        "recommended_leads": _recommend_leads(team, dex, chart),
        "legality": legality,
        "missing_info": missing_global,
        "pokemon": team,
        "showdown_paste": reconstructed_to_showdown_paste(team, allow_tera=bool(rules.get("allowTera", False))),
        "learning_concepts": get_learning_concepts()[:6],
    }


def analyze_threats(team, format_id="gen9ou", limit=10):
    """Classify top format threats as reliably / conditionally / poorly handled."""
    fmt = normalize_format_id(format_id)
    chart = _get_chart()
    dex = _get_dex_index()
    raw_entry = _load_raw_stats(fmt)
    pokes = (raw_entry["data"].get("pokemon") or {}) if raw_entry else {}
    ranked = sorted(pokes.items(), key=lambda kv: -_usage_val(kv[1]))[:25]
    if not ranked:
        return []

    natures = _get_natures()
    results = []
    for sp, rec in ranked:
        t_info = dex.get(_normalize_key(sp), {})
        t_types = t_info.get("types") or []
        t_bs = t_info.get("baseStats") or {}
        t_moves = [k for k, _ in sorted((rec.get("moves") or {}).items(), key=lambda kv: -float(kv[1]))][:4]
        t_top_item = max((rec.get("items") or {"": 0}).items(), key=lambda x: x[1])[0] if rec.get("items") else ""
        t_spe = get_item_speed(
            t_top_item,
            calculate_speed(int(t_bs.get("spe", 80) or 80), evs={"spe": 252}, nature="Jolly", level=100, nature_data=natures),
        )
        t_setup = bool(set(t_moves) & SETUP_MOVES)
        t_prio = bool(set(t_moves) & PRIORITY_MOVES)

        # Evaluate each teammate against this threat
        def_checks = []
        off_checks = []
        weak_teammates = []
        for m in team:
            incoming = max((get_multiplier(chart, tt, m["types"]) for tt in t_types), default=1.0)
            outgoing = max((get_multiplier(chart, mt, t_types) for mt in m["types"]), default=1.0)
            if incoming >= 2.0:
                weak_teammates.append(m["species"])
            if incoming <= 0.5 and (outgoing >= 1.0):
                def_checks.append(m["species"])
            if outgoing >= 2.0 and m["effective_speed"] > t_spe:
                off_checks.append(m["species"])

        # Never claim guaranteed handling — classify honestly
        if len(def_checks) >= 1 and (len(off_checks) >= 1 or len(def_checks) >= 2) and len(weak_teammates) <= 2:
            handling = "reliably"
            level = "Low"
        elif def_checks or off_checks:
            handling = "conditionally"
            level = "Medium" if len(weak_teammates) <= 2 else "High"
        else:
            handling = "poorly"
            level = "High"

        tags = []
        if t_setup:
            tags.append("Setup Sweeper")
        if t_spe >= 350:
            tags.append("Speed Threat")
        if t_prio:
            tags.append("Priority User")
        if len(weak_teammates) >= 2:
            tags.append(f"Pressures {len(weak_teammates)} teammates")

        results.append({
            "species": sp,
            "sprite": _sprite_slug(sp),
            "usage_pct": round(_usage_val(rec) * 100.0, 2),
            "types": t_types,
            "threat_level": level,
            "handling": handling,
            "tags": tags or ["Offensive Presence"],
            "threatening_moves": t_moves,
            "weak_teammates": weak_teammates,
            "defensive_responses": def_checks[:3],
            "offensive_responses": off_checks[:3],
            "why": (
                f"{sp} ({'/'.join(t_types)}) pressures {', '.join(weak_teammates) or 'neutral targets'}"
                + (" with setup potential" if t_setup else "")
                + f". Handled {handling} — "
                + ("keep checks healthy before committing." if handling != "poorly" else "no clean resist or faster super-effective answer identified.")
            ),
        })

    order = {"poorly": 0, "conditionally": 1, "reliably": 2}
    results.sort(key=lambda r: (order.get(r["handling"], 3), -r["usage_pct"]))
    return results[:limit]


def _build_improvements(team, shared_weaknesses, hz_setters, hz_removers, has_prio, has_scarf, fmt, rules):
    suggestions = []
    if shared_weaknesses:
        top_w = shared_weaknesses[0]
        # Suggest replacing one contributing weak Pokémon
        culprit_idx = next(
            (i for i, m in enumerate(team) if m["species"] in top_w["weak_pokemon"]),
            0,
        )
        suggestions.append({
            "id": f"weak_{top_w['type'].lower()}",
            "kind": "replace_slot",
            "slot_index": culprit_idx,
            "target_weakness": top_w["type"],
            "title": f"Fix {top_w['type']} Weakness ({top_w['weak_count']} weak Pokémon)",
            "reason": f"{', '.join(top_w['weak_pokemon'])} are all weak to {top_w['type']}. Consider replacing slot #{culprit_idx + 1} ({team[culprit_idx]['species']}) with a {top_w['type']} resist or immunity.",
            "impact": f"Reduces stacked {top_w['type']} vulnerability and improves Defensive Coverage.",
        })
    if not hz_setters:
        suggestions.append({
            "id": "add_hazards",
            "kind": "move_note",
            "slot_index": 0,
            "title": "Add Entry Hazards (Stealth Rock / Spikes)",
            "reason": "No team member carries an entry hazard move, making it harder to punish repeated switches.",
            "impact": "Improves Hazard Management and helps breakers hit OHKO/2HKO thresholds.",
        })
    if not hz_removers:
        suggestions.append({
            "id": "add_removal",
            "kind": "move_note",
            "slot_index": 0,
            "title": "Add Hazard Removal or Heavy-Duty Boots",
            "reason": "No Rapid Spin, Defog, Mortal Spin, or Tidy Up found on this roster.",
            "impact": "Prevents Stealth Rock/Spikes from wearing down your defensive core.",
        })
    if not has_prio and not has_scarf:
        suggestions.append({
            "id": "add_speed_control",
            "kind": "item_or_move",
            "slot_index": 0,
            "title": "Add Priority or Choice Scarf",
            "reason": "Neither priority moves nor Choice Scarf are present to stop +1 Speed sweepers.",
            "impact": "Boosts Speed Control and emergency revenge-killing reliability.",
        })
    return suggestions[:6]


def replace_one_pokemon(team_input, slot_index, format_id="gen9ou", target_weakness=""):
    """Regenerate ONE Pokémon slot while strictly preserving the other five."""
    fmt = normalize_format_id(format_id)
    rules = (get_format_rules(fmt) or {}).get("rules") or {}
    chart = _get_chart()
    dex = _get_dex_index()
    team = _enrich_team(_parse_team_input(team_input, fmt), fmt)
    if len(team) < 2:
        raise ValueError("Team must contain at least 2 Pokémon to replace one slot.")
    idx = int(slot_index)
    if idx < 0 or idx >= len(team):
        raise ValueError(f"slot_index must be between 0 and {len(team) - 1}.")

    before_eval = evaluate_team_transparent(team, fmt)
    removed = team[idx]
    kept = [m for i, m in enumerate(team) if i != idx]
    kept_keys = {_normalize_key(m["species"]) for m in kept} | {_normalize_key(removed["species"])}
    removed_roles = set(removed.get("roles") or [])

    # Determine dominant weakness to address
    if not target_weakness and before_eval["shared_weaknesses"]:
        target_weakness = before_eval["shared_weaknesses"][0]["type"]

    raw_entry = _load_raw_stats(fmt)
    stats_pokemon = (raw_entry["data"].get("pokemon") or {}) if raw_entry else {}
    ranked = sorted(stats_pokemon.items(), key=lambda kv: -_usage_val(kv[1]))[:60]

    candidates = []
    for sp, rec in ranked:
        if _normalize_key(sp) in kept_keys:
            continue
        sp_info = dex.get(_normalize_key(sp), {})
        sp_types = sp_info.get("types") or []
        if not sp_types:
            continue
        # Build legal-leaning set from format stats
        used_items = {m["item"] for m in kept if m.get("item")}
        cand_mon = _build_mon_set(sp, stats_pokemon, dex, rules, used_items=used_items, vary=False)
        cand_roles = set(_infer_mon_roles(cand_mon))

        # Score: role continuity + weakness fix + teammate synergy + usage
        role_overlap = len(removed_roles & cand_roles)
        weak_fix = 0
        if target_weakness:
            mult = get_multiplier(chart, target_weakness, sp_types)
            if mult == 0:
                weak_fix = 28
            elif mult <= 0.5:
                weak_fix = 18
            elif mult >= 2.0:
                weak_fix = -18
        tm_syn = sum(
            float(((stats_pokemon.get(k["species"]) or {}).get("teammates") or {}).get(sp, 0) or 0) * 20.0
            for k in kept
        )
        score = role_overlap * 9 + weak_fix + tm_syn + _usage_val(rec) * 25.0
        candidates.append((score, cand_mon, role_overlap, weak_fix))

    candidates.sort(key=lambda x: -x[0])

    # Deeply evaluate top 5 candidates by recomputing the 8-category evaluation
    recommendations = []
    before_cats = {c["id"]: c["score"] for c in before_eval["categories"]}
    for _, cand_mon, role_overlap, weak_fix in candidates[:5]:
        trial = copy.deepcopy(team)
        trial[idx] = cand_mon
        after_eval = evaluate_team_transparent(trial, fmt)
        after_cats = {c["id"]: c["score"] for c in after_eval["categories"]}
        deltas = {k: after_cats[k] - before_cats[k] for k in before_cats}

        improves = []
        sacrifices = []
        for c in after_eval["categories"]:
            d = deltas[c["id"]]
            if d > 0:
                improves.append(f"{c['label']} (+{d})")
            elif d < 0:
                sacrifices.append(f"{c['label']} ({d})")

        if target_weakness:
            mult = get_multiplier(chart, target_weakness, cand_mon.get("types") or [])
            if mult == 0:
                improves.insert(0, f"Grants {target_weakness} immunity")
            elif mult <= 0.5:
                improves.insert(0, f"Adds {target_weakness} resistance")

        recommendations.append({
            "candidate": {
                **cand_mon,
                "item_icon": get_item_icon_num(cand_mon.get("item")),
                "roles": _infer_mon_roles(cand_mon),
            },
            "overall_before": before_eval["overall_score"],
            "overall_after": after_eval["overall_score"],
            "overall_delta": after_eval["overall_score"] - before_eval["overall_score"],
            "category_deltas": deltas,
            "improves": improves or ["Maintains balanced team structure"],
            "sacrifices": sacrifices or ["No measurable category drop"],
            "shared_weaknesses_after": len(after_eval["shared_weaknesses"]),
            "explanation": (
                f"Replaces {removed['species']} ({', '.join(removed.get('roles') or ['Flex'])}) "
                f"with {cand_mon['species']} ({', '.join(_infer_mon_roles(cand_mon)[:2])}) "
                f"while preserving the other {len(kept)} Pokémon."
            ),
            "team_paste": after_eval["showdown_paste"],
        })

    recommendations.sort(key=lambda r: -r["overall_delta"])
    return {
        "format": fmt,
        "slot_index": idx,
        "removed_pokemon": removed["species"],
        "removed_roles": list(removed_roles),
        "preserved_pokemon": [m["species"] for m in kept],
        "target_weakness": target_weakness or None,
        "before_score": before_eval["overall_score"],
        "replacements": recommendations,
    }


def simulate_team_matchup(team_a_input, team_b_input, format_id="gen9ou", label_a="Your Team", label_b="Opponent Team"):
    """Uncertainty-aware two-team Matchup Simulator using real @smogon/calc damage checks."""
    fmt = normalize_format_id(format_id)
    prov = _format_provenance(fmt)
    chart = _get_chart()
    team_a = _enrich_team(_parse_team_input(team_a_input, fmt), fmt)
    team_b = _enrich_team(_parse_team_input(team_b_input, fmt), fmt)
    if not team_a or not team_b:
        raise ValueError("Both Team A and Team B must contain at least 1 Pokémon.")

    eval_a = evaluate_team_transparent(team_a, fmt)
    eval_b = evaluate_team_transparent(team_b, fmt)

    # Speed order across both teams
    speed_board = sorted(
        [{"side": "A", "label": label_a, "species": m["species"], "sprite": m["sprite"], "speed": m["effective_speed"], "item": m["item"]} for m in team_a]
        + [{"side": "B", "label": label_b, "species": m["species"], "sprite": m["sprite"], "speed": m["effective_speed"], "item": m["item"]} for m in team_b],
        key=lambda r: -r["speed"],
    )

    # Type pressure matrix: how many opposing Pokémon each attacker threatens SE
    a_pressure = sum(
        1 for a in team_a for b in team_b
        if any(get_multiplier(chart, t, b["types"]) >= 2.0 for t in a["types"])
    )
    b_pressure = sum(
        1 for b in team_b for a in team_a
        if any(get_multiplier(chart, t, a["types"]) >= 2.0 for t in b["types"])
    )

    # Key @smogon/calc damage thresholds (top fastest threat from each side vs lead/anchor)
    key_calcs = []
    pairs_to_check = [
        ("A→B", team_a[0], team_b[0]),
        ("B→A", team_b[0], team_a[0]),
    ]
    if len(team_a) > 1 and len(team_b) > 1:
        fastest_a = max(team_a, key=lambda m: m["effective_speed"])
        fastest_b = max(team_b, key=lambda m: m["effective_speed"])
        pairs_to_check.append(("Fastest A→B", fastest_a, team_b[0]))
        pairs_to_check.append(("Fastest B→A", fastest_b, team_a[0]))

    field_cfg = {"gameType": "Doubles" if prov.get("game_type") == "doubles" else "Singles"}
    gen_num = int(prov.get("generation") or 9)
    for tag, atk, dfn in pairs_to_check:
        if not atk.get("moves"):
            continue
        try:
            res = calc_moves(atk, dfn, atk["moves"][:4], generation=gen_num, field=field_cfg)
            rows = res.get("results") or []
            top_mv = max(
                rows,
                key=lambda r: (r.get("damagePercentRange") or [0, 0])[1],
                default=None,
            )
            if top_mv:
                pct_rng = top_mv.get("damagePercentRange") or [0, 0]
                key_calcs.append({
                    "matchup": f"{tag}: {atk['species']} vs {dfn['species']}",
                    "move": top_mv.get("move"),
                    "min_pct": pct_rng[0],
                    "max_pct": pct_rng[1],
                    "ko_chance": top_mv.get("koText") or "",
                    "description": top_mv.get("description") or "",
                })
        except Exception as exc:
            key_calcs.append({
                "matchup": f"{tag}: {atk['species']} vs {dfn['species']}",
                "move": "Unavailable",
                "min_pct": 0,
                "max_pct": 0,
                "ko_chance": str(exc)[:80],
            })

    # Uncertainty-aware difficulty estimate (never guarantees a battle outcome)
    score_diff = eval_a["overall_score"] - eval_b["overall_score"]
    pressure_diff = (a_pressure - b_pressure) * 2.5
    speed_diff = (speed_board[0]["side"] == "A") * 4 - (speed_board[0]["side"] == "B") * 4
    edge = score_diff * 0.55 + pressure_diff + speed_diff
    if edge >= 10:
        difficulty = "Favorable (Estimated)"
    elif edge <= -10:
        difficulty = "Challenging (Estimated)"
    else:
        difficulty = "Even / Skill-Dependent"

    return {
        "provenance": prov,
        "label_a": label_a,
        "label_b": label_b,
        "difficulty_estimate": difficulty,
        "uncertainty_note": (
            "Static matchup projections carry high uncertainty because Terastallization, "
            "switching predictions, unrevealed sets, and RNG cannot be pre-determined. "
            "Use this to prepare game plans, not as a guaranteed battle outcome."
        ),
        "edge_index": round(edge, 1),
        "team_a_eval": {"overall": eval_a["overall_score"], "categories": eval_a["categories"], "leads": eval_a["recommended_leads"]},
        "team_b_eval": {"overall": eval_b["overall_score"], "categories": eval_b["categories"], "leads": eval_b["recommended_leads"]},
        "type_pressure": {"team_a_se_hits": a_pressure, "team_b_se_hits": b_pressure},
        "speed_board": speed_board,
        "key_damage_thresholds": key_calcs,
    }
