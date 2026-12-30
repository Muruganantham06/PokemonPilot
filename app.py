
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
from engine.format_registry import (
    format_exists as reg_format_exists,
    get_format as reg_get_format,
    get_registry_payload as reg_get_payload,
    normalize_format_id as reg_norm_fmt,
)
from engine.team_validator import validate_team as ps_validate_team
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

from engine.discord_api import discord_bp
from engine.discord_oauth import oauth_bp
from engine.battle_assistant_api import ba_bp
from engine.pvp_api import pvp_bp
from engine.intel_api import intel_bp
app.register_blueprint(discord_bp)
app.register_blueprint(oauth_bp)
app.register_blueprint(ba_bp)
app.register_blueprint(pvp_bp)
app.register_blueprint(intel_bp)

try:
    from engine.data_sync_service import start_auto_sync_scheduler
    start_auto_sync_scheduler()
except Exception:
    pass

import gzip
import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from flask import redirect

app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

_ACCESS_COOKIE = "pp_app_access"
_ACCESS_RL = defaultdict(deque)
_ACCESS_MAX_FAILS = 10
_ACCESS_LOCKOUT_SEC = 300


def _configured_app_passkey_norm():
    return str(os.environ.get("POKEMONPILOT_APP_PASSKEY", "") or "").strip().upper()


def _access_cookie_value(passkey_norm):
    key = (app.secret_key or "").encode("utf-8") if isinstance(app.secret_key, str) else app.secret_key
    sig = hmac.new(key, f"pp-access-v1:{passkey_norm}".encode("utf-8"), hashlib.sha256).hexdigest()
    return sig


def _has_valid_api_key_header():
    expected = os.environ.get("POKEMONPILOT_API_KEY", "").strip()
    provided = str(request.headers.get("X-API-Key", "") or "").strip()
    return bool(expected and provided and hmac.compare_digest(provided, expected))


def _is_access_unlocked():
    pk = _configured_app_passkey_norm()
    if not pk:
        return True
    cookie = str(request.cookies.get(_ACCESS_COOKIE, "") or "")
    expected = _access_cookie_value(pk)
    return bool(cookie and hmac.compare_digest(cookie, expected))


@app.before_request
def enforce_one_time_app_passkey():
    if not _configured_app_passkey_norm():
        return None
    path = request.path or "/"
    exempt_prefixes = ("/static/", "/api/discord/", "/auth/discord/", "/api/access/")
    exempt_exact = {"/passkey", "/health", "/sw.js", "/favicon.ico", "/offline"}
    if path in exempt_exact or path.startswith(exempt_prefixes):
        return None
    if _has_valid_api_key_header():
        return None
    if _is_access_unlocked():
        return None
    if path.startswith("/api/"):
        return jsonify({"error": "Passkey required. Please unlock PokémonPilot first.", "passkey_required": True}), 401
    nxt = request.full_path.rstrip("?") if request.full_path else path
    if not nxt.startswith("/") or nxt.startswith("//"):
        nxt = "/"
    return redirect(f"/passkey?next={nxt}")


@app.route("/passkey", methods=["GET"])
def passkey_gate_page():
    if _is_access_unlocked():
        return redirect("/")
    return render_template("passkey.html")


@app.route("/api/access/status", methods=["GET"])
def api_access_status():
    return jsonify({
        "passkey_enabled": bool(_configured_app_passkey_norm()),
        "unlocked": _is_access_unlocked(),
    })


@app.route("/api/access/verify", methods=["POST"])
def api_access_verify():
    pk = _configured_app_passkey_norm()
    if not pk:
        return jsonify({"ok": True, "unlocked": True, "passkey_enabled": False})

    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "local").split(",")[0].strip()
    now = time.monotonic()
    dq = _ACCESS_RL[ip]
    while dq and now - dq[0] > _ACCESS_LOCKOUT_SEC:
        dq.popleft()
    if len(dq) >= _ACCESS_MAX_FAILS:
        retry = max(1, int(_ACCESS_LOCKOUT_SEC - (now - dq[0])))
        return jsonify({"ok": False, "error": f"Too many attempts. Try again in {retry}s."}), 429

    payload = request.get_json(silent=True) or {}
    submitted = str(payload.get("passkey", "") or "").strip().upper()
    a = hashlib.sha256(submitted.encode("utf-8")).digest()
    b = hashlib.sha256(pk.encode("utf-8")).digest()
    if not submitted or not hmac.compare_digest(a, b):
        dq.append(now)
        left = max(0, _ACCESS_MAX_FAILS - len(dq))
        return jsonify({"ok": False, "error": f"Incorrect passkey. ({left} attempt{'s' if left != 1 else ''} left)"}), 403

    dq.clear()
    resp = jsonify({"ok": True, "unlocked": True})
    is_secure = request.is_secure or request.headers.get("X-Forwarded-Proto", "").lower() == "https"
    resp.set_cookie(
        _ACCESS_COOKIE,
        _access_cookie_value(pk),
        max_age=365 * 24 * 3600,
        httponly=True,
        samesite="Lax",
        secure=is_secure,
    )
    return resp


