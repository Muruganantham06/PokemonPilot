from engine.generator_service import _get_dex_index, _normalize_key
from engine.team_evaluator import get_multiplier


def _load_chart():
    import json
    from pathlib import Path
    chart_path = Path(__file__).resolve().parent.parent / "data" / "type-chart-gen9.json"
    with chart_path.open("r", encoding="utf-8") as f:
        return json.load(f)


_TYPE_CHART = None


def _get_chart():
    global _TYPE_CHART
    if _TYPE_CHART is None:
        _TYPE_CHART = _load_chart()
    return _TYPE_CHART


def estimate_win_probability(
    player_alive=6,
    opp_alive=6,
    player_hp_avg=100.0,
    opp_hp_avg=100.0,
    player_active="",
    opp_active="",
    player_active_hp=100.0,
    opp_active_hp=100.0,
    player_faster=False,
    player_hazards=None,
    opp_hazards=None,
    player_status="",
    opp_status="",
    opp_revealed_count=1,
    turn=1,
):
    """
    Deterministic, transparent win-probability estimator.
    Guarantees: player_win_pct + opponent_win_pct == 100.
    Clearly separates probability, model confidence, and data uncertainty.
    """
    player_hazards = player_hazards or []
    opp_hazards = opp_hazards or []
    dex = _get_dex_index()
    chart = _get_chart()

    score = 0.0
    factors = []

    # 1. Material advantage (remaining Pokémon)
    mon_diff = int(player_alive) - int(opp_alive)
    if mon_diff != 0:
        mat_pts = mon_diff * 14.0
        score += mat_pts
        factors.append(f"{'Player' if mon_diff > 0 else 'Opponent'} leads {abs(mon_diff)} Pokémon ({mat_pts:+.0f})")

    # 2. Average remaining HP advantage
    hp_diff = (float(player_hp_avg) - float(opp_hp_avg)) * 0.25
    if abs(hp_diff) >= 2.0:
        score += hp_diff
        factors.append(f"Team HP edge: {player_hp_avg:.0f}% vs {opp_hp_avg:.0f}% ({hp_diff:+.1f})")

    # 3. Active matchup advantage (types + speed + active HP)
    p_info = dex.get(_normalize_key(player_active), {})
    o_info = dex.get(_normalize_key(opp_active), {})
    p_types = p_info.get("types", [])
    o_types = o_info.get("types", [])

    if p_types and o_types:
        p_best = max((get_multiplier(chart, pt, o_types) for pt in p_types), default=1.0)
        o_best = max((get_multiplier(chart, ot, p_types) for ot in o_types), default=1.0)
        if p_best > o_best:
            delta = min(10.0, (p_best - o_best) * 4.5)
            score += delta
            factors.append(f"{player_active} has active type advantage vs {opp_active} (+{delta:.1f})")
        elif o_best > p_best:
            delta = min(10.0, (o_best - p_best) * 4.5)
            score -= delta
            factors.append(f"{opp_active} threatens {player_active} on type matchup (-{delta:.1f})")

    if player_faster and player_active and opp_active:
        score += 4.5
        factors.append(f"{player_active} outspeeds {opp_active} (+4.5)")
    elif not player_faster and player_active and opp_active:
        score -= 3.5

    # 4. Active HP edge
    act_hp_delta = (float(player_active_hp) - float(opp_active_hp)) * 0.08
    score += act_hp_delta

    # 5. Hazards & Status
    haz_delta = (len(opp_hazards) - len(player_hazards)) * 3.5
    if haz_delta != 0:
        score += haz_delta
        factors.append(f"Hazard pressure: {len(opp_hazards)} on opp / {len(player_hazards)} on yours ({haz_delta:+.1f})")

    if opp_status and opp_status not in ("", "fnt"):
        score += 4.0
        factors.append(f"Opponent statused ({opp_status}) (+4.0)")
    if player_status and player_status not in ("", "fnt"):
        score -= 4.0
        factors.append(f"Player statused ({player_status}) (-4.0)")

    # Sigmoid-like bounded mapping around 50%
    import math
    raw_prob = 100.0 / (1.0 + math.exp(-score / 18.0))
    player_pct = max(1, min(99, round(raw_prob)))
    opp_pct = 100 - player_pct  # Exact sum == 100

    # Confidence vs Data Uncertainty (explicit separation!)
    revealed = max(0, min(6, int(opp_revealed_count or 1)))
    turn_factor = min(1.0, max(0, int(turn or 1)) / 10.0)
    confidence_pct = round(35 + (revealed / 6.0) * 40 + turn_factor * 20)
    confidence_pct = max(25, min(95, confidence_pct))
    confidence_label = "High" if confidence_pct >= 75 else ("Medium" if confidence_pct >= 55 else "Low")

    uncertainty_reasons = []
    if revealed < 6:
        uncertainty_reasons.append(f"{6 - revealed} opponent Pokémon unrevealed")
    if int(turn or 1) <= 2:
        uncertainty_reasons.append("Early battle — opponent sets/Tera mostly unknown")
    if not factors:
        factors.append("Even position — active matchup and predictions will decide.")

    return {
        "player_win_pct": player_pct,
        "opponent_win_pct": opp_pct,
        "model_confidence_pct": confidence_pct,
        "model_confidence_label": confidence_label,
        "data_uncertainty": uncertainty_reasons or ["Most team info revealed."],
        "key_factors": factors[:5],
        "note": "Heuristic win-probability estimate from current battle state — not a calibrated ladder win guarantee.",
    }
