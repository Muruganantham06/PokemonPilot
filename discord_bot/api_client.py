import os
import time

import requests


class PilotAPIError(Exception):
    def __init__(self, message, status_code=0, retry_after=None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


class PilotAPIClient:
    """Thin HTTP client calling the shared PokémonPilot backend API (no duplicated business logic)."""

    def __init__(self, base_url=None, api_key=None, timeout=25, retries=2):
        self.base_url = str(base_url or os.environ.get("POKEMONPILOT_API_URL", "http://127.0.0.1:5000")).rstrip("/")
        self.api_key = str(api_key if api_key is not None else os.environ.get("POKEMONPILOT_API_KEY", "")).strip()
        self.timeout = timeout
        self.retries = max(0, int(retries))

    def _headers(self, user_id="", guild_id=""):
        h = {"Content-Type": "application/json", "User-Agent": "PokemonPilotDiscordBot/1.0"}
        if self.api_key:
            h["X-API-Key"] = self.api_key
        if user_id:
            h["X-Discord-User-Id"] = str(user_id)
        if guild_id:
            h["X-Discord-Guild-Id"] = str(guild_id)
        return h

    def request(self, method, path, json_body=None, params=None, user_id="", guild_id=""):
        url = f"{self.base_url}{path}"
        last_err = None
        for attempt in range(self.retries + 1):
            try:
                resp = requests.request(
                    method.upper(),
                    url,
                    json=json_body,
                    params=params,
                    headers=self._headers(user_id=user_id, guild_id=guild_id),
                    timeout=self.timeout,
                )
                if resp.status_code in (502, 503, 504) and attempt < self.retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                data = {}
                try:
                    data = resp.json()
                except ValueError:
                    data = {"error": resp.text[:300] or f"HTTP {resp.status_code}"}
                if resp.status_code >= 400:
                    raise PilotAPIError(
                        data.get("error") or data.get("reason") or f"API returned HTTP {resp.status_code}",
                        status_code=resp.status_code,
                        retry_after=data.get("retry_after"),
                    )
                return data
            except requests.RequestException as exc:
                last_err = exc
                if attempt < self.retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise PilotAPIError(f"Could not reach PokémonPilot API: {exc}", status_code=503) from exc
        raise PilotAPIError(str(last_err or "Unknown API error"))

    # --- One-Time Passkey Access Verification ---
    def verify_passkey(self, user_id, passkey, username="", guild_id=""):
        return self.request("POST", "/api/discord/verify", {
            "discord_user_id": str(user_id),
            "passkey": str(passkey or ""),
            "discord_username": str(username or ""),
            "guild_id": str(guild_id or ""),
        }, user_id=user_id, guild_id=guild_id)

    def verification_status(self, user_id):
        return self.request("GET", "/api/discord/verify/status", params={"discord_user_id": str(user_id)}, user_id=user_id)

    # --- RBAC / Guild Admin ---
    def authorize(self, command, user_id, guild_id="", role_ids=None, channel_id="", is_admin=False):
        return self.request("POST", "/api/discord/authorize", {
            "command": command,
            "discord_user_id": str(user_id),
            "guild_id": str(guild_id or ""),
            "role_ids": [str(r) for r in (role_ids or [])],
            "channel_id": str(channel_id or ""),
            "is_admin": bool(is_admin),
        }, user_id=user_id, guild_id=guild_id)

    def get_guild_config(self, guild_id, user_id=""):
        return self.request("GET", f"/api/discord/guild/{guild_id}", user_id=user_id, guild_id=guild_id)

    def update_guild_config(self, guild_id, updates, actor_id, is_admin=True):
        return self.request("POST", f"/api/discord/guild/{guild_id}", {
            "is_admin": bool(is_admin),
            "actor_id": str(actor_id),
            "updates": updates,
        }, user_id=actor_id, guild_id=guild_id)

    # --- Dual Account Identity ---
    def account_status(self, user_id, username=""):
        return self.request("POST", "/api/discord/identity/status", {
            "discord_user_id": str(user_id),
            "discord_username": str(username or ""),
        }, user_id=user_id)

    def sync_account(self, user_id):
        return self.request("POST", "/api/discord/identity/sync", {"discord_user_id": str(user_id)}, user_id=user_id)

    def unlink_account(self, user_id, revoke=False):
        return self.request("POST", "/api/discord/identity/unlink", {"discord_user_id": str(user_id), "revoke": bool(revoke)}, user_id=user_id)

    def update_preferences(self, user_id, prefs):
        return self.request("POST", "/api/discord/identity/preferences", {"discord_user_id": str(user_id), "preferences": prefs}, user_id=user_id)

    # --- Shared PokémonPilot Engines ---
    def list_formats(self, q="", category=""):
        return self.request("GET", "/api/formats", params={"q": q, "category": category})

    def get_format_rules(self, format_id):
        return self.request("GET", f"/api/formats/{format_id}/rules")

    def generate_team(self, format_id="gen9ou", playstyle="any", include=None, exclude=None, count=1):
        return self.request("POST", "/api/generator/generate", {
            "format": format_id,
            "playstyle": playstyle,
            "seeds": include or [],
            "excludes": exclude or [],
            "include": include or [],
            "exclude": exclude or [],
            "count": count,
        })

    def create_pokepaste(self, paste, title="PokémonPilot Team", author="PokémonPilot", notes=""):
        return self.request("POST", "/api/generator/pokepaste", {
            "paste": paste,
            "title": title,
            "author": author or "PokémonPilot",
            "notes": notes,
        })

    def validate_team(self, format_id, team):
        return self.request("POST", "/api/team/validate", {"format": format_id, "team": team})

    def analyze_my_team(self, format_id, paste_or_team):
        body = {"format": format_id}
        if isinstance(paste_or_team, str):
            body["paste"] = paste_or_team
        else:
            body["team"] = paste_or_team
        return self.request("POST", "/api/replay/my-team/analyze", body)

    def improve_team(self, format_id, paste_or_team, mode="minimal", threats=None):
        body = {"format": format_id, "mode": mode, "threats": threats or []}
        if isinstance(paste_or_team, str):
            body["paste"] = paste_or_team
        else:
            body["team"] = paste_or_team
        return self.request("POST", "/api/replay/team/improve", body)

    def counter_teams(self, format_id, targets, preferred=None):
        return self.request("POST", "/api/replay/counter-teams", {
            "format": format_id,
            "targets": targets,
            "preferred_species": preferred or [],
        })

    def analyze_replay(self, url_or_id="", log_text="", player_name="", run_calc=True):
        return self.request("POST", "/api/replay/intelligence", {
            "url": url_or_id,
            "log": log_text,
            "player_name": player_name,
            "run_calc": run_calc,
        })

    def calc_damage(self, attacker, defender, moves, gen=9, game_type="Singles"):
        return self.request("POST", "/api/calc/damage", {
            "gen": gen,
            "gameType": game_type,
            "attacker": attacker,
            "defender": defender,
            "moves": moves,
        })

    def list_user_teams(self, user_id):
        return self.request("GET", "/api/discord/teams", params={"discord_user_id": str(user_id)}, user_id=user_id)

    def save_user_team(self, user_id, name, format_id, team, username="", guild_id="", notes=""):
        return self.request("POST", "/api/discord/teams", {
            "discord_user_id": str(user_id),
            "discord_username": str(username or ""),
            "guild_id": str(guild_id or ""),
            "name": name,
            "format": format_id,
            "team": team,
            "notes": notes,
        }, user_id=user_id, guild_id=guild_id)

    def get_team_detail(self, team_id, user_id=""):
        return self.request("GET", f"/api/teams/{int(team_id)}", user_id=user_id)

    def health_check(self):
        return self.request("GET", "/api/discord/health")

    def import_pokepaste(self, url_or_id, format_id="gen9ou"):
        return self.request("POST", "/api/pokepaste/import", {
            "url": str(url_or_id or "").strip(),
            "format": format_id,
        })

    def get_pokemon_info(self, format_id, species_name):
        from urllib.parse import quote
        return self.request("GET", f"/api/builder/suggestions/{quote(str(format_id))}/{quote(str(species_name))}")