@app.route("/api/access/lock", methods=["POST"])
def api_access_lock():
    resp = jsonify({"ok": True, "unlocked": False})
    resp.delete_cookie(_ACCESS_COOKIE)
    return resp


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")

    path = request.path or ""
    if path.startswith("/static/"):
        if any(path.endswith(ext) for ext in (".webp", ".png", ".jpg", ".jpeg", ".svg", ".woff2", ".ico")):
            response.headers["Cache-Control"] = "public, max-age=604800"
        else:
            response.headers["Cache-Control"] = "public, max-age=3600"

    # Fast stdlib gzip compression for text/JSON responses >= 1 KB (skip SSE streams & binary)
    try:
        ct = response.content_type or ""
        accept_enc = request.headers.get("Accept-Encoding", "")
        if (
            "gzip" in accept_enc
            and response.status_code >= 200
            and response.status_code < 300
            and not response.direct_passthrough
            and "Content-Encoding" not in response.headers
            and "text/event-stream" not in ct
            and any(t in ct for t in ("text/", "application/json", "application/javascript"))
        ):
            data = response.get_data()
            if len(data) >= 1024:
                gz = gzip.compress(data, compresslevel=5)
                if len(gz) < len(data):
                    response.set_data(gz)
                    response.headers["Content-Encoding"] = "gzip"
                    response.headers["Content-Length"] = str(len(gz))
                    vary = response.headers.get("Vary", "")
                    if "Accept-Encoding" not in vary:
                        response.headers["Vary"] = f"{vary}, Accept-Encoding".strip(", ")
    except Exception:
        pass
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


@app.route("/battle-assistant")
def unified_battle_assistant_page():
    return render_template("battle_assistant.html")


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


@app.route("/replay-analyzer")
@app.route("/replay-analyser")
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


@app.route("/offline")
def offline_page():
    return render_template("offline.html")


@app.route("/sw.js")
def service_worker():
    from flask import send_from_directory
    resp = send_from_directory(app.static_folder, "sw.js", mimetype="application/javascript")
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/my-teams")
def my_teams_page():
    return render_template("my_teams.html")


@app.route("/pvp-arena")
def pvp_arena_page():
    return render_template("pvp_arena.html")


@app.route("/lab")
def team_lab_page():
    return render_template("lab.html")


@app.route("/scouting")
def scouting_page():
    return render_template("scouting.html")


@app.route("/api/species")
def species_search():
    query = request.args.get("q", "")
    type_filter = request.args.get("type", "")
    tier_filter = request.args.get("tier", "")
    limit = request.args.get("limit", default=30, type=int)
    allow_all = request.args.get("all", "").lower() in ("1", "true", "yes")
    include_all = request.args.get("include_all", "").lower() in ("1", "true", "yes") or allow_all

    if not allow_all and not query.strip() and not type_filter.strip() and not tier_filter.strip():
        return jsonify([])

    results = engine_search_species(
        query=query,
        type_filter=type_filter,
        tier_filter=tier_filter,
        limit=limit,
        include_all=include_all,
    )
    return jsonify(results)


@app.route("/api/tiers")
def get_tiers():
    return jsonify({
        "tiers": get_available_tiers(),
        "types": get_move_types(),
    })


@app.route("/api/items/search")
def items_search():
    from engine.data_engine import search_items
    allow_mega = request.args.get("allow_mega", "1").lower() not in ("0", "false", "no")
    allow_z = request.args.get("allow_z", "1").lower() not in ("0", "false", "no")
    return jsonify(search_items(
        query=request.args.get("q", ""),
        allow_mega=allow_mega,
        allow_z=allow_z,
        limit=request.args.get("limit", default=200, type=int),
    ))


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


