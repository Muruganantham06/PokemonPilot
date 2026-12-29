import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app
from engine import account_service as acct
from engine import discord_security as sec
from engine import history_store, teams_store


class TestDiscordPhase1(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_db = history_store.DB_PATH
        history_store.DB_PATH = Path(self._tmp.name) / "test_discord.db"
        sec.reset_rate_limits()
        self._env_patch = mock.patch.dict(os.environ, {"POKEMONPILOT_ACCESS_PASSKEY": "TESTKEY123"})
        self._env_patch.start()
        self.client = app.app.test_client()

    def tearDown(self):
        self._env_patch.stop()
        history_store.DB_PATH = self._orig_db
        self._tmp.cleanup()

    def _verify(self, did):
        ok, _, _ = acct.verify_discord_passkey(did, "TESTKEY123")
        self.assertTrue(ok)

    def test_discord_only_account_and_team_scoping(self):
        self._verify("111222")
        self._verify("999888")
        st = self.client.post("/api/discord/identity/status", json={"discord_user_id": "111222", "discord_username": "Ash"})
        self.assertEqual(st.status_code, 200)
        acc = st.get_json()
        self.assertEqual(acc["link_status"], "discord_only")
        self.assertIsNone(acc["website_user_id"])

        save = self.client.post("/api/discord/teams", json={
            "discord_user_id": "111222",
            "name": "Ash OU Squad",
            "format": "gen9ou",
            "team": [{"species": "Great Tusk", "moves": ["Rapid Spin"]}],
        })
        self.assertEqual(save.status_code, 201)

        lst = self.client.get("/api/discord/teams?discord_user_id=111222").get_json()
        self.assertEqual(len(lst["teams"]), 1)
        # Separate Discord user must NOT see Ash's team
        other = self.client.get("/api/discord/teams?discord_user_id=999888").get_json()
        self.assertEqual(len(other["teams"]), 0)

    def test_merge_confirmation_unique_link_and_safe_unlink(self):
        self._verify("555")
        self._verify("666")
        d_acc = acct.get_or_create_discord_user("555", "Misty")
        w_acc = acct.get_or_create_website_user("web_misty", "MistyWeb")
        # Create team on Discord-only account
        t1 = teams_store.save_team("Discord Team", "gen9ou", [{"species": "Starmie"}])
        # Create team on Website account
        t2 = teams_store.save_team("Web Team", "gen9ou", [{"species": "Gyarados"}])
        with acct._LOCK:
            conn = acct._connect()
            conn.execute("UPDATE saved_teams SET owner_user_id = ? WHERE id = ?", (d_acc["internal_user_id"], t1["id"]))
            conn.execute("UPDATE saved_teams SET owner_user_id = ? WHERE id = ?", (w_acc["internal_user_id"], t2["id"]))
            conn.commit()
            conn.close()

        # Without confirmation -> 409 MERGE_CONFIRMATION_REQUIRED
        unconfirmed = self.client.post("/api/discord/identity/link", json={"discord_user_id": "555", "website_user_id": "web_misty"})
        self.assertEqual(unconfirmed.status_code, 409)

        # With confirmation -> merges cleanly and preserves BOTH teams
        linked = self.client.post("/api/discord/identity/link", json={"discord_user_id": "555", "website_user_id": "web_misty", "confirmed": True})
        self.assertEqual(linked.status_code, 200)
        self.assertEqual(linked.get_json()["saved_teams_count"], 2)
        self.assertEqual(linked.get_json()["link_status"], "linked")

        # Another Discord ID cannot hijack web_misty
        hijack = self.client.post("/api/discord/identity/link", json={"discord_user_id": "666", "website_user_id": "web_misty", "confirmed": True})
        self.assertEqual(hijack.status_code, 409)

        # Unlink preserves website account's data intact
        unl = self.client.post("/api/discord/identity/unlink", json={"discord_user_id": "555"})
        self.assertEqual(unl.status_code, 200)
        self.assertEqual(unl.get_json()["link_status"], "unlinked")
        with acct._LOCK:
            conn = acct._connect()
            web_count = conn.execute("SELECT COUNT(*) FROM saved_teams WHERE owner_user_id = 'web_misty'").fetchone()[0]
            conn.close()
        self.assertEqual(web_count, 2)

    def test_public_private_server_rbac_and_admin_guard(self):
        # Non-admin denied config update
        bad = self.client.post("/api/discord/guild/g1", json={"mode": "private", "is_admin": False})
        self.assertEqual(bad.status_code, 403)

        # Admin switches to private mode, disables /counter-team, restricts to role r1
        ok = self.client.post("/api/discord/guild/g1", json={
            "is_admin": True,
            "actor_id": "admin1",
            "updates": {"mode": "private", "allowed_role_ids": ["r1"], "disabled_commands": ["counter-team"]},
        })
        self.assertEqual(ok.status_code, 200)

        # Verify test users before testing server-level RBAC
        self._verify("u1")
        self._verify("u2")
        # Member without role r1 -> denied
        d1 = self.client.post("/api/discord/authorize", json={"guild_id": "g1", "discord_user_id": "u1", "command": "team-build", "role_ids": ["r9"]})
        self.assertEqual(d1.status_code, 403)
        # Member with role r1 using disabled command -> denied
        d2 = self.client.post("/api/discord/authorize", json={"guild_id": "g1", "discord_user_id": "u2", "command": "counter-team", "role_ids": ["r1"]})
        self.assertEqual(d2.status_code, 403)
        # Member with role r1 using allowed command -> allowed
        d3 = self.client.post("/api/discord/authorize", json={"guild_id": "g1", "discord_user_id": "u2", "command": "team-build", "role_ids": ["r1"]})
        self.assertEqual(d3.status_code, 200)

    def test_api_key_auth_and_rate_limiting(self):
        with mock.patch.dict(os.environ, {"POKEMONPILOT_API_KEY": "super-secret-key"}):
            no_key = self.client.post("/api/discord/identity/status", json={"discord_user_id": "1"})
            self.assertEqual(no_key.status_code, 401)
            good = self.client.post("/api/discord/identity/status", json={"discord_user_id": "1"}, headers={"X-API-Key": "super-secret-key"})
            self.assertEqual(good.status_code, 200)

        # Sliding-window rate limit enforced
        with mock.patch.object(sec, "USER_LIMIT_PER_MIN", 2):
            sec.reset_rate_limits()
            self.assertEqual(self.client.post("/api/discord/identity/status", json={"discord_user_id": "rl_user"}).status_code, 200)
            self.assertEqual(self.client.post("/api/discord/identity/status", json={"discord_user_id": "rl_user"}).status_code, 200)
            hit = self.client.post("/api/discord/identity/status", json={"discord_user_id": "rl_user"})
            self.assertEqual(hit.status_code, 429)

    def test_oauth_state_pkce_single_use(self):
        st = acct.create_oauth_state(discord_user_id="123", website_user_id="web123")
        self.assertEqual(st["code_challenge_method"], "S256")
        consumed = acct.consume_oauth_state(st["state"])
        self.assertEqual(consumed["discord_user_id"], "123")
        with self.assertRaises(ValueError):
            acct.consume_oauth_state(st["state"])


if __name__ == "__main__":
    unittest.main()
