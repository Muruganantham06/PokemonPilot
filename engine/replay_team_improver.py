import copy
import json
from collections import Counter
from pathlib import Path

from engine.damage_engine import calculate_moves as smogon_calculate_moves
from engine.data_engine import parse_showdown_team_paste
from engine.format_registry import get_format as reg_get_format, get_format_rules, normalize_format_id
from engine.generator_service import (
    _get_dex_index,
    _normalize_key,
    _sprite_slug,
    _to_builder_pokemon,
)
from engine.offensive_evaluator import OffensiveEvaluator
from engine.speed_evaluator import SpeedEvaluator
from engine.team_analyzer import (
    HAZARD_MOVES,
    PIVOT_MOVES,
    PRIORITY_MOVES,
    RECOVERY_MOVES,
    REMOVAL_MOVES,
    SETUP_MOVES,
    STATUS_MOVES,
    analyze_candidate,
)
from engine.team_evaluator import TeamEvaluator, get_multiplier
from engine.team_reconstructor import _load_format_stats, reconstructed_to_showdown_paste
from engine.team_validator import validate_team as ps_validate_team

_CHART = None


def _get_chart():
    global _CHART
    if _CHART is None:
        p = Path(__file__).resolve().parent.parent / "data" / "type-chart-gen9.json"
        with p.open("r", encoding="utf-8") as f:
            _CHART = json.load(f)
    return _CHART


def _effective_stats_fmt(format_id):
    fmt = normalize_format_id(format_id)
    if _load_format_stats(fmt):
        return fmt
    if "nationaldex" in fmt:
        return "gen9nationaldex"
    if "doubles" in fmt or "vgc" in fmt:
        return "gen9doublesou"
    return "gen9ou"


def _top_key(d, exclude=()):
    if not isinstance(d, dict) or not d:
        return ""
    excl = {str(x).lower() for x in exclude}
    cands = [(k, float(v)) for k, v in d.items() if k and str(k).lower() not in excl and str(k).lower() != "nothing"]
    if not cands:
        return ""
    return max(cands, key=lambda kv: kv[1])[0]


def _parse_spread(spread_str):
    try:
        nat, ev_s = str(spread_str).split(":", 1)
        vals = [int(v) for v in ev_s.split("/")]
        if len(vals) == 6:
            return nat, dict(zip(["hp", "atk", "def", "spa", "spd", "spe"], vals))
    except Exception:
        pass
    return "Serious", {"hp": 0, "atk": 0, "def": 0, "spa": 0, "spd": 0, "spe": 0}


def _build_meta_set(species, stats_map, dex, allow_tera=True, default_lv=100):
    """Build a real Smogon-stats-grounded competitive set for a species."""
    d_info = dex.get(_normalize_key(species), {})
    canon = d_info.get("name") or species
    rec = stats_map.get(canon) or stats_map.get(species) or {}
    abilities = d_info.get("abilities") or {}
    default_ab = next(iter(abilities.values()), "") if isinstance(abilities, dict) else ""

    item = _top_key(rec.get("items"))
    ability = _top_key(rec.get("abilities")) or default_ab
    tera = _top_key(rec.get("teraTypes")) if allow_tera else ""
    if tera == "Nothing":
        tera = ""
    spread_raw = _top_key(rec.get("spreads"))
    nat, evs = _parse_spread(spread_raw) if spread_raw else ("Serious", {"hp": 0, "atk": 0, "def": 0, "spa": 0, "spd": 0, "spe": 0})
    moves_dict = rec.get("moves") or {}
    moves = [
        k for k, _ in sorted(moves_dict.items(), key=lambda kv: -float(kv[1]))
        if k and k.lower() != "nothing"
    ][:4]
    return {
        "species": canon,
        "name": canon,
        "level": default_lv,
        "item": item,
        "ability": ability,
        "nature": nat,
        "evs": evs,
        "ivs": {"hp": 31, "atk": 31, "def": 31, "spa": 31, "spd": 31, "spe": 31},
        "tera": tera if allow_tera else "",
        "teraType": tera if allow_tera else "",
        "moves": moves,
        "sprite": _sprite_slug(canon),
        "types": d_info.get("types") or [],
    }