@app.route("/api/pokepaste/import", methods=["POST"])
def pokepaste_import():
    from engine.generator_service import import_from_pokepaste
    payload = request.get_json(silent=True) or {}
    try:
        return jsonify(import_from_pokepaste(payload.get("url", ""), payload.get("format", "gen9ou")))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"Could not fetch PokéPaste: {e}"}), 502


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
    from engine.generator_catalog import get_generator_catalog
    cat = get_generator_catalog()
    # Return the full catalog; the frontend selector uses categories + formats arrays
    return jsonify({
        "categories": cat["categories"],
        "formats": cat["formats"],
        "totalFormats": cat["totalFormats"],
        "supportedCount": cat["supportedCount"],
        "unsupportedCount": cat["unsupportedCount"],
        "unavailableRequested": cat["unavailableRequested"],
    })


@app.route("/api/generator/mandatory-formats", methods=["GET"])
def generator_mandatory_formats():
    from engine.mandatory_formats import get_mandatory_catalog
    return jsonify(get_mandatory_catalog())


@app.route("/api/generator/options", methods=["GET"])
def generator_options():
    from engine.multiformat_generator import list_generator_formats
    opts = get_generator_options()
    mf = list_generator_formats()
    if mf:
        opts["formats"] = mf
    return jsonify(opts)


@app.route("/api/generator/meta/<format_id>", methods=["GET"])
def generator_meta(format_id):
    from engine.format_registry import get_format as _get_fmt
    from engine.multiformat_generator import get_multiformat_summary, has_stats_for
    try:
        return jsonify(get_format_data_summary(format_id))
    except ValueError as error:
        fmt_meta = _get_fmt(format_id)
        if fmt_meta and fmt_meta.get("isRandom"):
            return jsonify({
                "format": fmt_meta["id"],
                "label": fmt_meta["name"],
                "isRandom": True,
                "battles": 0,
                "stats_species_count": 0,
                "pool_count": 0,
                "pool_size": 0,
                "sample_teams_count": 0,
                "generator_engine": f"pokemon-showdown:Teams.generate({fmt_meta.get('teamMode', 'random')})",
                "top_threats": [],
                "ruleSummary": (fmt_meta.get("rules") or {}).get("ruleSummary") or [],
            })
        if has_stats_for(format_id):
            return jsonify(get_multiformat_summary(format_id))
        return jsonify({"error": str(error)}), 400
    except FileNotFoundError as error:
        return jsonify({"error": str(error)}), 404


@app.route("/api/generator/pool/<format_id>", methods=["GET"])
def generator_pool(format_id):
    from engine.format_registry import get_format as _get_fmt
    from engine.multiformat_generator import get_multiformat_pool, has_stats_for
    try:
        return jsonify(get_pool_species(format_id))
    except ValueError as error:
        fmt_meta = _get_fmt(format_id)
        if fmt_meta and fmt_meta.get("isRandom"):
            return jsonify({"format": fmt_meta["id"], "label": fmt_meta["name"], "is_random": True, "count": 0, "species": []})
        if has_stats_for(format_id):
            return jsonify(get_multiformat_pool(format_id))
        return jsonify({"error": str(error)}), 400
    except FileNotFoundError as error:
        return jsonify({"error": str(error)}), 404


@app.route("/api/generator/ranked/<format_id>", methods=["GET"])
def generator_ranked(format_id):
    from engine.format_registry import get_format as _get_fmt
    from engine.multiformat_generator import generate_multiformat_teams, has_stats_for
    from engine.random_team_generator import generate_random_teams
    limit = request.args.get("limit", default=15, type=int)
    playstyle = request.args.get("playstyle", default="any", type=str)
    needs_param = request.args.get("needs", default="", type=str)
    seeds_param = request.args.get("seeds", default="", type=str)
    excludes_param = request.args.get("excludes", default="", type=str)
    seeds = [item.strip() for item in seeds_param.split(",") if item.strip()]
    excludes = [item.strip() for item in excludes_param.split(",") if item.strip()]
    needs = [item.strip() for item in needs_param.split(",") if item.strip()]
    try:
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
        fmt_meta = _get_fmt(format_id)
        if fmt_meta and fmt_meta.get("isRandom"):
            res = generate_random_teams(fmt_meta["id"], count=min(3, max(1, limit)))
            res["total"] = len(res["teams"])
            return jsonify(res)
        if has_stats_for(format_id):
            res = generate_multiformat_teams(
                format_id=format_id,
                seed_species=seeds,
                exclude_species=excludes,
                playstyle=playstyle,
                needs=needs,
                count=min(4, max(1, limit)),
                attempts=12,
                validate=False,
            )
            res["total"] = len(res["teams"])
            return jsonify(res)
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Failed to load ranked teams")
        return jsonify({
            "error": "Failed to load ranked teams",
            "details": str(error)
        }), 500


