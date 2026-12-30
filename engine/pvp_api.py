"""Online PvP REST + SSE real-time push API (/api/pvp/*)."""

import json
import queue

from flask import Blueprint, Response, jsonify, request, stream_with_context

import engine.pvp_match_engine as engine
import engine.pvp_matchmaker as mm
import engine.pvp_store as store
from engine.team_validator import validate_team

pvp_bp = Blueprint("pvp_api", __name__, url_prefix="/api/pvp")


def _extract_token():
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.args.get("token", "").strip() or request.cookies.get("pp_pvp_token", "").strip()


def _current_account():
    return store.get_account_by_token(_extract_token())


def _require_auth():
    acc = _current_account()
    if not acc:
        return None, (jsonify({"error": "Please log in to your Arena account first."}), 401)
    return acc, None


# ======================== AUTH ========================

@pvp_bp.route("/auth/register", methods=["POST"])
def pvp_register():
    ok, retry = store.check_auth_rate_limit(f"reg:{request.remote_addr or 'local'}", limit=10)
    if not ok:
        return jsonify({"error": f"Too many attempts. Retry in {retry}s."}), 429
    p = request.get_json(silent=True) or {}
    try:
        res = store.register_account(
            p.get("username", ""),
            p.get("password", ""),
            confirm_password=p.get("confirm_password", ""),
            email=p.get("email", ""),
        )
        return jsonify(res), 201
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@pvp_bp.route("/auth/login", methods=["POST"])
def pvp_login():
    p = request.get_json(silent=True) or {}
    ok, retry = store.check_auth_rate_limit(f"login:{request.remote_addr or 'local'}:{p.get('username','')}", limit=12)
    if not ok:
        return jsonify({"error": f"Too many login attempts. Retry in {retry}s."}), 429
    try:
        return jsonify(store.login_account(p.get("username", ""), p.get("password", "")))
    except ValueError as e:
        return jsonify({"error": str(e)}), 401


@pvp_bp.route("/auth/logout", methods=["POST"])
def pvp_logout():
    store.logout_token(_extract_token())
    return jsonify({"logged_out": True})


@pvp_bp.route("/auth/me", methods=["GET"])
def pvp_me():
    acc, err = _require_auth()
    if err:
        return err
    return jsonify({
        "account": acc,
        "active_match_id": engine.get_active_match_id(acc["id"]),
        "queue": mm.get_ticket_status(acc["id"]),
    })


@pvp_bp.route("/auth/password-reset/request", methods=["POST"])
def pvp_reset_req():
    p = request.get_json(silent=True) or {}
    try:
        return jsonify(store.create_password_reset_token(p.get("username", "")))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@pvp_bp.route("/auth/password-reset/confirm", methods=["POST"])
def pvp_reset_confirm():
    p = request.get_json(silent=True) or {}
    try:
        return jsonify(store.confirm_password_reset(p.get("token", ""), p.get("new_password", "")))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


# ======================== 30s HUMAN MATCHMAKING ========================

@pvp_bp.route("/queue/join", methods=["POST"])
def pvp_queue_join():
    acc, err = _require_auth()
    if err:
        return err
    active = engine.get_active_match_id(acc["id"])
    if active:
        w = engine.get_match(active)
        return jsonify({"status": "matched", "match": w.view_for(acc["id"]) if w else None, "match_id": active})

    p = request.get_json(silent=True) or {}
    fmt = str(p.get("format") or "gen9ou").strip().lower()
    mode = "casual" if str(p.get("mode") or "ranked").lower() == "casual" else "ranked"
    team = p.get("team") or []
    is_random = "random" in fmt

    if not is_random:
        if not isinstance(team, list) or not team:
            return jsonify({"error": "Select a valid team before searching for an opponent."}), 400
        try:
            val = validate_team(team, fmt)
            if not val.get("valid"):
                return jsonify({
                    "error": f"Team is not legal for {fmt}.",
                    "problems": val.get("errors") or val.get("problems") or [],
                }), 400
        except Exception as exc:
            return jsonify({"error": f"Team validation failed: {exc}"}), 400

    pair, ticket = mm.join_queue(acc, fmt, mode, team)
    if pair:
        p1_t, p2_t = pair
        worker = engine.create_match_from_pair(p1_t, p2_t)
        return jsonify({"status": "matched", "match_id": worker.match_id, "match": worker.view_for(acc["id"])})
    return jsonify({"status": "searching", "ticket": ticket, "queue_size": mm.queue_count(fmt)})


