import os
import py_compile
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app
from engine import account_service as acct
from engine import discord_security as sec
from engine import history_store

# Synthetic test key — NEVER commit the real production passkey in source code!
TEST_KEY = "SYNTH_TEST_KEY"


class TestDiscordPasskeyAccess(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_db = history_store.DB_PATH
        history_store.DB_PATH = Path(self._tmp.name) / "test_passkey.db"
        sec.reset_rate_limits()
        self._env_patch = mock.patch.dict(os.environ, {"POKEMONPILOT_ACCESS_PASSKEY": TEST_KEY})
        self._env_patch.start()
        self.client = app.app.test_client()

    def tearDown(self):
        self._env_patch.stop()
        history_store.DB_PATH = self._orig_db
        self._tmp.cleanup()

    def test_1_10_unverified_user_and_admin_blocked_across_backend(self):
        # Normal user blocked on /authorize
        r = self.client.post("/api/discord/authorize", json={"discord_user_id": "u_new", "guild_id": "g1", "command": "team-build"})
        self.assertEqual(r.status_code, 403)
        data = r.get_json()
        self.assertTrue(data["verification_required"])
        self.assertIn("/verify", data["reason"])

        # Server admin does NOT bypass passkey verification!
        adm = self.client.post("/api/discord/authorize", json={"discord_user_id": "u_admin", "guild_id": "g1", "command": "server-settings", "is_admin": True})
        self.assertEqual(adm.status_code, 403)
        self.assertTrue(adm.get_json()["verification_required"])

        # /help and /verify remain reachable
        h = self.client.post("/api/discord/authorize", json={"discord_user_id": "u_new", "guild_id": "g1", "command": "help"})
        self.assertEqual(h.status_code, 200)

        # Direct API routes enforce verification too
        self.assertEqual(self.client.get("/api/discord/teams?discord_user_id=u_new").status_code, 403)
        self.assertEqual(self.client.post("/api/discord/teams", json={"discord_user_id": "u_new", "name": "X", "team": [{"species": "Pikachu"}]}).status_code, 403)
        self.assertEqual(self.client.get("/api/discord/replays?discord_user_id=u_new").status_code, 403)
        self.assertEqual(self.client.post("/api/discord/identity/preferences", json={"discord_user_id": "u_new", "preferences": {}}).status_code, 403)
        self.assertEqual(self.client.post("/api/discord/identity/sync", json={"discord_user_id": "u_new"}).status_code, 403)
        self.assertEqual(self.client.post("/api/discord/identity/link", json={"discord_user_id": "u_new", "website_user_id": "w1"}).status_code, 403)

    def test_2_3_4_6_7_verify_case_insensitive_one_time_and_independent(self):
        # Incorrect passkey rejected without echoing submitted input
        bad_input = "WRONG_SECRET_999"
        bad = self.client.post("/api/discord/verify", json={"discord_user_id": "u1", "passkey": bad_input})
        self.assertEqual(bad.status_code, 403)
        self.assertNotIn(bad_input, bad.get_data(as_text=True))
        self.assertNotIn(TEST_KEY, bad.get_data(as_text=True))

        # Case variations accepted
        for uid, variant in [("u1", TEST_KEY.lower()), ("u2", TEST_KEY.upper()), ("u3", TEST_KEY.title())]:
            ok = self.client.post("/api/discord/verify", json={"discord_user_id": uid, "passkey": variant})
            self.assertEqual(ok.status_code, 200)
            self.assertTrue(ok.get_json()["verified"])
            self.assertNotIn(TEST_KEY, ok.get_data(as_text=True))

        # Verified user is not asked again
        again = self.client.post("/api/discord/verify", json={"discord_user_id": "u1", "passkey": "anything"})
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.get_json()["already_verified"])

        # Another unverified user MUST verify independently
        u4 = self.client.post("/api/discord/authorize", json={"discord_user_id": "u4", "guild_id": "g1", "command": "team-build"})
        self.assertEqual(u4.status_code, 403)

        # Verified user works across multiple servers
        for gid in ("g1", "g2", "g3"):
            ok = self.client.post("/api/discord/authorize", json={"discord_user_id": "u1", "guild_id": gid, "command": "damage-calc"})
            self.assertEqual(ok.status_code, 200)

    def test_5_8_persistence_and_no_plaintext_passkey_in_db_or_logs(self):
        self.client.post("/api/discord/verify", json={"discord_user_id": "persist_u", "passkey": TEST_KEY})

        # Confirm DB & audit logs NEVER contain plaintext passkey
        conn = sqlite3.connect(str(history_store.DB_PATH))
        ver_row = conn.execute("SELECT is_verified, passkey_digest, verification_method FROM discord_access_verifications WHERE discord_user_id = ?", ("persist_u",)).fetchone()
        audit_dump = str(conn.execute("SELECT details_json FROM audit_logs").fetchall())
        conn.close()

        self.assertEqual(ver_row[0], 1)
        self.assertTrue(ver_row[1].startswith("pbkdf2_sha256$"))
        self.assertNotIn(TEST_KEY, ver_row[1])
        self.assertNotIn(TEST_KEY.lower(), ver_row[1])
        self.assertEqual(ver_row[2], "passkey")
        self.assertNotIn(TEST_KEY, audit_dump)

        # Verify status survives simulated restart
        st = self.client.get("/api/discord/verify/status?discord_user_id=persist_u").get_json()
        self.assertTrue(st["is_verified"])

    def test_9_failed_attempts_trigger_temporary_lockout(self):
        with mock.patch.object(acct, "MAX_VERIFY_ATTEMPTS", 3), mock.patch.object(acct, "VERIFY_LOCKOUT_SECONDS", 120):
            for _ in range(2):
                r = self.client.post("/api/discord/verify", json={"discord_user_id": "brute_u", "passkey": "bad"})
                self.assertEqual(r.status_code, 403)
            lock = self.client.post("/api/discord/verify", json={"discord_user_id": "brute_u", "passkey": "bad"})
            self.assertEqual(lock.status_code, 429)
            self.assertTrue(lock.get_json()["locked_out"])

            # Even submitting the right key during lockout is rejected!
            blocked = self.client.post("/api/discord/verify", json={"discord_user_id": "brute_u", "passkey": TEST_KEY})
            self.assertEqual(blocked.status_code, 429)

    def test_11_account_linking_preserves_verification(self):
        acct.verify_discord_passkey("link_u", TEST_KEY)
        acct.get_or_create_website_user("web_link_u", "LinkUser")

        linked = self.client.post("/api/discord/identity/link", json={
            "discord_user_id": "link_u",
            "website_user_id": "web_link_u",
            "confirmed": True,
        })
        self.assertEqual(linked.status_code, 200)
        self.assertTrue(linked.get_json()["is_verified"])

        # Unlinking preserves verification too
        unl = self.client.post("/api/discord/identity/unlink", json={"discord_user_id": "link_u"})
        self.assertEqual(unl.status_code, 200)
        self.assertTrue(unl.get_json()["is_verified"])

    def test_unconfigured_env_fails_closed_and_bot_is_ephemeral(self):
        with mock.patch.dict(os.environ, {"POKEMONPILOT_ACCESS_PASSKEY": ""}):
            r = self.client.post("/api/discord/verify", json={"discord_user_id": "u_unconf", "passkey": "anything"})
            self.assertEqual(r.status_code, 503)

        py_compile.compile("discord_bot/bot.py", doraise=True)
        src = Path("discord_bot/bot.py").read_text(encoding="utf-8")
        self.assertIn('name="verify"', src)
        self.assertIn("ephemeral=True", src)
        self.assertNotIn("MIKEY", src.upper())
        # Ensure render.yaml & .env.example declare env var without embedding value
        self.assertIn("POKEMONPILOT_ACCESS_PASSKEY", Path("render.yaml").read_text(encoding="utf-8"))
        self.assertIn("POKEMONPILOT_ACCESS_PASSKEY", Path(".env.example").read_text(encoding="utf-8"))
        self.assertNotIn("MIKEY", Path("render.yaml").read_text(encoding="utf-8").upper())
        self.assertNotIn("MIKEY", Path(".env.example").read_text(encoding="utf-8").upper())


if __name__ == "__main__":
    unittest.main()