@app.route("/api/generator/generate", methods=["POST"])
def generator_generate():
    from engine.format_registry import get_format as _get_fmt
    from engine.mandatory_formats import MANDATORY_31_FORMATS
    from engine.multiformat_generator import generate_multiformat_teams, has_stats_for
    from engine.random_team_generator import generate_random_teams

    payload = request.get_json(silent=True) or {}
    format_id = str(payload.get("format", "gen9ou") or "gen9ou").strip()
    playstyle = payload.get("playstyle", "any")
    needs = payload.get("needs", [])
    seeds = payload.get("seeds") if payload.get("seeds") is not None else payload.get("include", [])
    excludes = payload.get("excludes") if payload.get("excludes") is not None else payload.get("exclude", [])
    count = payload.get("count", 3)
    attempts = payload.get("attempts", 24)
    validate = payload.get("validate", True)
    instructions = str(payload.get("instructions", "") or "")

    if not isinstance(seeds, list):
        return jsonify({"error": "'seeds' must be a list of Pokémon names."}), 400
    if not isinstance(excludes, list):
        return jsonify({"error": "'excludes' must be a list of Pokémon names."}), 400
    if not isinstance(needs, list):
        return jsonify({"error": "'needs' must be a list of team requirement IDs."}), 400

    # Explicitly reject unavailable mandatory formats (never fake them!)
    unavail_match = None
    low_fid = format_id.lower()
    for entry in MANDATORY_31_FORMATS:
        if entry.get("status") == "unavailable":
            if low_fid == f"__unavailable_{entry['index']}" or low_fid == entry["requested_name"].lower():
                unavail_match = entry
                break
    if unavail_match:
        return jsonify({
            "error": f"Format '{unavail_match['requested_name']}' is unavailable in pokemon-showdown@0.11.11.",
            "status": "unavailable",
            "reason": unavail_match.get("reason", "Not present in installed pokemon-showdown registry."),
            "alternatives": unavail_match.get("alternatives", []),
        }), 400

    norm_fmt = reg_norm_fmt(format_id)
    fmt_meta = _get_fmt(norm_fmt)

    try:
        if fmt_meta and fmt_meta.get("isRandom"):
            return jsonify(generate_random_teams(fmt_meta["id"], count=count))
        if norm_fmt in SUPPORTED_FORMATS:
            result = generate_live_teams(
                format_id=norm_fmt,
                seed_species=seeds,
                exclude_species=excludes,
                playstyle=playstyle,
                needs=needs,
                count=count,
                attempts=attempts,
                validate=validate,
                instructions=instructions,
            )
            return jsonify(result)
        if fmt_meta and has_stats_for(norm_fmt):
            return jsonify(generate_multiformat_teams(
                format_id=norm_fmt,
                seed_species=seeds,
                exclude_species=excludes,
                playstyle=playstyle,
                needs=needs,
                count=count,
                attempts=min(30, max(9, int(attempts or 18))),
                validate=validate,
                instructions=instructions,
            ))
        return jsonify({
            "error": f"Format '{format_id}' is not supported by the generator in pokemon-showdown@0.11.11.",
            "status": "unavailable",
            "alternatives": ["gen9ou", "gen9randombattle", "gen9championsou", "gen9doublesou"],
        }), 400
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


