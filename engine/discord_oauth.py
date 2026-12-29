import os
from urllib.parse import urlencode

import requests
from flask import Blueprint, jsonify, redirect, render_template, request

import engine.account_service as acct

oauth_bp = Blueprint("discord_oauth", __name__)


def _oauth_config():
    return {
        "client_id": os.environ.get("DISCORD_CLIENT_ID", "").strip(),
        "client_secret": os.environ.get("DISCORD_CLIENT_SECRET", "").strip(),
        "redirect_uri": os.environ.get("POKEMONPILOT_OAUTH_REDIRECT_URI", "").strip(),
    }


@oauth_bp.route("/account")
def account_page():
    return render_template("account.html")


@oauth_bp.route("/auth/discord/login", methods=["GET"])
def discord_oauth_login():
    cfg = _oauth_config()
    if not cfg["client_id"] or not cfg["redirect_uri"]:
        return jsonify({
            "error": "Discord OAuth 2.0 is not configured yet. Set DISCORD_CLIENT_ID, DISCORD_CLIENT_SECRET, and POKEMONPILOT_OAUTH_REDIRECT_URI on the server.",
            "configured": False,
        }), 503

    discord_user_id = request.args.get("discord_user_id", "").strip()
    website_user_id = request.args.get("website_user_id", "").strip() or "web_default"
    st = acct.create_oauth_state(
        discord_user_id=discord_user_id,
        website_user_id=website_user_id,
        redirect_uri=cfg["redirect_uri"],
    )
    params = {
        "client_id": cfg["client_id"],
        "redirect_uri": cfg["redirect_uri"],
        "response_type": "code",
        "scope": "identify",
        "state": st["state"],
        "code_challenge": st["code_challenge"],
        "code_challenge_method": "S256",
        "prompt": "consent",
    }
    return redirect(f"https://discord.com/oauth2/authorize?{urlencode(params)}")


@oauth_bp.route("/auth/discord/callback", methods=["GET"])
def discord_oauth_callback():
    state = request.args.get("state", "").strip()
    code = request.args.get("code", "").strip()
    if not state or not code:
        return jsonify({"error": "Missing OAuth state or authorization code."}), 400
    try:
        saved_state = acct.consume_oauth_state(state)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    cfg = _oauth_config()
    if not cfg["client_id"] or not cfg["client_secret"] or not cfg["redirect_uri"]:
        return jsonify({"error": "Discord OAuth 2.0 server credentials are not configured."}), 503

    try:
        tok_resp = requests.post(
            "https://discord.com/api/oauth2/token",
            data={
                "client_id": cfg["client_id"],
                "client_secret": cfg["client_secret"],
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": cfg["redirect_uri"],
                "code_verifier": saved_state["code_verifier"],
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=15,
        )
        tok_resp.raise_for_status()
        access_token = tok_resp.json().get("access_token", "")
        me_resp = requests.get(
            "https://discord.com/api/users/@me",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15,
        )
        me_resp.raise_for_status()
        me = me_resp.json()
        did = str(me.get("id", ""))
        dname = str(me.get("global_name") or me.get("username") or "")
        wid = saved_state.get("website_user_id") or f"web_{did}"

        preview = acct.preview_account_merge(did, wid)
        if preview["requires_confirmation"]:
            return jsonify({
                "status": "confirmation_required",
                "preview": preview,
                "discord_username": dname,
            }), 409

        linked = acct.link_discord_to_website(did, wid, discord_username=dname, confirmed=False)
        return jsonify({"status": "linked", "account": linked})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 409
    except requests.RequestException as exc:
        return jsonify({"error": f"Discord OAuth token exchange failed: {exc}"}), 502


@oauth_bp.route("/auth/discord/unlink", methods=["POST"])
def discord_oauth_unlink():
    p = request.get_json(silent=True) or {}
    try:
        return jsonify(acct.unlink_discord_account(p.get("discord_user_id"), revoke=False))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@oauth_bp.route("/auth/discord/revoke", methods=["POST"])
def discord_oauth_revoke():
    p = request.get_json(silent=True) or {}
    try:
        return jsonify(acct.unlink_discord_account(p.get("discord_user_id"), revoke=True))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
