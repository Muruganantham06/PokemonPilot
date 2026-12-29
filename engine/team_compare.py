from engine.data_engine import parse_showdown_team_paste
from engine.evolution_engine import run_battle_simulation
from engine.generator_service import (
    SUPPORTED_FORMATS,
    _evaluate_meta_matchups,
    _get_dex_index,
    _get_format_bundle,
    _to_builder_pokemon,
    _validate_format_id,
)
from engine.offensive_evaluator import OffensiveEvaluator, calculate_offensive_score
from engine.speed_evaluator import SpeedEvaluator
from engine.team_analyzer import analyze_candidate
from engine.team_evaluator import TeamEvaluator


def _evaluate_one_team(team, fmt, def_eng, off_eng, spe_eng, bundle, dex_index, label):
    analyzed = analyze_candidate(
        {"name": label, "format": fmt, "source": "compare", "pokemon": team},
        def_eng,
        off_eng,
        spe_eng,
        {},
    )
    meta = _evaluate_meta_matchups(team, bundle)
    scores = analyzed["scores"]
    combined = scores["combined"]["score"]
    overall = round(combined * 0.8 + meta["coverage_pct"] * 0.2)
    return {
        "label": label,
        "overall": overall,
        "defensive": scores["defensive"]["score"],
        "offensive": scores["offensive"]["score"],
        "speed": scores["speed"],
        "roles": scores["roles"],
        "matchups": scores["matchups"],
        "meta_checked": meta["checked_count"],
        "meta_total": meta["total_threats"],
        "meta_pct": meta["coverage_pct"],
        "roles_list": analyzed["role_analysis"]["roles"],
        "uncovered_defensive": analyzed["matchup_analysis"]["uncovered_types"],
        "uncovered_offensive": analyzed["diagnostics"]["uncovered_types"],
        "vulnerable_meta": [v["threat"] for v in meta["vulnerable"][:5]],
        "speed_order": analyzed["speed_analysis"].get("team_speed_order", []),
        "pokemon": [_to_builder_pokemon(p, dex_index, fmt) for p in team],
    }


def compare_teams(team_a, team_b, format_id="gen9ou", label_a="Team A", label_b="Team B", run_sim=False, sim_battles=25):
    """Compare two 6-Pokémon teams side-by-side with optional local BattleStream head-to-head."""
    fmt = _validate_format_id(format_id)

    if isinstance(team_a, str):
        team_a = parse_showdown_team_paste(team_a, format_id=fmt)
    if isinstance(team_b, str):
        team_b = parse_showdown_team_paste(team_b, format_id=fmt)

    if not isinstance(team_a, list) or len(team_a) != 6:
        raise ValueError(f"{label_a} must contain exactly 6 Pokémon.")
    if not isinstance(team_b, list) or len(team_b) != 6:
        raise ValueError(f"{label_b} must contain exactly 6 Pokémon.")

    for p in team_a + team_b:
        p["species"] = p.get("species") or p.get("name")

    bundle = _get_format_bundle(fmt)
    dex_index = _get_dex_index()
    def_eng = TeamEvaluator()
    off_eng = OffensiveEvaluator()
    spe_eng = SpeedEvaluator(fmt)

    res_a = _evaluate_one_team(team_a, fmt, def_eng, off_eng, spe_eng, bundle, dex_index, label_a)
    res_b = _evaluate_one_team(team_b, fmt, def_eng, off_eng, spe_eng, bundle, dex_index, label_b)

    categories = ["overall", "defensive", "offensive", "speed", "roles", "matchups", "meta_pct"]
    cat_winners = {}
    for cat in categories:
        if res_a[cat] > res_b[cat]:
            cat_winners[cat] = "A"
        elif res_b[cat] > res_a[cat]:
            cat_winners[cat] = "B"
        else:
            cat_winners[cat] = "Tie"

    h2h = None
    if run_sim:
        n_battles = max(5, min(100, int(sim_battles or 25)))
        h2h = run_battle_simulation(
            fmt,
            team_a,
            [{"name": label_b, "archetype": "Head-to-Head", "team": team_b}],
            battles=n_battles,
            seed=909,
        )

    winner = "A" if res_a["overall"] > res_b["overall"] else ("B" if res_b["overall"] > res_a["overall"] else "Tie")
    return {
        "format": fmt,
        "format_label": SUPPORTED_FORMATS[fmt],
        "winner": winner,
        "category_winners": cat_winners,
        "team_a": res_a,
        "team_b": res_b,
        "head_to_head": h2h,
    }
