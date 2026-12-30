import json
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request

import engine.account_service as acct
import engine.discord_security as sec
import engine.history_store as history_store
import engine.teams_store as teams_store
from engine.generator_service import _sprite_slug

discord_bp = Blueprint("discord_api", __name__, url_prefix="/api/discord")


def _auth_guard(check_rl=True):
    ok, err = sec.verify_api_key(request.headers.get("X-API-Key", ""), request.remote_addr or "")
    if not ok:
        acct.log_audit("api_client", request.remote_addr or "unknown", request.headers.get("X-Discord-Guild-Id", ""), "api_auth", "denied", {"reason": err})
        return jsonify({"error": err}), 401
    if check_rl:
        uid = request.headers.get("X-Discord-User-Id", "") or (request.get_json(silent=True) or {}).get("discord_user_id", "")
        gid = request.headers.get("X-Discord-Guild-Id", "") or (request.get_json(silent=True) or {}).get("guild_id", "")
        allowed, retry, scope = sec.check_rate_limit(uid, gid or None)
        if not allowed:
            return jsonify({"error": f"Rate limit exceeded ({scope}). Try again in {retry}s.", "retry_after": retry}), 429
    return None


def _require_verified(discord_user_id):
    did = str(discord_user_id or "").strip()
    if not did or not acct.is_discord_user_verified(did):
        return jsonify({
            "allowed": False,
            "verification_required": True,
            "error": acct.VERIFICATION_REQUIRED_MSG,
            "reason": acct.VERIFICATION_REQUIRED_MSG,
        }), 403
    return None


@discord_bp.route("/health", methods=["GET"])
def discord_health():
    import os
    return jsonify({
        "ok": True,
        "api_key_configured": bool(os.environ.get("POKEMONPILOT_API_KEY", "").strip()),
        "passkey_configured": bool(os.environ.get("POKEMONPILOT_ACCESS_PASSKEY", "").strip()),
        "oauth_configured": bool(os.environ.get("DISCORD_CLIENT_ID", "").strip() and os.environ.get("DISCORD_CLIENT_SECRET", "").strip()),
    })


@discord_bp.route("/verify", methods=["POST"])
def discord_verify():
    denied = _auth_guard(check_rl=True)
    if denied:
        return denied
    p = request.get_json(silent=True) or {}
    did = p.get("discord_user_id") or request.headers.get("X-Discord-User-Id", "")
    _, code, payload = acct.verify_discord_passkey(
        discord_user_id=did,
        submitted_passkey=p.get("passkey", ""),
        discord_username=p.get("discord_username", ""),
        guild_id=str(p.get("guild_id") or request.headers.get("X-Discord-Guild-Id", "")),
    )
    return jsonify(payload), code


@discord_bp.route("/verify/status", methods=["GET"])
def discord_verify_status():
    denied = _auth_guard(check_rl=False)
    if denied:
        return denied
    did = request.args.get("discord_user_id") or request.headers.get("X-Discord-User-Id", "")
    try:
        return jsonify(acct.get_verification_status(did))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@discord_bp.route("/authorize", methods=["POST"])
def discord_authorize():
    denied = _auth_guard(check_rl=True)
    if denied:
        return denied
    p = request.get_json(silent=True) or {}
    guild_id = str(p.get("guild_id") or "").strip()
    user_id = str(p.get("discord_user_id") or "").strip()
    command = str(p.get("command") or "").strip().lower()

    # Passkey verification is MANDATORY for every user (including server admins!) except /verify & /help
    if command not in acct.EXEMPT_VERIFICATION_COMMANDS:
        unver = _require_verified(user_id)
        if unver:
            acct.log_audit("discord_user", user_id or "unknown", guild_id, f"cmd:{command}", "unverified")
            return unver

    if guild_id:
        cfg = acct.get_guild_config(guild_id)
        ok, reason = sec.authorize_guild_command(
            cfg,
            command,
            user_role_ids=p.get("role_ids") or [],
            channel_id=p.get("channel_id"),
            is_admin=bool(p.get("is_admin", False)),
        )
        if not ok:
            acct.log_audit("discord_user", user_id or "unknown", guild_id, f"cmd:{command}", "denied", {"reason": reason})
            return jsonify({"allowed": False, "reason": reason}), 403
        acct.record_guild_usage(guild_id)
    acct.log_audit("discord_user", user_id or "unknown", guild_id, f"cmd:{command}", "ok")
    return jsonify({"allowed": True, "guild_id": guild_id, "command": command})


@discord_bp.route("/identity/status", methods=["POST"])
def discord_identity_status():
    denied = _auth_guard()
    if denied:
        return denied
    p = request.get_json(silent=True) or {}
    try:
        acc = acct.get_or_create_discord_user(p.get("discord_user_id"), p.get("discord_username", ""))
        return jsonify(acc)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@discord_bp.route("/identity/preferences", methods=["POST"])
def discord_identity_prefs():
    denied = _auth_guard()
    if denied:
        return denied
    p = request.get_json(silent=True) or {}
    unver = _require_verified(p.get("discord_user_id"))
    if unver:
        return unver
    try:
        return jsonify(acct.update_user_preferences(p.get("discord_user_id"), p.get("preferences") or {}))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@discord_bp.route("/identity/sync", methods=["POST"])
def discord_identity_sync():
    denied = _auth_guard()
    if denied:
        return denied
    p = request.get_json(silent=True) or {}
    unver = _require_verified(p.get("discord_user_id"))
    if unver:
        return unver
    try:
        return jsonify(acct.sync_account(p.get("discord_user_id")))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@discord_bp.route("/identity/merge-preview", methods=["POST"])