@app.route("/api/generator/regenerate-slot", methods=["POST"])
def generator_regenerate_slot():
    from engine.format_registry import get_format as _get_fmt
    from engine.multiformat_generator import has_stats_for, regenerate_single_slot
    from engine.random_team_generator import generate_random_teams
    from engine.team_reconstructor import reconstructed_to_showdown_paste

    payload = request.get_json(silent=True) or {}
    format_id = str(payload.get("format", "gen9ou") or "gen9ou").strip()
    team = payload.get("team")
    slot_index = payload.get("slot_index", 0)
    excludes = payload.get("excludes") or []
    playstyle = str(payload.get("playstyle", "any") or "any")
    validate = bool(payload.get("validate", True))

    if not isinstance(team, list) or len(team) < 2:
        return jsonify({"error": "'team' must be the current team list."}), 400

    norm_fmt = reg_norm_fmt(format_id)
    fmt_meta = _get_fmt(norm_fmt)
    if not fmt_meta:
        return jsonify({"error": f"Unknown format '{format_id}'."}), 400

    try:
        if fmt_meta.get("isRandom"):
            idx = int(slot_index)
            if idx < 0 or idx >= len(team):
                return jsonify({"error": f"slot_index {idx} out of range."}), 400
            old_sp = str(team[idx].get("species") or team[idx].get("name") or "")
            existing_keys = {
                "".join(ch.lower() for ch in str(m.get("species") or m.get("name") or "") if ch.isalnum())
                for i, m in enumerate(team) if i != idx
            }
            fresh = generate_random_teams(fmt_meta["id"], count=1)["teams"][0]
            replacement = next(
                (m for m in fresh["pokemon"] if "".join(ch.lower() for ch in m["species"] if ch.isalnum()) not in existing_keys),
                fresh["pokemon"][0],
            )
            new_team = list(team)
            new_team[idx] = replacement
            allow_tera = bool((fmt_meta.get("rules") or {}).get("allowTera"))
            return jsonify({
                "ok": True,
                "slot_index": idx,
                "replaced_species": old_sp,
                "new_species": replacement["species"],
                "team": {
                    "format": fmt_meta["id"],
                    "format_label": fmt_meta["name"],
                    "is_random": True,
                    "generator_engine": fresh.get("generator_engine"),
                    "pokemon": new_team,
                    "showdown_paste": reconstructed_to_showdown_paste(new_team, allow_tera=allow_tera),
                    "legality": {"valid": True, "errors": [], "problems": [], "source": "pokemon-showdown:Teams.generate"},
                },
            })
        if has_stats_for(norm_fmt):
            return jsonify(regenerate_single_slot(
                format_id=norm_fmt,
                current_team=team,
                slot_index=slot_index,
                excludes=excludes,
                playstyle=playstyle,
                validate=validate,
            ))
        return jsonify({"error": f"Slot regeneration is unavailable for '{format_id}'."}), 400
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Slot regeneration failed")
        return jsonify({"error": "Slot regeneration failed", "details": str(error)}), 500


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
    title = payload.get("title", "PokémonPilot Team")
    author = payload.get("author", "PokémonPilot")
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


@app.route("/api/formats", methods=["GET"])
def api_formats_list():
    return jsonify(
        reg_get_payload(
            category=request.args.get("category"),
            q=request.args.get("q"),
            game_type=request.args.get("game_type"),
            gen=request.args.get("gen"),
            constructed_only=request.args.get("constructed_only", "").lower() in ("1", "true", "yes"),
        )
    )


@app.route("/api/formats/<format_id>", methods=["GET"])
def api_format_detail(format_id):
    fmt = reg_get_format(format_id)
    if not fmt:
        return jsonify({"error": f"Format '{format_id}' is not in the verified Showdown registry."}), 404
    return jsonify(fmt)


@app.route("/api/formats/<format_id>/rules", methods=["GET"])
def api_format_rules(format_id):
    from engine.format_registry import get_format_rules
    rules = get_format_rules(format_id)
    if not rules:
        return jsonify({"error": f"Format '{format_id}' is not in the verified Showdown registry."}), 404
    return jsonify(rules)


