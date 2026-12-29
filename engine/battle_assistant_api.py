from flask import Blueprint, jsonify, request

import engine.discord_security as sec
import engine.unified_battle_assistant as uba

ba_bp = Blueprint("battle_assistant_api", __name__, url_prefix="/api/battle-assistant")


def _rl_check():
    allowed, retry, scope = sec.check_rate_limit(request.remote_addr or "local", "ba_web")
    if not allowed:
        return jsonify({"error": f"Rate limit exceeded ({scope}). Retry in {retry}s."}), 429
    return None


@ba_bp.route("/options", methods=["GET"])
def ba_options():
    return jsonify({"levels": uba.get_level_options(), "default_level": "balanced"})


@ba_bp.route("/sessions", methods=["GET", "POST"])
def ba_sessions():
    if request.method == "GET":
        return jsonify({"sessions": uba.list_sessions(limit=request.args.get("limit", default=30, type=int))})
    rl = _rl_check()
    if rl:
        return rl
    p = request.get_json(silent=True) or {}
    try:
        sess = uba.create_session(
            username=p.get("username"),
            elo=p.get("elo"),
            format_id=p.get("format", "gen9ou"),
            team_paste=p.get("team_paste", ""),
            level=p.get("level", "balanced"),
        )
        return jsonify(sess), 201
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@ba_bp.route("/sessions/<session_id>", methods=["GET", "DELETE"])
def ba_session_detail(session_id):
    if request.method == "DELETE":
        if not uba.delete_session(session_id):
            return jsonify({"error": "Session not found."}), 404
        return jsonify({"ok": True, "deleted_id": session_id})
    sess = uba.get_session(session_id)
    if not sess:
        return jsonify({"error": "Session not found."}), 404
    return jsonify(sess)


@ba_bp.route("/sessions/<session_id>/log", methods=["POST"])
def ba_submit_log(session_id):
    rl = _rl_check()
    if rl:
        return rl
    p = request.get_json(silent=True) or {}
    try:
        sess = uba.submit_log_update(session_id, p.get("log", ""), replace=bool(p.get("replace", False)))
        return jsonify(sess)
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@ba_bp.route("/sessions/<session_id>/level", methods=["POST"])
def ba_update_level(session_id):
    p = request.get_json(silent=True) or {}
    try:
        return jsonify(uba.update_session_level(session_id, p.get("level", "balanced")))
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@ba_bp.route("/sessions/<session_id>/reset", methods=["POST"])
def ba_reset_session(session_id):
    try:
        return jsonify(uba.reset_session_log(session_id))
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404


@ba_bp.route("/data-sync/status", methods=["GET"])
def ba_sync_status():
    from engine.data_sync_service import get_sync_status
    return jsonify(get_sync_status(limit=request.args.get("limit", default=25, type=int)))


@ba_bp.route("/data-sync/run", methods=["POST"])
def ba_sync_run():
    from engine.data_sync_service import start_sync_background
    started = start_sync_background((request.get_json(silent=True) or {}).get("formats"))
    return jsonify({"started": started, "message": "Sync started in background." if started else "Sync already running."}), (202 if started else 409)