def _coerce_team(team_or_paste, format_id):
    fmt = normalize_format_id(format_id)
    if isinstance(team_or_paste, str):
        parsed = parse_showdown_team_paste(team_or_paste, format_id=fmt)
        return parsed
    out = []
    for p in team_or_paste or []:
        if isinstance(p, str):
            out.append({"species": p, "name": p, "moves": []})
        elif isinstance(p, dict):
            cp = copy.deepcopy(p)
            sp = cp.get("species") or cp.get("name") or ""
            cp["species"] = sp
            cp["name"] = sp
            out.append(cp)
    return out


def _safe_validate(team, format_id):
    try:
        return ps_validate_team(team, format_id)
    except Exception as exc:
        return {"valid": False, "errors": [str(exc)], "pokemon": []}


def analyze_my_team(team_or_paste, format_id="gen9ou"):
    """Comprehensive analysis of the user's team reusing existing PokémonPilot evaluators."""
    fmt = normalize_format_id(format_id)
    rules_wrap = get_format_rules(fmt) or {}
    rule_flags = rules_wrap.get("rules") or {}
    allow_tera = bool(rule_flags.get("allowTera", False))
    team = _coerce_team(team_or_paste, fmt)
    if not team:
        raise ValueError("Team is empty. Please import a team paste or analyze a replay with Pokémon.")

    dex = _get_dex_index()
    for p in team:
        if not p.get("types"):
            p["types"] = (dex.get(_normalize_key(p["species"])) or {}).get("types") or []

    def_eng = TeamEvaluator()
    off_eng = OffensiveEvaluator()
    spe_fmt = fmt if fmt in ("gen9ou", "gen9nationaldex") else "gen9ou"
    spe_eng = SpeedEvaluator(spe_fmt)

    analyzed = analyze_candidate(
        {"name": "My Team", "format": fmt, "source": "replay_analysis", "pokemon": team},
        def_eng,
        off_eng,
        spe_eng,
        {},
    )
    items_dist = Counter(str(p.get("item") or "None").strip() for p in team)
    abilities_dist = Counter(str(p.get("ability") or "Unknown").strip() for p in team)
    all_moves = {m for p in team for m in (p.get("moves") or []) if m}
    validation = _safe_validate(team, fmt)

    return {
        "format": fmt,
        "allow_tera": allow_tera,
        "team_size": len(team),
        "is_partial": len(team) < int(rule_flags.get("maxTeamSize") or 6),
        "scores": analyzed["scores"],
        "roles": analyzed["role_analysis"]["roles"],
        "uncovered_defensive": analyzed["matchup_analysis"]["uncovered_types"],
        "uncovered_offensive": analyzed["diagnostics"]["uncovered_types"],
        "speed_order": analyzed["speed_analysis"].get("team_speed_order", []),
        "capabilities": {
            "hazards": sorted(all_moves & HAZARD_MOVES),
            "hazard_removal": sorted(all_moves & REMOVAL_MOVES),
            "priority": sorted(all_moves & PRIORITY_MOVES),
            "setup": sorted(all_moves & SETUP_MOVES),
            "recovery": sorted(all_moves & RECOVERY_MOVES),
            "pivots": sorted(all_moves & PIVOT_MOVES),
            "status": sorted(all_moves & STATUS_MOVES),
        },
        "item_distribution": [{"item": k, "count": v} for k, v in items_dist.most_common()],
        "ability_distribution": [{"ability": k, "count": v} for k, v in abilities_dist.most_common()],
        "validation": validation,
        "pokemon": team,
    }