def discord_merge_preview():
    denied = _auth_guard()
    if denied:
        return denied
    p = request.get_json(silent=True) or {}
    unver = _require_verified(p.get("discord_user_id"))
    if unver:
        return unver
    try:
        return jsonify(acct.preview_account_merge(p.get("discord_user_id"), p.get("website_user_id")))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@discord_bp.route("/identity/link", methods=["POST"])
def discord_identity_link():
    denied = _auth_guard()
    if denied:
        return denied
    p = request.get_json(silent=True) or {}
    unver = _require_verified(p.get("discord_user_id"))
    if unver:
        return unver
    try:
        res = acct.link_discord_to_website(
            p.get("discord_user_id"),
            p.get("website_user_id"),
            discord_username=p.get("discord_username", ""),
            confirmed=bool(p.get("confirmed", False)),
        )
        return jsonify(res)
    except ValueError as e:
        code = 409 if "MERGE_CONFIRMATION_REQUIRED" in str(e) or "already linked" in str(e) else 400
        return jsonify({"error": str(e)}), code


@discord_bp.route("/identity/unlink", methods=["POST"])
def discord_identity_unlink():
    denied = _auth_guard()
    if denied:
        return denied
    p = request.get_json(silent=True) or {}
    try:
        return jsonify(acct.unlink_discord_account(p.get("discord_user_id"), revoke=bool(p.get("revoke", False))))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@discord_bp.route("/guild/<guild_id>", methods=["GET", "POST"])
def discord_guild_config(guild_id):
    denied = _auth_guard()
    if denied:
        return denied
    if request.method == "GET":
        return jsonify(acct.get_guild_config(guild_id))
    p = request.get_json(silent=True) or {}
    if not p.get("is_admin", False):
        return jsonify({"error": "Administrator permission is required to modify server settings."}), 403
    try:
        return jsonify(acct.update_guild_config(guild_id, p.get("updates") or p, actor_id=p.get("actor_id", "")))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@discord_bp.route("/teams", methods=["GET", "POST"])
def discord_user_teams():
    denied = _auth_guard()
    if denied:
        return denied
    if request.method == "GET":
        did = request.args.get("discord_user_id") or request.headers.get("X-Discord-User-Id", "")
        if not did:
            return jsonify({"error": "discord_user_id is required."}), 400
        unver = _require_verified(did)
        if unver:
            return unver
        acc = acct.get_or_create_discord_user(did)
        with acct._LOCK:
            conn = acct._connect()
            try:
                # Ensure saved_teams table exists with owner_user_id
                teams_store._connect().close()
                conn.close()
                conn = acct._connect()
                rows = conn.execute(
                    "SELECT id, name, format, notes, tags, is_favorite, team_json, created_at, updated_at FROM saved_teams WHERE owner_user_id = ? ORDER BY updated_at DESC",
                    (acc["internal_user_id"],),
                ).fetchall()
                teams = []
                for r in rows:
                    t = json.loads(r["team_json"] or "[]")
                    teams.append({
                        "id": r["id"],
                        "name": r["name"],
                        "format": r["format"],
                        "count": len(t),
                        "preview": [{"name": m.get("name") or m.get("species", ""), "sprite": _sprite_slug(m.get("name") or m.get("species", ""))} for m in t[:6] if isinstance(m, dict)],
                        "updated_at": r["updated_at"],
                    })
                return jsonify({"account": acc, "teams": teams})
            finally:
                conn.close()

    p = request.get_json(silent=True) or {}
    did = p.get("discord_user_id") or request.headers.get("X-Discord-User-Id", "")
    unver = _require_verified(did)
    if unver:
        return unver
    try:
        acc = acct.get_or_create_discord_user(did, p.get("discord_username", ""))
        saved = teams_store.save_team(
            name=p.get("name"),
            format_id=p.get("format", "gen9ou"),
            team=p.get("team") or [],
            notes=p.get("notes", ""),
            tags=p.get("tags", "discord"),
        )
        with acct._LOCK:
            conn = acct._connect()
            try:
                conn.execute("UPDATE saved_teams SET owner_user_id = ? WHERE id = ?", (acc["internal_user_id"], saved["id"]))
                conn.commit()
            finally:
                conn.close()
        acct.log_audit("discord_user", did, p.get("guild_id", ""), "team_save", "ok", {"team_id": saved["id"], "format": saved["format"]})
        return jsonify({"team": saved, "account": acct.get_or_create_discord_user(did)}), 201
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@discord_bp.route("/replays", methods=["GET"])
def discord_user_replays():
    denied = _auth_guard()
    if denied:
        return denied
    did = request.args.get("discord_user_id") or request.headers.get("X-Discord-User-Id", "")
    if not did:
        return jsonify({"error": "discord_user_id is required."}), 400
    unver = _require_verified(did)
    if unver:
        return unver
    acc = acct.get_or_create_discord_user(did)
    with acct._LOCK:
        history_store._connect().close()
        conn = acct._connect()
        try:
            rows = conn.execute(
                "SELECT id, created_at, format, opponent_label, result, turns, performance_score, replay_id, replay_url FROM battles WHERE owner_user_id = ? ORDER BY id DESC LIMIT 30",
                (acc["internal_user_id"],),
            ).fetchall()
            return jsonify({"account": acc, "replays": [dict(r) for r in rows]})
        finally:
            conn.close()


@discord_bp.route("/audit", methods=["GET"])
def discord_audit():
    denied = _auth_guard(check_rl=False)
    if denied:
        return denied
    return jsonify({
        "logs": acct.list_audit_logs(
            limit=request.args.get("limit", default=50, type=int),
            guild_id=request.args.get("guild_id", default="", type=str),
        )
    })
