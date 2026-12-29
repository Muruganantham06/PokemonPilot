"""Blueprint exposing PokémonPilot Competitive Intelligence, Team Lab,
Matchup Simulator, Opponent Scouting, Pre-Battle Prep, and Performance Tracker APIs.
"""

from flask import Blueprint, jsonify, request

import engine.competitive_intel as ci
import engine.discord_security as sec
import engine.opponent_scout as scout
import engine.performance_tracker as tracker
import engine.team_lab as lab

intel_bp = Blueprint("intel_api", __name__)


def _rl_check(scope="intel_web"):
    allowed, retry, sc = sec.check_rate_limit(request.remote_addr or "local", scope)
    if not allowed:
        return jsonify({"error": f"Rate limit exceeded ({sc}). Retry in {retry}s."}), 429
    return None


@intel_bp.route("/api/intel/snapshot", methods=["GET"])
def api_intel_snapshot():
    fmt = request.args.get("format", "gen9ou")
    return jsonify(ci.get_format_snapshot(fmt))


@intel_bp.route("/api/intel/species", methods=["GET"])
def api_intel_species():
    fmt = request.args.get("format", "gen9ou")
    sp = request.args.get("species", "").strip()
    if not sp:
        return jsonify({"error": "Missing 'species' query parameter."}), 400
    return jsonify(ci.get_species_intel(fmt, sp))


@intel_bp.route("/api/intel/trends", methods=["GET"])
def api_intel_trends():
    fmt = request.args.get("format", "gen9ou")
    limit = request.args.get("limit", default=10, type=int)
    return jsonify(ci.get_historical_trends(fmt, limit=max(3, min(25, limit))))


@intel_bp.route("/api/intel/recommendations", methods=["POST"])
def api_intel_recommendations():
    p = request.get_json(silent=True) or {}
    try:
        return jsonify(ci.recommend_items_and_moves(
            format_id=p.get("format", "gen9ou"),
            species=p.get("species", ""),
            role=p.get("role", ""),
            ability=p.get("ability", ""),
            teammates=p.get("teammates") or [],
            current_moves=p.get("current_moves") or [],
            current_item=p.get("current_item", ""),
            query=p.get("query", ""),
        ))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@intel_bp.route("/api/intel/learning", methods=["GET"])
def api_intel_learning():
    return jsonify({"concepts": ci.get_learning_concepts()})


@intel_bp.route("/api/lab/evaluate", methods=["POST"])
def api_lab_evaluate():
    rl = _rl_check("lab_eval")
    if rl:
        return rl
    p = request.get_json(silent=True) or {}
    try:
        team = p.get("team") if p.get("team") is not None else p.get("paste", "")
        return jsonify(lab.evaluate_team_transparent(team, format_id=p.get("format", "gen9ou")))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@intel_bp.route("/api/lab/replace-slot", methods=["POST"])
def api_lab_replace_slot():
    rl = _rl_check("lab_replace")
    if rl:
        return rl
    p = request.get_json(silent=True) or {}
    try:
        team = p.get("team") if p.get("team") is not None else p.get("paste", "")
        slot = int(p.get("slot_index", 0))
        return jsonify(lab.replace_one_pokemon(
            team,
            slot_index=slot,
            format_id=p.get("format", "gen9ou"),
            target_weakness=p.get("target_weakness", ""),
        ))
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400


@intel_bp.route("/api/lab/matchup", methods=["POST"])
def api_lab_matchup():
    rl = _rl_check("lab_matchup")
    if rl:
        return rl
    p = request.get_json(silent=True) or {}
    try:
        ta = p.get("team_a") if p.get("team_a") is not None else p.get("paste_a", "")
        tb = p.get("team_b") if p.get("team_b") is not None else p.get("paste_b", "")
        return jsonify(lab.simulate_team_matchup(
            ta,
            tb,
            format_id=p.get("format", "gen9ou"),
            label_a=p.get("label_a", "Your Team"),
            label_b=p.get("label_b", "Opponent Team"),
        ))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@intel_bp.route("/api/scouting/report", methods=["POST"])
def api_scouting_report():
    rl = _rl_check("scout")
    if rl:
        return rl
    p = request.get_json(silent=True) or {}
    urls = p.get("replay_urls") or []
    logs = p.get("raw_logs") or []
    if isinstance(urls, str):
        urls = [ln.strip() for ln in urls.splitlines() if ln.strip()]
    if isinstance(logs, str):
        logs = [logs] if logs.strip() else []
    try:
        return jsonify(scout.scout_opponent(
            username=p.get("username", ""),
            replay_urls=urls,
            raw_logs=logs,
            fetch_limit=max(1, min(8, int(p.get("limit", 5) or 5))),
        ))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@intel_bp.route("/api/battle-assistant/prep", methods=["POST"])
def api_battle_prep():
    rl = _rl_check("ba_prep")
    if rl:
        return rl
    p = request.get_json(silent=True) or {}
    fmt = p.get("format", "gen9ou")
    own = p.get("team") if p.get("team") is not None else p.get("team_paste", "")
    opp_raw = p.get("opponent_preview") or p.get("opponent_team") or ""
    try:
        own_eval = lab.evaluate_team_transparent(own, format_id=fmt)
        opp_mons = []
        if isinstance(opp_raw, list):
            opp_mons = opp_raw
        elif isinstance(opp_raw, str) and opp_raw.strip():
            # Allow comma/newline species names OR full Showdown paste
            if "\n" in opp_raw and ("-" in opp_raw or "@" in opp_raw or "EVs:" in opp_raw):
                opp_mons = lab._parse_team_input(opp_raw, fmt)
            else:
                parts = [x.strip() for x in opp_raw.replace("\n", ",").split(",") if x.strip()]
                opp_mons = [{"species": x} for x in parts[:6]]

        matchup = None
        if opp_mons:
            matchup = lab.simulate_team_matchup(
                own_eval["pokemon"],
                opp_mons,
                format_id=fmt,
                label_a="Your Team",
                label_b="Opponent Preview",
            )

        best_lead = own_eval["recommended_leads"][0] if own_eval["recommended_leads"] else None
        alt_leads = own_eval["recommended_leads"][1:3]
        switching_plans = [
            f"Against {t['species']} ({t['handling']}): pivot into {', '.join(t['defensive_responses'] or t['offensive_responses']) or 'preserve priority/Sac slot'}."
            for t in own_eval["threats"][:5]
        ]
        return jsonify({
            "format": fmt,
            "best_lead": best_lead,
            "alternative_leads": alt_leads,
            "dangerous_threats": own_eval["threats"][:6],
            "matchup": matchup,
            "early_game_strategy": (
                f"Open with {best_lead['species']} ({best_lead['reason']}). "
                if best_lead else "Select a lead that pressures the opponent's hazard setter."
            ) + "Preserve your win condition until opposing checks are chipped into KO range.",
            "switching_plans": switching_plans,
            "win_conditions": [c["evidence"] for c in own_eval["categories"] if c["id"] == "win_conditions"],
            "uncertainty_notice": (
                "Pre-battle prep highlights probabilities and plans — unrevealed sets, Tera types, "
                "and mid-turn switches introduce real uncertainty. Battle Assistant stays strictly manual & read-only."
            ),
        })
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@intel_bp.route("/api/performance/summary", methods=["GET"])
def api_performance_summary():
    fmt = request.args.get("format", "")
    user = request.args.get("username", "")
    return jsonify(tracker.get_performance_summary(format_filter=fmt, account_username=user))