def _summarize_raw_stats(fmt_id, limit=40):
    import json
    from pathlib import Path
    from engine.analytics_engine import _get_natures
    from engine.generator_service import _get_dex_index, _normalize_key
    from engine.speed_evaluator import calculate_speed, get_item_speed

    stats_path = Path(app.root_path) / "data" / "competitive" / "stats" / f"{fmt_id}.json"
    if not stats_path.exists():
        return None
    with stats_path.open("r", encoding="utf-8") as f:
        raw = json.load(f)
    pokes = raw.get("pokemon") or {}
    battles = int(raw.get("battles") or 0)
    sp_map = _get_sprite_map()
    dex_index = _get_dex_index()
    natures = _get_natures()
    fmt_info = reg_get_format(fmt_id) or {}
    allow_tera = bool(fmt_info.get("allowTera", False))

    def _top_key(d):
        if not isinstance(d, dict) or not d:
            return "—"
        return max(d.items(), key=lambda kv: kv[1])[0]

    rows = []
    speed_tiers = []
    for name, info in pokes.items():
        if not isinstance(info, dict):
            continue
        usage_val = info.get("usage", {})
        weighted = float(usage_val.get("weighted", 0) if isinstance(usage_val, dict) else usage_val) * 100.0
        real = float(usage_val.get("real", 0) if isinstance(usage_val, dict) else usage_val) * 100.0
        low = name.lower().strip()
        slug = sp_map.get(low) or sp_map.get("".join(ch for ch in low if ch.isalnum())) or "".join(ch for ch in low if ch.isalnum())
        top_item = _top_key(info.get("items"))
        top_tera = _top_key(info.get("teraTypes")) if allow_tera else ""
        if top_tera == "Nothing":
            top_tera = ""
        rows.append({
            "name": name,
            "sprite": slug,
            "usage_weighted": round(weighted, 2),
            "usage_real": round(real, 2),
            "top_item": top_item,
            "top_ability": _top_key(info.get("abilities")),
            "top_move": _top_key(info.get("moves")),
            "top_tera": top_tera,
        })

    rows.sort(key=lambda x: -x["usage_weighted"])
    for idx, r in enumerate(rows[:limit], 1):
        r["rank"] = idx
        rec = pokes.get(r["name"], {})
        d_info = dex_index.get(_normalize_key(r["name"]), {})
        base_spe = d_info.get("baseStats", {}).get("spe")
        if base_spe and rec.get("spreads"):
            best_spread = max(rec["spreads"].items(), key=lambda kv: kv[1])[0]
            try:
                nat, ev_s = best_spread.split(":", 1)
                vals = [int(v) for v in ev_s.split("/")]
                if len(vals) == 6:
                    evs = dict(zip(["hp", "atk", "def", "spa", "spd", "spe"], vals))
                    raw_spe = calculate_speed(base_spe, evs=evs, nature=nat, level=100, nature_data=natures)
                    item_name = r["top_item"] if r["top_item"] != "—" else ""
                    eff_spe = get_item_speed(item_name, raw_spe)
                    speed_tiers.append({
                        "name": r["name"],
                        "sprite": r["sprite"],
                        "base_spe": base_spe,
                        "nature": nat,
                        "spe_ev": evs["spe"],
                        "item": item_name,
                        "raw_speed": raw_spe,
                        "effective_speed": eff_spe,
                        "scarf": item_name.lower() == "choice scarf",
                    })
            except Exception:
                pass

    speed_tiers.sort(key=lambda s: (-s["effective_speed"], -s["base_spe"], s["name"]))
    metagame_tags = (raw.get("metagame") or {}).get("tags") or {}
    trends = [
        {"tag": k, "pct": round(float(v) * 100.0, 1)}
        for k, v in sorted(metagame_tags.items(), key=lambda kv: -kv[1])[:14]
    ]
    return {
        "format": fmt_id,
        "label": fmt_info.get("name", fmt_id),
        "source": "Smogon usage stats (data.pkmn.cc)",
        "battles": battles,
        "allow_tera": allow_tera,
        "freshness": {"label": "Local snapshot", "stale": False},
        "usage_rankings": rows[:limit],
        "speed_tiers": speed_tiers[:35],
        "metagame_trends": trends,
    }


@app.route("/api/stats/<format_id>", methods=["GET"])
def api_stats_format(format_id):
    fmt = reg_norm_fmt(format_id)
    if not reg_format_exists(fmt):
        return jsonify({"error": f"Unknown format '{format_id}'."}), 404
    summary = _summarize_raw_stats(fmt, limit=request.args.get("limit", default=40, type=int))
    if not summary:
        return jsonify({
            "format": fmt,
            "available": False,
            "error": f"No local stats snapshot downloaded yet for '{fmt}'. POST /api/stats/{fmt}/fetch to download from data.pkmn.cc.",
        }), 404
    return jsonify(summary)


@app.route("/api/stats/<format_id>/fetch", methods=["POST"])
def api_stats_fetch(format_id):
    from pathlib import Path
    from engine.data_updater import atomic_write_json, download_json, BASE_URL
    fmt = reg_norm_fmt(format_id)
    if not reg_format_exists(fmt):
        return jsonify({"error": f"Unknown format '{format_id}'."}), 404
    try:
        data = download_json(f"{BASE_URL}/stats/{fmt}.json")
        out_path = Path(app.root_path) / "data" / "competitive" / "stats" / f"{fmt}.json"
        atomic_write_json(out_path, data)
        return jsonify({"ok": True, "format": fmt, "battles": int(data.get("battles") or 0)})
    except Exception as error:
        return jsonify({"error": f"Could not fetch stats for {fmt}: {error}"}), 404


