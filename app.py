
import os
import sys

from flask import Flask, render_template, jsonify, request
import requests

# Ensure UTF-8 safe console output on Windows (prevents cp1252 crashes on é, ’, ×)
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

import database
from engine.data_updater import update_all, get_update_status
from engine.battle_assistant import (
    analyze_battle_state,
    get_assistant_options,
    parse_showdown_log,
)
from engine.damage_engine import (
    calculate_moves as calc_moves,
    get_calculator_options,
)
from engine.evolution_engine import (
    get_evolution_job,
    get_evolution_options,
    run_evolution_sync,
    start_evolution_job,
)
from engine.arena_engine import (
    get_arena_options,
    start_arena_battle,
    submit_arena_action,
)
from engine.history_store import (
    get_battle_detail,
    get_training_stats,
    list_battles,
)
from engine.live_controller import (
    ALLOWED_BATTLE_LIMITS,
    ALLOWED_MODES,
    approve_live_action,
    get_live_run,
    start_live_run,
    stop_live_run,
)
from engine.platform_adapters import list_adapters
from engine.win_probability import estimate_win_probability
from engine.analytics_engine import get_format_analytics
from engine.ai_coach import answer_coach_question
from engine.replay_analyzer import analyze_replay_log, fetch_replay_log
from engine.team_compare import compare_teams
from engine.teams_store import (
    delete_team as store_delete_team,
    export_library as store_export_library,
    get_team as store_get_team,
    import_library as store_import_library,
    list_teams as store_list_teams,
    save_team as store_save_team,
    update_team_meta as store_update_team_meta,
)
from engine.live_coach_service import (
    control_session as lc_control_session,
    get_coach_options as lc_get_options,
    get_config as lc_get_config,
    get_session_report as lc_get_session_report,
    list_sessions as lc_list_sessions,
    observe_battle as lc_observe_battle,
    register_session as lc_register_session,
    save_config as lc_save_config,
)
from engine.data_engine import (
    get_available_tiers,
    get_move_types,
    parse_showdown_team_paste,
    search_moves as engine_search_moves,
    search_species as engine_search_species,
)
from engine.generator_service import (
    SUPPORTED_FORMATS,
    _clear_cache,
    _get_sprite_map,
    check_single_set_legality,
    export_to_pokepaste,
    generate_live_teams,
    get_format_data_summary,
    get_generator_options,
    get_item_flags,
    get_pokemon_suggestions,
    get_pool_species,
    get_ranked_teams,
    validate_custom_team,
)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB payload guard


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/team")
def team_builder():
    return render_template("team.html")


@app.route("/generator")
def team_generator_page():
    return render_template("generator.html")


@app.route("/battle")
def battle_assistant_page():
    return render_template("battle.html")


@app.route("/live-coach")
def live_coach_page():
    return render_template("live_coach.html")


@app.route("/calculator")
def damage_calculator_page():
    return render_template("calculator.html")


@app.route("/evolution")
def evolution_page():
    return render_template("evolution.html")


@app.route("/arena")
def arena_page():
    return render_template("arena.html")


@app.route("/history")
def history_page():
    return render_template("history.html")


@app.route("/analytics")
def analytics_page():
    return render_template("analytics.html")


@app.route("/settings")
def settings_page():
    return render_template("settings.html")


@app.route("/compare")
def compare_page():
    return render_template("compare.html")


@app.route("/health")
def health():
    return {
        "status": "online",
        "app": "PokemonPilot"
    }


@app.route("/api/species")
def species_search():
    query = request.args.get("q", "")
    type_filter = request.args.get("type", "")
    tier_filter = request.args.get("tier", "")
    limit = request.args.get("limit", default=30, type=int)

    if not query.strip() and not type_filter.strip() and not tier_filter.strip():
        return jsonify([])

    results = engine_search_species(
        query=query,
        type_filter=type_filter,
        tier_filter=tier_filter,
        limit=limit,
    )
    return jsonify(results)


@app.route("/api/tiers")
def get_tiers():
    return jsonify({
        "tiers": get_available_tiers(),
        "types": get_move_types(),
    })