@pvp_bp.route("/queue/status", methods=["GET"])
def pvp_queue_status():
    acc, err = _require_auth()
    if err:
        return err
    active = engine.get_active_match_id(acc["id"])
    if active:
        w = engine.get_match(active)
        return jsonify({"status": "matched", "match_id": active, "match": w.view_for(acc["id"]) if w else None})
    t = mm.get_ticket_status(acc["id"])
    if not t:
        return jsonify({"status": "idle", "queue_size": mm.queue_count()})
    return jsonify({"status": t["status"], "ticket": t, "queue_size": mm.queue_count(t.get("format"))})


@pvp_bp.route("/queue/cancel", methods=["POST"])
def pvp_queue_cancel():
    acc, err = _require_auth()
    if err:
        return err
    mm.cancel_queue(acc["id"])
    return jsonify({"status": "cancelled"})


# ======================== LIVE MATCH ========================

@pvp_bp.route("/match/<match_id>", methods=["GET"])
def pvp_get_match(match_id):
    acc, err = _require_auth()
    if err:
        return err
    w = engine.get_match(match_id)
    if not w:
        rep = store.get_match_replay(match_id)
        if rep and acc["id"] in (rep["p1_account_id"], rep["p2_account_id"]):
            return jsonify({"status": "finished", "replay": rep})
        return jsonify({"error": "Match not found."}), 404
    view = w.view_for(acc["id"])
    if not view:
        return jsonify({"error": "You are not a player in this match."}), 403
    return jsonify(view)


@pvp_bp.route("/match/<match_id>/action", methods=["POST"])
def pvp_match_action(match_id):
    acc, err = _require_auth()
    if err:
        return err
    w = engine.get_match(match_id)
    if not w:
        return jsonify({"error": "Match not found or expired."}), 404
    p = request.get_json(silent=True) or {}
    try:
        view = w.submit_action(acc["id"], p.get("action", ""))
        return jsonify(view)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@pvp_bp.route("/match/<match_id>/forfeit", methods=["POST"])
def pvp_match_forfeit(match_id):
    acc, err = _require_auth()
    if err:
        return err
    w = engine.get_match(match_id)
    if not w:
        return jsonify({"error": "Match not found."}), 404
    try:
        return jsonify(w.forfeit(acc["id"]))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@pvp_bp.route("/stream", methods=["GET"])
def pvp_stream():
    acc, err = _require_auth()
    if err:
        return err
    q = engine.subscribe(acc["id"])

    def gen():
        try:
            yield "event: connected\ndata: {\"ok\":true}\n\n"
            while True:
                try:
                    msg = q.get(timeout=15.0)
                    yield f"event: {msg['event']}\ndata: {json.dumps(msg['data'])}\n\n"
                except queue.Empty:
                    yield ": keepalive\n\n"
        finally:
            engine.unsubscribe(acc["id"], q)

    resp = Response(stream_with_context(gen()), mimetype="text/event-stream")
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["X-Accel-Buffering"] = "no"
    return resp


# ======================== LEADERBOARD / HISTORY / REPLAY ========================

@pvp_bp.route("/leaderboard", methods=["GET"])
def pvp_leaderboard():
    return jsonify({"leaderboard": store.get_leaderboard(request.args.get("limit", default=25, type=int))})


@pvp_bp.route("/profile/<username>", methods=["GET"])
def pvp_profile(username):
    prof = store.get_profile(username)
    if not prof:
        return jsonify({"error": "Player not found."}), 404
    return jsonify(prof)


@pvp_bp.route("/history", methods=["GET"])
def pvp_history():
    acc, err = _require_auth()
    if err:
        return err
    return jsonify({"matches": store.list_matches_for_account(acc["id"])})


@pvp_bp.route("/match/<match_id>/replay", methods=["GET"])
def pvp_replay(match_id):
    rep = store.get_match_replay(match_id)
    if not rep:
        return jsonify({"error": "Replay not found."}), 404
    return jsonify(rep)


# ======================== PRIVATE FRIEND ROOMS & ONLINE PRESENCE ========================

import secrets as _secrets
import threading as _threading
import time as _time

_ROOMS = {}
_ROOMS_LOCK = _threading.Lock()


@pvp_bp.route("/online", methods=["GET"])
def pvp_online():
    with engine._LOCK:
        online_ids = list(engine._SUBSCRIBERS.keys())
    return jsonify({"online_count": len(online_ids), "queue_size": mm.queue_count()})


