import os
import py_compile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app
from discord_bot.api_client import PilotAPIClient, PilotAPIError
from engine import account_service as acct
from engine import discord_security as sec
from engine import history_store


class TestDiscordFullIntegration(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_db = history_store.DB_PATH
        history_store.DB_PATH = Path(self._tmp.name) / "test_discord_full.db"
        sec.reset_rate_limits()
        self.client = app.app.test_client()

    def tearDown(self):
        history_store.DB_PATH = self._orig_db
        self._tmp.cleanup()

    def test_account_page_and_oauth_unconfigured_honest_503(self):
        page = self.client.get("/account")
        self.assertEqual(page.status_code, 200)
        self.assertIn("OAuth 2.0", page.get_data(as_text=True))

        with mock.patch.dict(os.environ, {"DISCORD_CLIENT_ID": "", "POKEMONPILOT_OAUTH_REDIRECT_URI": ""}, clear=False):
            r = self.client.get("/auth/discord/login")
            self.assertEqual(r.status_code, 503)

    def test_oauth_login_redirects_with_pkce_and_rejects_bad_state(self):
        with mock.patch.dict(os.environ, {
            "DISCORD_CLIENT_ID": "123456789",
            "DISCORD_CLIENT_SECRET": "secret-val",
            "POKEMONPILOT_OAUTH_REDIRECT_URI": "https://pokemonpilot.onrender.com/auth/discord/callback",
        }, clear=False):
            r = self.client.get("/auth/discord/login?discord_user_id=42&website_user_id=web42")
            self.assertEqual(r.status_code, 302)
            loc = r.headers.get("Location", "")
            self.assertIn("discord.com/oauth2/authorize", loc)
            self.assertIn("code_challenge_method=S256", loc)
            self.assertIn("state=", loc)

            bad_cb = self.client.get("/auth/discord/callback?state=invalid_state&code=abc")
            self.assertEqual(bad_cb.status_code, 400)

    def test_api_client_error_recovery_and_bot_compiles(self):
        # Verify bot source compiles cleanly & contains all 18 requested slash commands
        py_compile.compile("discord_bot/bot.py", doraise=True)
        py_compile.compile("discord_bot/api_client.py", doraise=True)
        bot_src = Path("discord_bot/bot.py").read_text(encoding="utf-8")
        for cmd in acct.ALL_BOT_COMMANDS:
            self.assertIn(f'name="{cmd}"', bot_src, f"Missing slash command /{cmd}")

        # Verify API client surfaces clean PilotAPIError on failure
        client = PilotAPIClient(base_url="http://127.0.0.1:9", timeout=0.5, retries=0)
        with self.assertRaises(PilotAPIError):
            client.account_status("123")

    def test_render_yaml_and_env_example_present(self):
        ry = Path("render.yaml").read_text(encoding="utf-8")
        self.assertIn("pokemonpilot-discord-bot", ry)
        self.assertIn("DISCORD_BOT_TOKEN", ry)
        self.assertTrue(Path(".env.example").exists())
        self.assertTrue(Path("discord_bot/requirements.txt").exists())


if __name__ == "__main__":
    unittest.main()