@app.route("/api/moves/search")
def moves_search():
    query = request.args.get("q", "")
    type_filter = request.args.get("type", "")
    category = request.args.get("cat", "")
    sort_by = request.args.get("sort", "name")
    sort_order = request.args.get("order", "asc")
    species = request.args.get("species", "")
    format_id = request.args.get("format", "gen9ou")
    legal_only = request.args.get("legal_only", "false").lower() in ("1", "true", "yes")
    min_pow = request.args.get("min_pow", default=None, type=int)
    max_pow = request.args.get("max_pow", default=None, type=int)
    min_acc = request.args.get("min_acc", default=None, type=int)
    min_pp = request.args.get("min_pp", default=None, type=int)
    limit = request.args.get("limit", default=150, type=int)

    return jsonify(
        engine_search_moves(
            query=query,
            type_filter=type_filter,
            category=category,
            sort_by=sort_by,
            sort_order=sort_order,
            min_pow=min_pow,
            max_pow=max_pow,
            min_acc=min_acc,
            min_pp=min_pp,
            species=species,
            format_id=format_id,
            legal_only=legal_only,
            limit=limit,
        )
    )


@app.route("/api/team/import", methods=["POST"])
def team_import():
    payload = request.get_json(silent=True) or {}
    paste = payload.get("paste", "")
    format_id = payload.get("format", "gen9ou")
    team = parse_showdown_team_paste(paste, format_id=format_id)
    if not team:
        return jsonify({"error": "No valid Pokémon found in the pasted text."}), 400
    return jsonify({"format": format_id, "count": len(team), "team": team})


@app.route("/api/team/random-sample", methods=["GET"])
def team_random_sample():
    import json
    import random
    from pathlib import Path
    from engine.generator_service import (
        _format_showdown_paste,
        _get_dex_index,
        _sanitize_pokemon_for_showdown,
        _to_builder_pokemon,
        _validate_format_id,
    )

    raw_fmt = request.args.get("format", "gen9ou")
    if str(raw_fmt).strip().lower() == "nationaldex":
        raw_fmt = "gen9nationaldex"
    try:
        fmt = _validate_format_id(raw_fmt)
    except ValueError:
        fmt = "gen9ou"

    sample_path = Path(app.root_path) / "data" / "competitive" / "teams" / f"{fmt}.json"
    dex_index = _get_dex_index()
    if sample_path.exists():
        with sample_path.open("r", encoding="utf-8") as f:
            raw_teams = json.load(f)
        valid = [t for t in raw_teams if isinstance(t.get("data"), list) and len(t["data"]) == 6]
        if valid:
            chosen = random.choice(valid)
            sanitized = [_sanitize_pokemon_for_showdown(p) for p in chosen["data"]]
            if fmt == "gen9nationaldex":
                for p in sanitized:
                    p["teraType"] = ""
            builder_team = [_to_builder_pokemon(p, dex_index, fmt) for p in sanitized]
            return jsonify({
                "name": chosen.get("name", f"Random Sample ({fmt})"),
                "author": chosen.get("author", "Smogon Sample"),
                "format": fmt,
                "count": len(builder_team),
                "team": builder_team,
                "showdown_paste": _format_showdown_paste(sanitized, fmt),
            })

    # Fallback: generate one legal live team
    gen = generate_live_teams(fmt, count=1, attempts=12, validate=True)
    if gen.get("teams"):
        t = gen["teams"][0]
        return jsonify({
            "name": t.get("name", f"Random Team ({fmt})"),
            "author": "PokemonPilot",
            "format": fmt,
            "count": len(t.get("pokemon", [])),
            "team": t.get("pokemon", []),
            "showdown_paste": t.get("showdown_paste", ""),
        })
    return jsonify({"error": "No sample teams available for this format."}), 404


@app.route("/api/options")
def get_options():
    return jsonify({
        "moves": database.get_moves(),
        "abilities": database.get_abilities(),
        "items": database.get_items(),
        "natures": database.get_natures()
    })


@app.route("/api/pokemon/<name>")
def get_pokemon(name):
    try:
        response = requests.get(
            f"https://pokeapi.co/api/v2/pokemon/{name.lower()}",
            timeout=10
        )

        if response.status_code == 404:
            return jsonify({
                "error": "Pokemon not found"
            }), 404

        response.raise_for_status()
        data = response.json()

        return jsonify({
            "name": data["name"],
            "id": data["id"],
            "image": data["sprites"]["other"]["official-artwork"]["front_default"],
            "types": [
                t["type"]["name"]
                for t in data["types"]
            ],
            "abilities": [
                a["ability"]["name"]
                for a in data["abilities"]
            ]
        })

    except requests.RequestException:
        return jsonify({
            "error": "Could not connect to Pokemon database"
        }), 503


