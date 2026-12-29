import json
from pathlib import Path

from engine.format_registry import get_format_rules, normalize_format_id
from engine.generator_service import _get_dex_index, _normalize_key, _sprite_slug
from engine.speed_evaluator import calculate_speed, get_nature_data
from engine.team_analyzer import (
    HAZARD_MOVES,
    PIVOT_MOVES,
    PRIORITY_MOVES,
    RECOVERY_MOVES,
    REMOVAL_MOVES,
    SETUP_MOVES,
    STATUS_MOVES,
)

_STATS_CACHE = {}
_NATURE_DATA = None


def _get_natures():
    global _NATURE_DATA
    if _NATURE_DATA is None:
        dex_path = Path(__file__).resolve().parent.parent / "data" / "showdown-gen9.json"
        with dex_path.open("r", encoding="utf-8") as f:
            _NATURE_DATA = get_nature_data(json.load(f))
    return _NATURE_DATA


def _load_format_stats(fmt_id):
    fmt = normalize_format_id(fmt_id)
    if fmt in _STATS_CACHE:
        return _STATS_CACHE[fmt]
    path = Path(__file__).resolve().parent.parent / "data" / "competitive" / "stats" / f"{fmt}.json"
    if not path.exists():
        _STATS_CACHE[fmt] = {}
        return {}
    try:
        with path.open("r", encoding="utf-8") as f:
            raw = json.load(f)
        _STATS_CACHE[fmt] = raw.get("pokemon") or {}
    except Exception:
        _STATS_CACHE[fmt] = {}
    return _STATS_CACHE[fmt]


def _top_entries(mapping, limit=4, exclude=()):
    if not isinstance(mapping, dict) or not mapping:
        return []
    excl = {str(x).lower() for x in exclude}
    items = [
        {"name": k, "weight": round(float(v) * 100.0, 1) if float(v) <= 1.0 else round(float(v), 1)}
        for k, v in mapping.items()
        if k and str(k).lower() not in excl and str(k).lower() != "nothing"
    ]
    items.sort(key=lambda x: -x["weight"])
    return items[:limit]


def _infer_observed_roles(revealed_moves, revealed_item, ko_count, dmg_dealt_pct):
    roles = []
    mv_set = set(revealed_moves)
    if mv_set & HAZARD_MOVES:
        roles.append("Hazard Setter")
    if mv_set & REMOVAL_MOVES:
        roles.append("Hazard Removal")
    if mv_set & RECOVERY_MOVES:
        roles.append("Defensive / Recovery")
    if mv_set & SETUP_MOVES:
        roles.append("Setup Sweeper")
    if mv_set & PIVOT_MOVES:
        roles.append("Pivot")
    if mv_set & PRIORITY_MOVES:
        roles.append("Priority / Revenge Killer")
    if mv_set & STATUS_MOVES:
        roles.append("Status / Disruption")
    if str(revealed_item or "").lower() == "choice scarf":
        roles.append("Speed Control (Scarf)")
    elif str(revealed_item or "").lower() in ("choice band", "choice specs", "life orb"):
        roles.append("Wallbreaker")
    if not roles and (ko_count >= 1 or dmg_dealt_pct >= 60):
        roles.append("Offensive Threat")
    return roles or ["Unclassified (limited turns observed)"]