@app.route("/api/team/validate", methods=["POST"])
def team_validate():
    payload = request.get_json(silent=True) or {}
    format_id = reg_norm_fmt(payload.get("format", "gen9ou"))
    team = payload.get("team", [])
    try:
        if format_id in SUPPORTED_FORMATS:
            res = validate_custom_team(format_id, team)
            res["format_info"] = reg_get_format(format_id)
            return jsonify(res)
        if reg_format_exists(format_id):
            res = ps_validate_team(team, format_id)
            res["format_info"] = reg_get_format(format_id)
            return jsonify(res)
        return jsonify({"error": f"Unsupported or unverified format '{format_id}'."}), 400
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
            defender_moves=payload.get("defender_moves"),
            include_reverse=bool(payload.get("include_reverse", False)),
        )
        return jsonify(result)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Damage calculation failed")
        return jsonify({"error": str(error)}), 500


@app.route("/api/calc/vs-team", methods=["POST"])
def calc_vs_team():
    from engine.damage_engine import calculate_vs_team
    payload = request.get_json(silent=True) or {}
    try:
        return jsonify(calculate_vs_team(
            attacker=payload.get("attacker"),
            defender_team=payload.get("defender_team") or [],
            moves=payload.get("moves") or [],
            generation=payload.get("generation", 9),
            field=payload.get("field", {}),
            options=payload.get("options", {}),
        ))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("vs-Team calculation failed")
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
    q = request.args.get("q", default="", type=str)
    fmt = request.args.get("format", default="", type=str)
    result = request.args.get("result", default="", type=str)
    sort = request.args.get("sort", default="newest", type=str)
    return jsonify({
        "battles": list_battles(limit=limit, q=q, format_id=fmt, result=result, sort=sort),
        "stats": get_training_stats(),
    })


@app.route("/api/history/battle/<int:battle_id>", methods=["GET", "DELETE"])
def history_battle_detail(battle_id):
    if request.method == "DELETE":
        from engine.history_store import delete_battle
        if not delete_battle(battle_id):
            return jsonify({"error": "Battle not found."}), 404
        return jsonify({"ok": True, "deleted_id": battle_id})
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
    limit = request.args.get("limit", default=40, type=int)
    fmt = reg_norm_fmt(format_id)
    try:
        return jsonify(get_format_analytics(fmt, limit=limit))
    except ValueError as error:
        summary = _summarize_raw_stats(fmt, limit=limit)
        if summary:
            return jsonify(summary)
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


@app.route("/api/replay/intelligence", methods=["POST"])
def api_replay_intelligence():
    from engine.replay_intelligence import analyze_replay_intelligence, extract_replay_id, fetch_replay_input
    try:
        save_to_history = False
        if request.content_type and "multipart/form-data" in request.content_type.lower():
            uploaded = request.files.get("file")
            if not uploaded:
                return jsonify({"error": "No battle log file uploaded."}), 400
            raw_bytes = uploaded.read(2 * 1024 * 1024 + 1)
            if len(raw_bytes) > 2 * 1024 * 1024:
                return jsonify({"error": "Uploaded file exceeds 2 MB limit."}), 400
            log_text = raw_bytes.decode("utf-8", errors="replace")
            player_side = request.form.get("player_side", "p1")
            player_name = request.form.get("player_name", "")
            replay_id, replay_url = "", ""
            run_calc = request.form.get("run_calc", "1") not in ("0", "false", "no")
            save_to_history = request.form.get("save_to_history", "0") in ("1", "true", "yes", "on")
        else:
            payload = request.get_json(silent=True) or {}
            log_text = str(payload.get("log") or "")
            url_or_id = str(payload.get("url") or payload.get("replay_id") or "").strip()
            battle_id = payload.get("battle_id")
            player_side = payload.get("player_side", "p1")
            player_name = payload.get("player_name", "")
            replay_id, replay_url = "", ""
            run_calc = bool(payload.get("run_calc", True))
            save_to_history = bool(payload.get("save_to_history", False))

            if not log_text.strip() and battle_id:
                rec = get_battle_detail(int(battle_id))
                if not rec:
                    return jsonify({"error": f"Saved battle #{battle_id} not found."}), 404
                if rec.get("analysis") and rec["analysis"].get("overview"):
                    out = dict(rec["analysis"])
                    out["battle_id"] = rec["id"]
                    return jsonify(out)
                if rec.get("raw_log"):
                    log_text = rec["raw_log"]
                    replay_id = rec.get("replay_id", "")
                    replay_url = rec.get("replay_url", "")
                else:
                    return jsonify({"error": "Saved battle does not have a raw Showdown log stored yet.", "battle": rec}), 400

            if not log_text.strip() and url_or_id:
                replay_id = extract_replay_id(url_or_id)
                log_text, replay_id, replay_url = fetch_replay_input(replay_id)

        result = analyze_replay_intelligence(
            log_text,
            player_side=player_side,
            player_name=player_name,
            replay_id=replay_id,
            replay_url=replay_url,
            run_calc=run_calc,
        )
        if save_to_history:
            from engine.history_store import save_battle_record
            ov = result["overview"]
            result["battle_id"] = save_battle_record(
                source="replay",
                format_id=ov["format"],
                result=ov["result"],
                turns=ov["turns_count"],
                performance_score=ov["performance_score"],
                bot_level="replay",
                opponent_label=ov["opponent_name"],
                player_team=[{"species": sp} for sp in ov["player_team_species"]],
                opponent_team=result["opponent_reconstruction"]["pokemon"],
                coaching=result["coaching"],
                replay_id=ov["replay_id"],
                replay_url=ov["replay_url"],
                raw_log=log_text[:180000],
                analysis=result,
            )
        return jsonify(result)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except requests.RequestException as error:
        return jsonify({"error": f"Could not fetch replay URL: {error}. Please paste the raw replay log instead."}), 502
    except Exception as error:
        app.logger.exception("Replay intelligence failed")
        return jsonify({"error": str(error)}), 500