# ==========================================
# POKEMONPILOT COMPETITIVE DATA ENGINE
# ==========================================

@app.route("/api/competitive/status", methods=["GET"])
def competitive_status():
    return jsonify(get_update_status())


@app.route("/api/competitive/update", methods=["POST"])
def competitive_update():
    try:
        result = update_all()
        _clear_cache()

        failed = [
            format_id
            for format_id, report in result["formats"].items()
            if report["datasets"]["teams"]["status"] != "updated"
        ]

        status_code = 500 if failed else 200

        return jsonify({
            "message": (
                "Competitive data update completed."
                if not failed
                else "Some format updates failed."
            ),
            "result": result
        }), status_code

    except Exception as error:
        app.logger.exception("Competitive update failed")

        return jsonify({
            "error": "Competitive update failed",
            "details": str(error)
        }), 500


# ==========================================
# POKEMONPILOT TEAM GENERATOR API
# ==========================================

@app.route("/api/generator/formats", methods=["GET"])
def generator_formats():
    return jsonify([
        {"id": format_id, "label": label}
        for format_id, label in SUPPORTED_FORMATS.items()
    ])


@app.route("/api/generator/options", methods=["GET"])
def generator_options():
    return jsonify(get_generator_options())


@app.route("/api/generator/meta/<format_id>", methods=["GET"])
def generator_meta(format_id):
    try:
        return jsonify(get_format_data_summary(format_id))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except FileNotFoundError as error:
        return jsonify({"error": str(error)}), 404


@app.route("/api/generator/pool/<format_id>", methods=["GET"])
def generator_pool(format_id):
    try:
        return jsonify(get_pool_species(format_id))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except FileNotFoundError as error:
        return jsonify({"error": str(error)}), 404


@app.route("/api/generator/ranked/<format_id>", methods=["GET"])
def generator_ranked(format_id):
    try:
        limit = request.args.get("limit", default=15, type=int)
        playstyle = request.args.get("playstyle", default="any", type=str)
        needs_param = request.args.get("needs", default="", type=str)
        seeds_param = request.args.get("seeds", default="", type=str)
        excludes_param = request.args.get("excludes", default="", type=str)
        seeds = [item.strip() for item in seeds_param.split(",") if item.strip()]
        excludes = [item.strip() for item in excludes_param.split(",") if item.strip()]
        needs = [item.strip() for item in needs_param.split(",") if item.strip()]
        return jsonify(
            get_ranked_teams(
                format_id,
                limit=limit,
                seed_species=seeds,
                exclude_species=excludes,
                playstyle=playstyle,
                needs=needs,
            )
        )
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Failed to load ranked teams")
        return jsonify({
            "error": "Failed to load ranked teams",
            "details": str(error)
        }), 500


@app.route("/api/generator/generate", methods=["POST"])
def generator_generate():
    payload = request.get_json(silent=True) or {}
    format_id = payload.get("format", "gen9ou")
    playstyle = payload.get("playstyle", "any")
    needs = payload.get("needs", [])
    seeds = payload.get("seeds", [])
    excludes = payload.get("excludes", [])
    count = payload.get("count", 3)
    attempts = payload.get("attempts", 24)
    validate = payload.get("validate", True)

    if not isinstance(seeds, list):
        return jsonify({"error": "'seeds' must be a list of Pokémon names."}), 400
    if not isinstance(excludes, list):
        return jsonify({"error": "'excludes' must be a list of Pokémon names."}), 400
    if not isinstance(needs, list):
        return jsonify({"error": "'needs' must be a list of team requirement IDs."}), 400

    try:
        result = generate_live_teams(
            format_id=format_id,
            seed_species=seeds,
            exclude_species=excludes,
            playstyle=playstyle,
            needs=needs,
            count=count,
            attempts=attempts,
            validate=validate,
        )
        return jsonify(result)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except FileNotFoundError as error:
        return jsonify({"error": str(error)}), 404
    except Exception as error:
        app.logger.exception("Live team generation failed")
        return jsonify({
            "error": "Team generation failed",
            "details": str(error)
        }), 500


@app.route("/api/sprite-map", methods=["GET"])
def api_sprite_map():
    return jsonify(_get_sprite_map())