def reconstruct_opponent_team(parsed):
    """
    Build an honest, provenance-tagged reconstruction of the opponent's team.
    Every field is marked CONFIRMED, INFERRED, ESTIMATED, or UNKNOWN.
    Never invents exact hidden EVs, IVs, natures, items, or abilities.
    """
    fmt_id = parsed["format"]
    rules_wrap = get_format_rules(fmt_id) or {}
    rule_flags = rules_wrap.get("rules") or {}
    default_lv = rule_flags.get("adjustLevel") or rule_flags.get("defaultLevel") or 100
    allow_tera = bool(rule_flags.get("allowTera", False))

    dex = _get_dex_index()
    natures = _get_natures()
    fmt_stats = _load_format_stats(fmt_id)
    opp_roster = parsed["roster"]["opponent"]
    speed_obs = parsed.get("speed_observations") or []

    reconstructed = []
    for sp, rec in opp_roster.items():
        d_info = dex.get(_normalize_key(sp), {})
        base_stats = d_info.get("baseStats") or {}
        base_spe = int(base_stats.get("spe", 0) or 0)
        lv = rec.get("level") or default_lv
        lv_conf = rec.get("level_confidence") if rec.get("level") is not None else "ESTIMATED"

        # Mathematically valid speed range at observed/default level
        spe_range = None
        if base_spe > 0:
            min_spe = calculate_speed(base_spe, evs={"spe": 0}, ivs={"spe": 0}, nature="Brave", level=lv, nature_data=natures)
            neutral_0 = calculate_speed(base_spe, evs={"spe": 0}, ivs={"spe": 31}, nature="Hardy", level=lv, nature_data=natures)
            max_spe = calculate_speed(base_spe, evs={"spe": 252}, ivs={"spe": 31}, nature="Jolly", level=lv, nature_data=natures)
            spe_range = {
                "min_possible": min_spe,
                "neutral_uninvested": neutral_0,
                "max_possible": max_spe,
                "max_with_scarf": int(max_spe * 1.5),
                "confidence": "ESTIMATED",
            }

        # Filter speed interactions involving this species
        faster_than = sorted({
            f"{so['slower_species']} (Turn {so['turn']})"
            for so in speed_obs
            if so.get("faster_side") == parsed["opp_side"] and so.get("faster_species") == sp
        })
        slower_than = sorted({
            f"{so['faster_species']} (Turn {so['turn']})"
            for so in speed_obs
            if so.get("slower_side") == parsed["opp_side"] and so.get("slower_species") == sp
        })

        # Ground possible alternative moves/items/abilities in real format usage stats (NOT claimed as confirmed!)
        stat_rec = fmt_stats.get(sp) or fmt_stats.get(d_info.get("name", "")) or {}
        revealed_moves_list = list((rec.get("revealed_moves") or {}).keys())
        unrevealed_slots = max(0, 4 - len(revealed_moves_list))

        possible_moves = _top_entries(stat_rec.get("moves"), limit=6, exclude=revealed_moves_list) if unrevealed_slots > 0 else []
        possible_items = _top_entries(stat_rec.get("items"), limit=4) if not rec.get("revealed_item") else []
        possible_abilities = _top_entries(stat_rec.get("abilities"), limit=3) if not rec.get("revealed_ability") else []
        possible_spreads = _top_entries(stat_rec.get("spreads"), limit=3)
        possible_teras = _top_entries(stat_rec.get("teraTypes"), limit=4) if (allow_tera and not rec.get("revealed_tera")) else []

        observed_roles = _infer_observed_roles(
            revealed_moves_list,
            rec.get("revealed_item"),
            rec.get("knockouts_scored", 0),
            rec.get("damage_dealt_pct", 0.0),
        )

        # Honest confidence summary
        revealed_bits = sum([
            1 if rec.get("revealed_item") else 0,
            1 if rec.get("revealed_ability") else 0,
            1 if (allow_tera and rec.get("revealed_tera")) else 0,
            min(4, len(revealed_moves_list)),
        ])
        max_bits = 7 if allow_tera else 6
        conf_pct = round((revealed_bits / max_bits) * 100)

        # Build complete separate best-estimate set (NEVER overwriting UNKNOWN/CONFIRMED honesty fields!)
        est_item = rec.get("revealed_item") or (possible_items[0]["name"] if possible_items else "")
        est_item_lbl = "Confirmed from replay" if rec.get("revealed_item") else ("Predicted" if est_item else "Unknown")
        est_abil = rec.get("revealed_ability") or (possible_abilities[0]["name"] if possible_abilities else "")
        est_abil_lbl = "Confirmed from replay" if rec.get("revealed_ability") else ("Predicted" if est_abil else "Unknown")
        est_tera = (rec.get("revealed_tera") or (possible_teras[0]["name"] if possible_teras else "")) if allow_tera else None
        est_tera_lbl = ("Confirmed from replay" if rec.get("revealed_tera") else ("Predicted" if est_tera else "Unknown")) if allow_tera else "N/A"
        est_moves = [{"name": m, "label": "Confirmed from replay"} for m in revealed_moves_list]
        for pm in possible_moves:
            if len(est_moves) >= 4:
                break
            est_moves.append({"name": pm["name"], "label": "Strongly inferred" if pm["weight"] >= 50 else "Predicted", "usage_pct": pm["weight"]})
        est_spread = possible_spreads[0]["name"] if possible_spreads else None
        best_estimate = {
            "species": sp,
            "item": est_item,
            "item_status": est_item_lbl,
            "ability": est_abil,
            "ability_status": est_abil_lbl,
            "tera": est_tera,
            "tera_status": est_tera_lbl,
            "moves": est_moves,
            "spread": est_spread,
            "spread_status": "Predicted" if est_spread else "Unknown",
        }

        reconstructed.append({
            "species": sp,
            "sprite": _sprite_slug(sp),
            "types": d_info.get("types") or [],
            "base_stats": base_stats,
            "level": lv,
            "level_confidence": lv_conf,
            "gender": rec.get("gender"),
            "gender_confidence": rec.get("gender_confidence", "UNKNOWN"),
            "revealed_moves": revealed_moves_list,
            "unrevealed_move_slots": unrevealed_slots,
            "moves_confidence": "CONFIRMED" if len(revealed_moves_list) == 4 else ("PARTIAL" if revealed_moves_list else "UNKNOWN"),
            "revealed_ability": rec.get("revealed_ability"),
            "ability_confidence": rec.get("ability_confidence", "UNKNOWN"),
            "revealed_item": rec.get("revealed_item"),
            "item_consumed": bool(rec.get("item_consumed")),
            "item_confidence": rec.get("item_confidence", "UNKNOWN"),
            "revealed_tera": rec.get("revealed_tera") if allow_tera else None,
            "tera_confidence": rec.get("tera_confidence", "UNKNOWN") if allow_tera else "N/A",
            "observed_roles": observed_roles,
            "roles_confidence": "INFERRED" if revealed_moves_list or rec.get("revealed_item") else "UNKNOWN",
            "estimated_evs": None,
            "estimated_ivs": None,
            "estimated_nature": None,
            "spread_confidence": "UNKNOWN",
            "speed_range": spe_range,
            "speed_evidence": {
                "outsped": faster_than,
                "outsped_by": slower_than,
            },
            "possible_moves_from_meta": possible_moves,
            "possible_items_from_meta": possible_items,
            "possible_abilities_from_meta": possible_abilities,
            "possible_spreads_from_meta": possible_spreads,
            "possible_teras_from_meta": possible_teras,
            "meta_source": f"Smogon stats ({fmt_id})" if stat_rec else None,
            "reveal_completeness_pct": conf_pct,
            "best_estimate": best_estimate,
            "battle_stats": {
                "knockouts_scored": rec.get("knockouts_scored", 0),
                "damage_dealt_pct": rec.get("damage_dealt_pct", 0.0),
                "damage_taken_pct": rec.get("damage_taken_pct", 0.0),
                "fainted": bool(rec.get("fainted")),
                "turns_active": rec.get("turns_active", 0),
            },
        })

    total_expected = int(rule_flags.get("maxTeamSize") or 6)
    unseen_slots = max(0, total_expected - len(reconstructed))
    return {
        "format": fmt_id,
        "allow_tera": allow_tera,
        "known_count": len(reconstructed),
        "unseen_slots": unseen_slots,
        "is_partial": unseen_slots > 0 or any(m["reveal_completeness_pct"] < 100 for m in reconstructed),
        "pokemon": reconstructed,
        "honesty_note": "CONFIRMED fields were directly observed in the replay log. INFERRED roles and ESTIMATED speed ranges come from real battle events/math. Unrevealed EVs, IVs, natures, items, and abilities remain UNKNOWN — meta suggestions are labeled separately and are NOT claimed to be the opponent's exact sets.",
    }