@app.route("/api/replay/reconstruct/export", methods=["POST"])
def api_replay_reconstruct_export():
    from engine.team_reconstructor import reconstructed_to_showdown_paste
    payload = request.get_json(silent=True) or {}
    fmt_id = reg_norm_fmt(payload.get("format", "gen9ou"))
    team = payload.get("team") or []
    fmt_info = reg_get_format(fmt_id) or {}
    allow_tera = bool(fmt_info.get("allowTera", False))
    try:
        paste = reconstructed_to_showdown_paste(team, allow_tera=allow_tera)
        validation = None
        if team and reg_format_exists(fmt_id):
            validation = ps_validate_team(team, fmt_id)
        return jsonify({
            "format": fmt_id,
            "allow_tera": allow_tera,
            "showdown_paste": paste,
            "validation": validation,
        })
    except Exception as error:
        return jsonify({"error": str(error)}), 400


@app.route("/api/replay/my-team/analyze", methods=["POST"])
def api_replay_my_team_analyze():
    from engine.replay_team_improver import analyze_my_team
    payload = request.get_json(silent=True) or {}
    try:
        return jsonify(analyze_my_team(payload.get("team") or payload.get("paste") or [], payload.get("format", "gen9ou")))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("My team analysis failed")
        return jsonify({"error": str(error)}), 500


@app.route("/api/replay/team/improve", methods=["POST"])
def api_replay_team_improve():
    from engine.replay_team_improver import improve_my_team
    payload = request.get_json(silent=True) or {}
    try:
        return jsonify(improve_my_team(
            payload.get("team") or payload.get("paste") or [],
            format_id=payload.get("format", "gen9ou"),
            mode=payload.get("mode", "minimal"),
            threats=payload.get("threats") or [],
            preferred_species=payload.get("preferred_species") or [],
        ))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Team improvement failed")
        return jsonify({"error": str(error)}), 500


@app.route("/api/replay/threats", methods=["POST"])
def api_replay_threats():
    from engine.replay_team_improver import analyze_threats
    payload = request.get_json(silent=True) or {}
    try:
        return jsonify(analyze_threats(
            payload.get("team") or payload.get("paste") or [],
            opp_roster=payload.get("opp_roster") or {},
            format_id=payload.get("format", "gen9ou"),
        ))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Threat analysis failed")
        return jsonify({"error": str(error)}), 500


@app.route("/api/replay/counter-teams", methods=["POST"])
def api_replay_counter_teams():
    from engine.replay_team_improver import generate_counter_teams
    payload = request.get_json(silent=True) or {}
    try:
        return jsonify(generate_counter_teams(
            payload.get("opponent_team") or payload.get("targets") or [],
            format_id=payload.get("format", "gen9ou"),
            preferred_species=payload.get("preferred_species") or [],
        ))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        app.logger.exception("Counter team generation failed")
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