def _score_mon_against_targets(mon_set, target_species_list, dex, chart, mode="balanced"):
    """Score how well a candidate Pokémon handles/pressures target species."""
    m_types = (dex.get(_normalize_key(mon_set["species"])) or {}).get("types") or []
    bs = (dex.get(_normalize_key(mon_set["species"])) or {}).get("baseStats") or {}
    atk_stat = max(int(bs.get("atk", 0) or 0), int(bs.get("spa", 0) or 0))
    bulk_stat = int(bs.get("hp", 0) or 0) + int(bs.get("def", 0) or 0) + int(bs.get("spd", 0) or 0)
    spe_stat = int(bs.get("spe", 0) or 0)
    mv_set = set(mon_set.get("moves") or [])

    score = 0.0
    for tsp in target_species_list:
        t_types = (dex.get(_normalize_key(tsp)) or {}).get("types") or []
        if not t_types:
            continue
        # Defensive resistance vs target's STABs
        worst_incoming = max((get_multiplier(chart, tt, m_types) for tt in t_types), default=1.0)
        if worst_incoming == 0:
            score += 24
        elif worst_incoming <= 0.5:
            score += 14
        elif worst_incoming >= 2.0:
            score -= 12

        # Offensive pressure using candidate's STABs + coverage moves
        best_out = max((get_multiplier(chart, mt, t_types) for mt in m_types), default=1.0)
        if best_out >= 2.0:
            score += 16
        elif best_out <= 0.5:
            score -= 4

    if mode == "offensive":
        score += atk_stat * 0.25 + spe_stat * 0.3 + (12 if mv_set & (SETUP_MOVES | PRIORITY_MOVES) else 0)
    elif mode == "defensive":
        score += bulk_stat * 0.14 + (16 if mv_set & RECOVERY_MOVES else 0) + (10 if mv_set & (HAZARD_MOVES | REMOVAL_MOVES) else 0)
    else:
        score += (atk_stat * 0.12 + spe_stat * 0.12 + bulk_stat * 0.07) + (10 if mv_set & (PIVOT_MOVES | HAZARD_MOVES | REMOVAL_MOVES | RECOVERY_MOVES) else 0)
    return round(score, 2)