def reconstructed_to_showdown_paste(team_list, allow_tera=True):
    """Export an editable reconstructed team cleanly without fabricating hidden fields."""
    blocks = []
    for p in team_list or []:
        sp = str(p.get("species") or p.get("name") or "").strip()
        if not sp:
            continue
        item = str(p.get("revealed_item") or p.get("item") or "").strip()
        gender = str(p.get("gender") or "").strip()
        head = sp + (f" ({gender})" if gender in ("M", "F") else "") + (f" @ {item}" if item else "")
        lines = [head]
        ab = str(p.get("revealed_ability") or p.get("ability") or "").strip()
        if ab:
            lines.append(f"Ability: {ab}")
        lv = p.get("level")
        if lv and int(lv) != 100:
            lines.append(f"Level: {int(lv)}")
        tera = str(p.get("revealed_tera") or p.get("tera") or "").strip()
        if allow_tera and tera:
            lines.append(f"Tera Type: {tera}")
        evs = p.get("evs") or p.get("estimated_evs")
        if isinstance(evs, dict) and any(int(v or 0) > 0 for v in evs.values()):
            lbls = [("hp", "HP"), ("atk", "Atk"), ("def", "Def"), ("spa", "SpA"), ("spd", "SpD"), ("spe", "Spe")]
            ev_parts = [f"{int(evs.get(k, 0) or 0)} {lbl}" for k, lbl in lbls if int(evs.get(k, 0) or 0) > 0]
            if ev_parts:
                lines.append("EVs: " + " / ".join(ev_parts))
        nat = str(p.get("nature") or p.get("estimated_nature") or "").strip()
        if nat:
            lines.append(f"{nat} Nature")
        ivs = p.get("ivs") or p.get("estimated_ivs")
        if isinstance(ivs, dict) and any(int(ivs.get(k, 31)) < 31 for k in ("hp", "atk", "def", "spa", "spd", "spe")):
            lbls = [("hp", "HP"), ("atk", "Atk"), ("def", "Def"), ("spa", "SpA"), ("spd", "SpD"), ("spe", "Spe")]
            iv_parts = [f"{int(ivs.get(k, 31))} {lbl}" for k, lbl in lbls if int(ivs.get(k, 31)) < 31]
            if iv_parts:
                lines.append("IVs: " + " / ".join(iv_parts))
        moves = p.get("revealed_moves") if "revealed_moves" in p and not p.get("moves") else (p.get("moves") or [])
        for mv in moves[:4]:
            if str(mv or "").strip():
                lines.append(f"- {str(mv).strip()}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