@app.route("/api/item-flags", methods=["GET"])
def api_item_flags():
    return jsonify(get_item_flags())


@app.route("/api/item-sprites", methods=["GET"])
def api_item_sprites():
    import json as _json
    path = app.root_path + "/data/item-sprites.json"
    try:
        with open(path, "r", encoding="utf-8") as f:
            return jsonify(_json.load(f))
    except FileNotFoundError:
        return jsonify({})


@app.route("/api/builder/check-set", methods=["POST"])
def builder_check_set():
    payload = request.get_json(silent=True) or {}
    format_id = payload.get("format", "gen9ou")
    pokemon_set = payload.get("set", {})
    try:
        return jsonify(check_single_set_legality(format_id, pokemon_set))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Set legality check failed")
        return jsonify({"error": str(error)}), 500


@app.route("/api/builder/suggestions/<format_id>/<path:species_name>", methods=["GET"])
def builder_suggestions(format_id, species_name):
    try:
        return jsonify(get_pokemon_suggestions(format_id, species_name))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Failed to load builder suggestions")
        return jsonify({"error": str(error)}), 500


@app.route("/api/generator/pokepaste", methods=["POST"])
def generator_pokepaste():
    payload = request.get_json(silent=True) or {}
    paste = payload.get("paste", "")
    title = payload.get("title", "PokemonPilot Team")
    author = payload.get("author", "PokemonPilot")
    notes = payload.get("notes", "")
    try:
        result = export_to_pokepaste(paste, title=title, author=author, notes=notes)
        return jsonify(result)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except requests.RequestException as error:
        return jsonify({
            "error": "Could not reach pokepast.es right now. Please use Copy Showdown instead.",
            "details": str(error)
        }), 502
    except Exception as error:
        app.logger.exception("Pokepaste export failed")
        return jsonify({"error": str(error)}), 502


@app.route("/api/team/validate", methods=["POST"])
def team_validate():
    payload = request.get_json(silent=True) or {}
    format_id = payload.get("format", "gen9ou")
    team = payload.get("team", [])
    try:
        return jsonify(validate_custom_team(format_id, team))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Team validation failed")
        return jsonify({
            "error": "Validation failed",
            "details": str(error)
        }), 500


# ==========================================
# POKEMONPILOT BATTLE ASSISTANT API
# ==========================================

@app.route("/api/battle/options", methods=["GET"])
def battle_options():
    return jsonify(get_assistant_options())


# ==========================================
# POKEMONPILOT DAMAGE CALCULATOR API (PHASE 2)
# ==========================================

@app.route("/api/calc/options", methods=["GET"])
def calc_options():
    return jsonify(get_calculator_options())


@app.route("/api/calc/damage", methods=["POST"])
def calc_damage():
    payload = request.get_json(silent=True) or {}
    attacker = payload.get("attacker")
    defender = payload.get("defender")
    moves = payload.get("moves")
    if moves is None and payload.get("move"):
        moves = [payload.get("move")]
    try:
        result = calc_moves(
            attacker=attacker,
            defender=defender,
            moves=moves,
            generation=payload.get("generation", 9),
            field=payload.get("field", {}),
            options=payload.get("options", {}),
        )
        return jsonify(result)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Damage calculation failed")
        return jsonify({"error": str(error)}), 500


# ==========================================
# POKEMONPILOT TEAM EVOLUTION API (PHASE 3)
# ==========================================

@app.route("/api/evolution/options", methods=["GET"])
def evolution_options():
    return jsonify(get_evolution_options())


@app.route("/api/evolution/start", methods=["POST"])
def evolution_start():
    payload = request.get_json(silent=True) or {}
    try:
        if payload.get("sync"):
            return jsonify(run_evolution_sync(payload))
        job_id = start_evolution_job(payload)
        return jsonify({"job_id": job_id, "status": "running"})
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Evolution start failed")
        return jsonify({"error": str(error)}), 500


@app.route("/api/evolution/job/<job_id>", methods=["GET"])
def evolution_job_status(job_id):
    job = get_evolution_job(job_id)
    if not job:
        return jsonify({"error": "Evolution job not found."}), 404
    return jsonify(job)


# ==========================================
# POKEMONPILOT PVP ARENA & HISTORY (PHASE 4)
# ==========================================

@app.route("/api/arena/options", methods=["GET"])
def arena_options():
    return jsonify(get_arena_options())