def improve_my_team(team_or_paste, format_id="gen9ou", mode="minimal", threats=None, preferred_species=None):
    """Improve the user's team in Mode A (minimal), B (balanced), or C (rebuild)."""
    fmt = normalize_format_id(format_id)
    rules_wrap = get_format_rules(fmt) or {}
    rule_flags = rules_wrap.get("rules") or {}
    allow_tera = bool(rule_flags.get("allowTera", False))
    default_lv = rule_flags.get("adjustLevel") or rule_flags.get("defaultLevel") or 100
    stats_fmt = _effective_stats_fmt(fmt)
    stats_map = _load_format_stats(stats_fmt)
    dex = _get_dex_index()
    chart = _get_chart()

    orig_team = _coerce_team(team_or_paste, fmt)
    if not orig_team:
        raise ValueError("Provide a team paste or Pokémon list to improve.")

    mode = str(mode or "minimal").lower().strip()
    if mode not in ("minimal", "balanced", "rebuild"):
        raise ValueError("Mode must be 'minimal', 'balanced', or 'rebuild'.")

    threat_list = [str(t).strip() for t in (threats or []) if str(t).strip()]
    pref_set = {_normalize_key(s) for s in (preferred_species or []) if str(s).strip()}

    before = analyze_my_team(orig_team, fmt)
    improved = copy.deepcopy(orig_team)
    changes = []

    if mode == "minimal":
        for i, mon in enumerate(improved):
            meta = _build_meta_set(mon["species"], stats_map, dex, allow_tera=allow_tera, default_lv=default_lv)
            diffs = []
            if not mon.get("item") and meta["item"]:
                diffs.append(f"Item: None → {meta['item']}")
                mon["item"] = meta["item"]
            if not mon.get("ability") and meta["ability"]:
                diffs.append(f"Ability: None → {meta['ability']}")
                mon["ability"] = meta["ability"]
            if len([m for m in (mon.get("moves") or []) if m]) < 4 and meta["moves"]:
                existing = [m for m in (mon.get("moves") or []) if m]
                for mv in meta["moves"]:
                    if mv not in existing and len(existing) < 4:
                        existing.append(mv)
                diffs.append(f"Moves filled to 4 using top {stats_fmt} moveset")
                mon["moves"] = existing
            if not any(int(v or 0) > 0 for v in (mon.get("evs") or {}).values()) and any(v > 0 for v in meta["evs"].values()):
                diffs.append(f"Spread: blank → {meta['nature']} ({'/'.join(str(meta['evs'][k]) for k in ('hp','atk','def','spa','spd','spe'))})")
                mon["nature"] = meta["nature"]
                mon["evs"] = meta["evs"]
            if allow_tera and not (mon.get("tera") or mon.get("teraType")) and meta["tera"]:
                diffs.append(f"Tera: None → {meta['tera']}")
                mon["tera"] = meta["tera"]
                mon["teraType"] = meta["tera"]
            if not allow_tera:
                mon["tera"] = ""
                mon["teraType"] = ""

            if diffs:
                changes.append({
                    "slot": i + 1,
                    "action": "optimize_set",
                    "original_set": f"{orig_team[i]['species']}" + (f" @ {orig_team[i].get('item')}" if orig_team[i].get('item') else ""),
                    "improved_set": f"{mon['species']}" + (f" @ {mon.get('item')}" if mon.get('item') else ""),
                    "reason": "; ".join(diffs),
                    "expected_benefit": f"Brings {mon['species']} up to verified {stats_fmt} competitive standard while preserving all 6 species.",
                    "potential_drawback": "Meta spreads may differ from custom surprise tech or specific damage benchmarks.",
                })

    elif mode == "balanced":
        # First optimize missing fields on kept Pokémon, then replace up to 2 weakest-matchup slots
        existing_keys = {_normalize_key(m["species"]) for m in improved}
        for mon in improved:
            meta = _build_meta_set(mon["species"], stats_map, dex, allow_tera=allow_tera, default_lv=default_lv)
            if not mon.get("item") and meta["item"]:
                mon["item"] = meta["item"]
            if not mon.get("ability") and meta["ability"]:
                mon["ability"] = meta["ability"]
            if len([m for m in (mon.get("moves") or []) if m]) < 4 and meta["moves"]:
                mon["moves"] = meta["moves"]
            if not any(int(v or 0) > 0 for v in (mon.get("evs") or {}).values()):
                mon["nature"] = meta["nature"]
                mon["evs"] = meta["evs"]

        targets = threat_list or before["uncovered_defensive"][:3]
        replace_count = min(2, max(1, 6 - len(pref_set))) if len(improved) >= 6 else max(0, 6 - len(improved))

        ranked_pool = sorted(
            stats_map.items(),
            key=lambda kv: -float((kv[1].get("usage") or {}).get("weighted", 0) if isinstance(kv[1].get("usage"), dict) else (kv[1].get("usage") or 0)),
        )[:60]
        candidates = []
        for sp_name, _ in ranked_pool:
            if _normalize_key(sp_name) in existing_keys:
                continue
            cand = _build_meta_set(sp_name, stats_map, dex, allow_tera=allow_tera, default_lv=default_lv)
            cand_score = _score_mon_against_targets(cand, threat_list, dex, chart, mode="balanced")
            candidates.append((cand_score, cand))
        candidates.sort(key=lambda x: -x[0])

        # Fill missing slots first if partial team
        while len(improved) < 6 and candidates:
            _, pick = candidates.pop(0)
            improved.append(pick)
            existing_keys.add(_normalize_key(pick["species"]))
            changes.append({
                "slot": len(improved),
                "action": "fill_slot",
                "original_set": "(Empty slot)",
                "improved_set": f"{pick['species']} @ {pick.get('item', '')}",
                "reason": f"Completed 6-Pokémon roster with top {stats_fmt} synergy pick covering replay threats.",
                "expected_benefit": "Improves matchup stability, role coverage, and legal team completeness.",
                "potential_drawback": "Requires testing in Arena/Showdown to tune exact EV benchmarks.",
            })

        # Replace up to 2 weakest non-preferred slots
        replaceable = [
            (i, _score_mon_against_targets(m, threat_list, dex, chart, mode="balanced"))
            for i, m in enumerate(improved)
            if _normalize_key(m["species"]) not in pref_set
        ]
        replaceable.sort(key=lambda x: x[1])
        swaps = 0
        for idx, old_score in replaceable:
            if swaps >= (2 if len(orig_team) >= 6 else 0) or not candidates:
                break
            best_score, pick = candidates[0]
            if best_score > old_score + 6 or threat_list:
                candidates.pop(0)
                old_sp = improved[idx]["species"]
                improved[idx] = pick
                swaps += 1
                changes.append({
                    "slot": idx + 1,
                    "action": "replace",
                    "original_set": old_sp,
                    "improved_set": f"{pick['species']} @ {pick.get('item', '')}",
                    "reason": f"Stronger matchup against {', '.join(threat_list[:3]) if threat_list else 'uncovered team weaknesses'} (score {best_score} vs {old_score}).",
                    "expected_benefit": "Preserves team core while closing key replay matchup gaps.",
                    "potential_drawback": f"Loses {old_sp}'s specific utility/typing; verify team roles before laddering.",
                })

    else:  # mode == "rebuild"
        built = generate_counter_teams(
            threat_list or [m["species"] for m in orig_team[:3]],
            fmt,
            preferred_species=preferred_species,
        )
        balanced_ct = built["approaches"][1]  # Balanced approach
        improved = balanced_ct["team"]
        changes.append({
            "slot": "1–6",
            "action": "rebuild",
            "original_set": ", ".join(m["species"] for m in orig_team),
            "improved_set": ", ".join(m["species"] for m in improved),
            "reason": "Full competitive rebuild preserving preferred Pokémon (when specified) and optimizing against replay threats.",
            "expected_benefit": "Fresh balanced core tailored to the selected format and identified weaknesses.",
            "potential_drawback": "Changes team playstyle significantly compared to the original 6 Pokémon.",
        })

    after = analyze_my_team(improved, fmt)
    paste = reconstructed_to_showdown_paste(improved, allow_tera=allow_tera)
    return {
        "format": fmt,
        "mode": mode,
        "before_scores": before["scores"],
        "after_scores": after["scores"],
        "changes": changes,
        "improved_team": improved,
        "showdown_paste": paste,
        "validation": after["validation"],
        "stats_source": f"Smogon usage stats ({stats_fmt})" if stats_map else "Local dex fallback",
    }