@pvp_bp.route("/rooms/create", methods=["POST"])
def pvp_room_create():
    acc, err = _require_auth()
    if err:
        return err
    p = request.get_json(silent=True) or {}
    fmt = str(p.get("format") or "gen9ou").strip().lower()
    mode = "casual"
    team = p.get("team") or []
    is_random = "random" in fmt
    if not is_random:
        if not isinstance(team, list) or not team:
            return jsonify({"error": "Select a valid team before creating a room."}), 400
        try:
            val = validate_team(team, fmt)
            if not val.get("valid"):
                return jsonify({"error": f"Team is not legal for {fmt}.", "problems": val.get("errors") or val.get("problems") or []}), 400
        except Exception as exc:
            return jsonify({"error": f"Team validation failed: {exc}"}), 400
    code = _secrets.token_hex(3).upper()
    with _ROOMS_LOCK:
        now = _time.time()
        for k in list(_ROOMS.keys()):
            if now - _ROOMS[k]["created_at"] > 600:
                _ROOMS.pop(k, None)
        _ROOMS[code] = {
            "code": code,
            "format": fmt,
            "mode": mode,
            "host": {"account": acc, "format": fmt, "mode": mode, "team": team, "rating": acc.get("rating", 1000)},
            "created_at": now,
        }
    return jsonify({"code": code, "format": fmt, "status": "waiting"})


@pvp_bp.route("/rooms/join", methods=["POST"])
def pvp_room_join():
    acc, err = _require_auth()
    if err:
        return err
    p = request.get_json(silent=True) or {}
    code = str(p.get("code") or "").strip().upper()
    team = p.get("team") or []
    with _ROOMS_LOCK:
        room = _ROOMS.get(code)
        if not room:
            return jsonify({"error": "Room code not found or expired."}), 404
        if room["host"]["account"]["id"] == acc["id"]:
            return jsonify({"error": "You cannot join your own room. Share the code with a friend!"}), 400
        fmt = room["format"]
        is_random = "random" in fmt
        if not is_random:
            if not isinstance(team, list) or not team:
                return jsonify({"error": f"Select a legal {fmt} team before joining this room."}), 400
            try:
                val = validate_team(team, fmt)
                if not val.get("valid"):
                    return jsonify({"error": f"Team is not legal for {fmt}.", "problems": val.get("errors") or val.get("problems") or []}), 400
            except Exception as exc:
                return jsonify({"error": f"Team validation failed: {exc}"}), 400
        _ROOMS.pop(code, None)

    p1_t = {**room["host"], "account_id": room["host"]["account"]["id"], "username": room["host"]["account"]["username"]}
    p2_t = {"account": acc, "account_id": acc["id"], "username": acc["username"], "format": fmt, "mode": room["mode"], "team": team, "rating": acc.get("rating", 1000)}
    worker = engine.create_match_from_pair(p1_t, p2_t)
    return jsonify({"status": "matched", "match_id": worker.match_id, "match": worker.view_for(acc["id"])})


# ======================== PER-USER DB TEAMS & CLEAR DATA ========================

@pvp_bp.route("/teams", methods=["GET"])
def pvp_teams_list():
    acc, err = _require_auth()
    if err:
        return err
    return jsonify({"teams": store.list_user_teams(acc["id"])})


@pvp_bp.route("/teams", methods=["POST"])
def pvp_teams_save():
    acc, err = _require_auth()
    if err:
        return err
    p = request.get_json(silent=True) or {}
    try:
        saved = store.save_user_team(
            acc["id"],
            name=p.get("name", "Untitled Team"),
            format_id=p.get("format", "gen9ou"),
            team=p.get("team", []),
            notes=p.get("notes", ""),
            team_id=p.get("id"),
        )
        return jsonify({"team": saved}), 201
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@pvp_bp.route("/teams/<team_id>", methods=["DELETE"])
def pvp_teams_delete(team_id):
    acc, err = _require_auth()
    if err:
        return err
    ok = store.delete_user_team(acc["id"], team_id)
    if not ok:
        return jsonify({"error": "Team not found."}), 404
    return jsonify({"deleted": True, "id": team_id})


@pvp_bp.route("/account/data", methods=["DELETE"])
def pvp_clear_user_data():
    acc, err = _require_auth()
    if err:
        return err
    return jsonify({"cleared": True, **store.clear_user_data(acc["id"])})