@app.route("/api/arena/start", methods=["POST"])
def arena_start():
    payload = request.get_json(silent=True) or {}
    try:
        return jsonify(start_arena_battle(payload))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Arena start failed")
        return jsonify({"error": str(error)}), 500


@app.route("/api/arena/action", methods=["POST"])
def arena_action():
    payload = request.get_json(silent=True) or {}
    session_id = payload.get("session_id", "")
    action = payload.get("action", "")
    try:
        return jsonify(submit_arena_action(session_id, action))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Arena action failed")
        return jsonify({"error": str(error)}), 500


@app.route("/api/history/battles", methods=["GET"])
def history_battles():
    limit = request.args.get("limit", default=50, type=int)
    return jsonify({"battles": list_battles(limit=limit), "stats": get_training_stats()})


@app.route("/api/history/battle/<int:battle_id>", methods=["GET"])
def history_battle_detail(battle_id):
    detail = get_battle_detail(battle_id)
    if not detail:
        return jsonify({"error": "Battle not found."}), 404
    return jsonify(detail)


# ==========================================
# POKEMONPILOT PHASE 5: LIVE MODES & WIN PROB
# ==========================================

@app.route("/api/battle/adapters", methods=["GET"])
def battle_adapters():
    return jsonify({
        "modes": list(ALLOWED_MODES),
        "battle_limits": list(ALLOWED_BATTLE_LIMITS),
        "adapters": list_adapters(),
    })


@app.route("/api/battle/win-prob", methods=["POST"])
def battle_win_prob():
    payload = request.get_json(silent=True) or {}
    return jsonify(estimate_win_probability(
        player_alive=payload.get("player_alive", 6),
        opp_alive=payload.get("opp_alive", 6),
        player_hp_avg=payload.get("player_hp_avg", 100),
        opp_hp_avg=payload.get("opp_hp_avg", 100),
        player_active=payload.get("player_active", ""),
        opp_active=payload.get("opp_active", ""),
        player_active_hp=payload.get("player_active_hp", 100),
        opp_active_hp=payload.get("opp_active_hp", 100),
        player_faster=bool(payload.get("player_faster", False)),
        player_hazards=payload.get("player_hazards", []),
        opp_hazards=payload.get("opp_hazards", []),
        player_status=payload.get("player_status", ""),
        opp_status=payload.get("opp_status", ""),
        opp_revealed_count=payload.get("opp_revealed_count", 1),
        turn=payload.get("turn", 1),
    ))


@app.route("/api/battle/auto/start", methods=["POST"])
def battle_auto_start():
    payload = request.get_json(silent=True) or {}
    try:
        return jsonify(start_live_run(payload))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Live controller start failed")
        return jsonify({"error": str(error)}), 500


@app.route("/api/battle/auto/approve", methods=["POST"])
def battle_auto_approve():
    payload = request.get_json(silent=True) or {}
    try:
        return jsonify(approve_live_action(
            payload.get("run_id", ""),
            approved=bool(payload.get("approved", True)),
            override_action=payload.get("override_action"),
        ))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Live controller approve failed")
        return jsonify({"error": str(error)}), 500


@app.route("/api/battle/auto/stop", methods=["POST"])
def battle_auto_stop():
    payload = request.get_json(silent=True) or {}
    try:
        return jsonify(stop_live_run(payload.get("run_id", "")))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400


@app.route("/api/battle/auto/status/<run_id>", methods=["GET"])
def battle_auto_status(run_id):
    run = get_live_run(run_id)
    if not run:
        return jsonify({"error": "Run not found."}), 404
    return jsonify(run)


# ==========================================
# POKEMONPILOT PHASE 6: ANALYTICS & AI COACH
# ==========================================

@app.route("/api/analytics/<format_id>", methods=["GET"])
def api_analytics(format_id):
    try:
        limit = request.args.get("limit", default=40, type=int)
        return jsonify(get_format_analytics(format_id, limit=limit))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Analytics load failed")
        return jsonify({"error": str(error)}), 500


@app.route("/api/coach/ask", methods=["POST"])
def api_coach_ask():
    payload = request.get_json(silent=True) or {}
    try:
        return jsonify(answer_coach_question(
            question=payload.get("question", ""),
            format_id=payload.get("format", "gen9ou"),
            team=payload.get("team"),
        ))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("AI coach failed")
        return jsonify({"error": str(error)}), 500