def analyze_threats(my_team_or_paste, opp_roster=None, format_id="gen9ou"):
    """Identify major offensive, defensive, setup & speed threats with severity scores + calc checks."""
    fmt = normalize_format_id(format_id)
    stats_fmt = _effective_stats_fmt(fmt)
    stats_map = _load_format_stats(stats_fmt)
    dex = _get_dex_index()
    chart = _get_chart()
    rules_wrap = get_format_rules(fmt) or {}
    rule_flags = rules_wrap.get("rules") or {}
    default_lv = rule_flags.get("adjustLevel") or rule_flags.get("defaultLevel") or 100

    my_team = _coerce_team(my_team_or_paste, fmt)
    if not my_team:
        raise ValueError("Team is required for threat analysis.")

    # Candidate threats = observed replay opponents + top meta staples
    threat_pool = {}
    for sp, rec in (opp_roster or {}).items():
        if isinstance(rec, dict):
            threat_pool[sp] = {
                "from_replay": True,
                "kos": int(rec.get("knockouts_scored", 0) or 0),
                "dmg": float(rec.get("damage_dealt_pct", 0.0) or 0.0),
                "moves": list((rec.get("revealed_moves") or {}).keys()),
            }
    top_meta = sorted(
        stats_map.items(),
        key=lambda kv: -float((kv[1].get("usage") or {}).get("weighted", 0) if isinstance(kv[1].get("usage"), dict) else (kv[1].get("usage") or 0)),
    )[:18]
    for sp, _ in top_meta:
        if sp not in threat_pool:
            threat_pool[sp] = {"from_replay": False, "kos": 0, "dmg": 0.0, "moves": []}

    results = []
    calc_used = 0
    for sp, meta_info in threat_pool.items():
        d_info = dex.get(_normalize_key(sp), {})
        t_types = d_info.get("types") or []
        bs = d_info.get("baseStats") or {}
        if not t_types:
            continue
        weak_members = []
        checks = []
        for m in my_team:
            m_types = (dex.get(_normalize_key(m["species"])) or {}).get("types") or []
            if not m_types:
                continue
            inc = max((get_multiplier(chart, tt, m_types) for tt in t_types), default=1.0)
            out = max((get_multiplier(chart, mt, t_types) for mt in m_types), default=1.0)
            if inc >= 2.0:
                weak_members.append(m["species"])
            elif inc <= 0.5 or out >= 2.0:
                checks.append(m["species"])

        severity = min(100, round(
            len(weak_members) * 18
            + (30 if meta_info["kos"] >= 1 else 0)
            + min(25, meta_info["dmg"] * 0.25)
            + max(0, (int(bs.get("spe", 0) or 0) - 90) * 0.35)
            + (12 if not checks else 0)
        ))
        if severity < 25 and not meta_info["from_replay"]:
            continue

        categories = []
        if int(bs.get("spe", 0) or 0) >= 110:
            categories.append("Speed")
        if max(int(bs.get("atk", 0) or 0), int(bs.get("spa", 0) or 0)) >= 115:
            categories.append("Offensive")
        if int(bs.get("hp", 0) or 0) + int(bs.get("def", 0) or 0) + int(bs.get("spd", 0) or 0) >= 290:
            categories.append("Defensive")
        if set(meta_info["moves"]) & SETUP_MOVES:
            categories.append("Setup")
        if set(meta_info["moves"]) & HAZARD_MOVES:
            categories.append("Hazard")
        if not categories:
            categories.append("Matchup")

        calc_sample = None
        if calc_used < 6 and checks:
            check_sp = checks[0]
            atk_moves = meta_info["moves"][:2] or [
                k for k, _ in sorted(((stats_map.get(sp) or {}).get("moves") or {}).items(), key=lambda kv: -float(kv[1]))[:2]
            ]
            if atk_moves:
                calc_used += 1
                try:
                    c_res = smogon_calculate_moves({
                        "gen": int(rules_wrap.get("gen", 9) or 9),
                        "gameType": "Doubles" if rules_wrap.get("gameType") == "doubles" else "Singles",
                        "attacker": {"species": sp, "level": default_lv},
                        "defender": {"species": check_sp, "level": default_lv},
                        "moves": atk_moves,
                    })
                    if not c_res.get("error") and c_res.get("results"):
                        top_r = max(c_res["results"], key=lambda r: float(r.get("maxPercent", 0) or 0))
                        calc_sample = f"{sp} {top_r['move']} vs {check_sp}: {round(top_r['minPercent'])}–{round(top_r['maxPercent'])}%"
                except Exception:
                    pass

        results.append({
            "species": sp,
            "sprite": _sprite_slug(sp),
            "types": t_types,
            "from_replay": meta_info["from_replay"],
            "severity": severity,
            "categories": categories,
            "why_dangerous": (
                f"Scored {meta_info['kos']} KO(s) & {meta_info['dmg']}% damage in replay; "
                if meta_info["from_replay"] else ""
            ) + f"Hits {len(weak_members)} team member(s) super-effectively.",
            "weak_members": weak_members,
            "answers": checks[:3],
            "counterplay": (
                f"Pivot into {', '.join(checks[:2])} and avoid staying in with {', '.join(weak_members[:2])}."
                if checks else "Consider adding a defensive resistance or faster revenge killer."
            ),
            "calc_note": calc_sample,
        })

    results.sort(key=lambda r: (-int(r["from_replay"]), -r["severity"]))
    return {
        "format": fmt,
        "threats": results[:14],
        "stats_source": f"Smogon usage stats ({stats_fmt})" if stats_map else "Local dex only",
    }