# ==========================================
# POKEMONPILOT PHASE 9: REPLAY & COMPARE
# ==========================================

@app.route("/api/replay/analyze", methods=["POST"])
def api_replay_analyze():
    payload = request.get_json(silent=True) or {}
    log_text = payload.get("log", "")
    replay_url = payload.get("url", "")
    try:
        if not log_text.strip() and replay_url.strip():
            log_text, _ = fetch_replay_log(replay_url)
        return jsonify(analyze_replay_log(
            log_text=log_text,
            player_side=payload.get("player_side", "p1"),
            player_name=payload.get("player_name", ""),
            save_to_history=bool(payload.get("save_to_history", False)),
        ))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except requests.RequestException as error:
        return jsonify({"error": f"Could not fetch replay URL: {error}. Please paste the raw replay log instead."}), 502
    except Exception as error:
        app.logger.exception("Replay analysis failed")
        return jsonify({"error": str(error)}), 500


@app.route("/api/team/compare", methods=["POST"])
def api_team_compare():
    payload = request.get_json(silent=True) or {}
    try:
        return jsonify(compare_teams(
            team_a=payload.get("team_a"),
            team_b=payload.get("team_b"),
            format_id=payload.get("format", "gen9ou"),
            label_a=payload.get("label_a", "Team A"),
            label_b=payload.get("label_b", "Team B"),
            run_sim=bool(payload.get("run_sim", False)),
            sim_battles=payload.get("sim_battles", 25),
        ))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Team comparison failed")
        return jsonify({"error": str(error)}), 500


# ==========================================
# POKEMONPILOT SAVED TEAMS LIBRARY
# ==========================================

@app.route("/api/teams", methods=["GET"])
def api_teams_list():
    fmt = request.args.get("format", default=None, type=str)
    q = request.args.get("q", default=None, type=str)
    tag = request.args.get("tag", default=None, type=str)
    fav_raw = request.args.get("favorites", default="", type=str).lower()
    favorites_only = fav_raw in ("1", "true", "yes")
    teams = store_list_teams(format_id=fmt, query=q, tag=tag, favorites_only=favorites_only)
    all_tags = sorted({t for item in store_list_teams(format_id=fmt) for t in item.get("tags", [])})
    return jsonify({"teams": teams, "tags": all_tags})


@app.route("/api/teams", methods=["POST"])
def api_teams_save():
    payload = request.get_json(silent=True) or {}
    try:
        saved = store_save_team(
            name=payload.get("name", ""),
            format_id=payload.get("format", "gen9ou"),
            team=payload.get("team", []),
            notes=payload.get("notes", ""),
            team_id=payload.get("id"),
            tags=payload.get("tags", ""),
            is_favorite=bool(payload.get("is_favorite", False)),
        )
        return jsonify(saved), 201 if payload.get("id") is None else 200
    except ValueError as error:
        return jsonify({"error": str(error)}), 400


@app.route("/api/teams/export", methods=["GET"])
def api_teams_export():
    fmt = request.args.get("format", default=None, type=str)
    return jsonify(store_export_library(format_id=fmt))


@app.route("/api/teams/import", methods=["POST"])
def api_teams_import():
    payload = request.get_json(silent=True) or {}
    try:
        result = store_import_library(payload)
        return jsonify(result)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400


@app.route("/api/teams/<int:team_id>", methods=["GET"])
def api_teams_get(team_id):
    item = store_get_team(team_id)
    if not item:
        return jsonify({"error": "Team not found."}), 404
    return jsonify(item)


@app.route("/api/teams/<int:team_id>", methods=["PATCH"])
def api_teams_update(team_id):
    payload = request.get_json(silent=True) or {}
    try:
        updated = store_update_team_meta(
            team_id,
            name=payload["name"] if "name" in payload else None,
            notes=payload["notes"] if "notes" in payload else None,
            tags=payload["tags"] if "tags" in payload else None,
            is_favorite=payload["is_favorite"] if "is_favorite" in payload else None,
        )
        if not updated:
            return jsonify({"error": "Team not found."}), 404
        return jsonify(updated)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400


@app.route("/api/teams/<int:team_id>", methods=["DELETE"])
def api_teams_delete(team_id):
    deleted = store_delete_team(team_id)
    if not deleted:
        return jsonify({"error": "Team not found."}), 404
    return jsonify({"deleted": deleted})