def generate_counter_teams(opp_species_or_team, format_id="gen9ou", preferred_species=None):
    """Generate 3 format-validated counter team approaches: Offensive, Balanced, and Defensive."""
    fmt = normalize_format_id(format_id)
    rules_wrap = get_format_rules(fmt) or {}
    rule_flags = rules_wrap.get("rules") or {}
    allow_tera = bool(rule_flags.get("allowTera", False))
    default_lv = rule_flags.get("adjustLevel") or rule_flags.get("defaultLevel") or 100
    stats_fmt = _effective_stats_fmt(fmt)
    stats_map = _load_format_stats(stats_fmt)
    dex = _get_dex_index()
    chart = _get_chart()

    targets = []
    for item in opp_species_or_team or []:
        sp = item.get("species") or item.get("name") if isinstance(item, dict) else str(item)
        if sp and sp.strip():
            targets.append(sp.strip())
    pref_list = [str(s).strip() for s in (preferred_species or []) if str(s).strip()]

    ranked_pool = sorted(
        stats_map.items(),
        key=lambda kv: -float((kv[1].get("usage") or {}).get("weighted", 0) if isinstance(kv[1].get("usage"), dict) else (kv[1].get("usage") or 0)),
    )[:85]
    pool_sets = [_build_meta_set(sp, stats_map, dex, allow_tera=allow_tera, default_lv=default_lv) for sp, _ in ranked_pool]

    approaches = []
    labels = [
        ("offensive", "Offensive Counter Team", "Fast wallbreakers & setup sweepers pressuring opponent weaknesses."),
        ("balanced", "Balanced Counter Team", "Well-rounded core answering opponent threats with hazards, removal & pivots."),
        ("defensive", "Defensive Counter Team", "Bulky walls, recovery & status control neutralizing key opponent attackers."),
    ]
    for mode_id, title, desc in labels:
        scored = sorted(
            pool_sets,
            key=lambda cand: -_score_mon_against_targets(cand, targets, dex, chart, mode=mode_id),
        )
        team = []
        used_keys = set()
        used_primary_types = Counter()
        for sp in pref_list:
            if len(team) >= 6:
                break
            k = _normalize_key(sp)
            if k not in used_keys:
                team.append(_build_meta_set(sp, stats_map, dex, allow_tera=allow_tera, default_lv=default_lv))
                used_keys.add(k)
        for cand in scored:
            if len(team) >= 6:
                break
            k = _normalize_key(cand["species"])
            if k in used_keys:
                continue
            p_type = cand["types"][0] if cand["types"] else ""
            if p_type and used_primary_types[p_type] >= 2:
                continue
            team.append(copy.deepcopy(cand))
            used_keys.add(k)
            if p_type:
                used_primary_types[p_type] += 1

        analysis = analyze_my_team(team, fmt)
        paste = reconstructed_to_showdown_paste(team, allow_tera=allow_tera)
        approaches.append({
            "mode": mode_id,
            "title": title,
            "description": desc,
            "team": team,
            "showdown_paste": paste,
            "scores": analysis["scores"],
            "roles": analysis["roles"],
            "remaining_weaknesses": analysis["uncovered_defensive"][:5],
            "validation": analysis["validation"],
        })

    return {
        "format": fmt,
        "targets": targets,
        "stats_source": f"Smogon usage stats ({stats_fmt})" if stats_map else "Local dex fallback",
        "approaches": approaches,
        "disclaimer": "No team guarantees victory. Remaining defensive weaknesses are listed so you can plan counterplay.",
    }