@app.route("/api/battle/parse", methods=["POST"])
def battle_parse():
    payload = request.get_json(silent=True) or {}
    try:
        parsed = parse_showdown_log(
            payload.get("battle_log", ""),
            player_side=payload.get("player_side", "p1"),
            known_player_name=payload.get("player_name", ""),
        )
        return jsonify(parsed)
    except Exception as error:
        app.logger.exception("Battle log parse failed")
        return jsonify({"error": str(error)}), 500


@app.route("/api/battle/analyze", methods=["POST"])
def battle_analyze():
    payload = request.get_json(silent=True) or {}
    try:
        result = analyze_battle_state(payload)
        status_code = 400 if result.get("error") else 200
        return jsonify(result), status_code
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Battle analysis failed")
        return jsonify({
            "error": "Battle analysis failed",
            "details": str(error)
        }), 500


# ==========================================
# PRIVATE SHOWDOWN LIVE BATTLE COACH (READ-ONLY)
# ==========================================

@app.route("/api/live-coach/options", methods=["GET"])
def api_live_coach_options():
    return jsonify(lc_get_options())


@app.route("/api/live-coach/config", methods=["GET"])
def api_live_coach_config_get():
    return jsonify(lc_get_config())


@app.route("/api/live-coach/config", methods=["POST"])
def api_live_coach_config_save():
    payload = request.get_json(silent=True) or {}
    try:
        return jsonify(lc_save_config(payload))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400


@app.route("/api/live-coach/sessions", methods=["GET"])
def api_live_coach_sessions():
    return jsonify({"sessions": lc_list_sessions()})


@app.route("/api/live-coach/session/register", methods=["POST"])
def api_live_coach_register():
    payload = request.get_json(silent=True) or {}
    try:
        return jsonify(lc_register_session(payload)), 201
    except ValueError as error:
        return jsonify({"error": str(error)}), 400


@app.route("/api/live-coach/session/<tab_id>/control", methods=["POST"])
def api_live_coach_control(tab_id):
    payload = request.get_json(silent=True) or {}
    try:
        res = lc_control_session(tab_id, payload.get("action", ""))
        if not res:
            return jsonify({"error": "Monitoring session not found."}), 404
        return jsonify(res)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400


@app.route("/api/live-coach/session/<tab_id>/observe", methods=["POST"])
def api_live_coach_observe(tab_id):
    payload = request.get_json(silent=True) or {}
    try:
        return jsonify(lc_observe_battle(tab_id, payload))
    except KeyError as error:
        return jsonify({"error": str(error)}), 404
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Live coach observe failed")
        return jsonify({"error": "Observation failed", "details": str(error)}), 500


@app.route("/api/live-coach/session/<tab_id>/report", methods=["GET"])
def api_live_coach_report(tab_id):
    res = lc_get_session_report(tab_id)
    if not res:
        return jsonify({"error": "Monitoring session not found."}), 404
    return jsonify(res)


@app.route("/live-coach/extension", methods=["GET"])
def live_coach_extension_zip():
    import io
    import zipfile
    from pathlib import Path
    from flask import Response

    ext_dir = Path(app.root_path) / "live_coach_extension"
    if not ext_dir.is_dir():
        return jsonify({"error": "Extension directory not found."}), 404
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(ext_dir.iterdir()):
            if file_path.is_file():
                zf.write(file_path, arcname=file_path.name)
    buf.seek(0)
    return Response(
        buf.getvalue(),
        mimetype="application/zip",
        headers={"Content-Disposition": 'attachment; filename="pokemonpilot-live-coach-extension.zip"'},
    )


@app.route("/battle/userscript", methods=["GET"])
def battle_userscript():
    from flask import Response
    script_path = app.root_path + "/pokemonpilot-showdown-reader.user.js"
    try:
        with open(script_path, "r", encoding="utf-8") as f:
            content = f.read()
        return Response(content, mimetype="text/javascript; charset=utf-8")
    except FileNotFoundError:
        return jsonify({"error": "Userscript not found."}), 404


if __name__ == "__main__":
    debug_mode = os.environ.get("POKEMONPILOT_DEBUG", "1").lower() in ("1", "true", "yes")
    host = os.environ.get("POKEMONPILOT_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    app.run(
        host=host,
        port=port,
        debug=debug_mode,
        threaded=True,
    )
