import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app as flask_app
import engine.account_service as acct
import engine.history_store as history_store
from engine.format_registry import get_registry_payload
from engine.generator_service import _canonicalize_paste_for_pokepaste
from engine.replay_intelligence import analyze_replay_intelligence


MINIMAL_LOG = "\n".join([
    "|player|p1|Alice|",
    "|player|p2|Bob|",
    "|tier|[Gen 9] OU",
    "|poke|p1|Great Tusk|",
    "|poke|p2|Kingambit, M|",
    "|turn|1",
    "|switch|p1a: Great Tusk|Great Tusk|100/100",
    "|switch|p2a: Kingambit|Kingambit, M|100/100",
    "|move|p2a: Kingambit|Sucker Punch|p1a: Great Tusk",
    "|win|Bob",
])


class TestFinalRelease(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_db = history_store.DB_PATH
        history_store.DB_PATH = Path(self._tmp.name) / "final_release.db"
        flask_app._ACCESS_RL.clear()
        self.client = flask_app.app.test_client()

    def tearDown(self):
        history_store.DB_PATH = self._orig_db
        self._tmp.cleanup()
        flask_app._ACCESS_RL.clear()

    def test_app_passkey_seven_one_time_gate(self):
        with mock.patch.dict(os.environ, {"POKEMONPILOT_APP_PASSKEY": "SEVEN", "POKEMONPILOT_API_KEY": "botsecret123"}, clear=False):
            r_home = self.client.get("/")
            self.assertEqual(r_home.status_code, 302)
            self.assertIn("/passkey", r_home.headers["Location"])

            r_api = self.client.get("/api/formats")
            self.assertEqual(r_api.status_code, 401)

            # Exempt endpoints stay reachable
            self.assertEqual(self.client.get("/health").status_code, 200)
            self.assertEqual(self.client.get("/passkey").status_code, 200)
            self.assertEqual(self.client.get("/api/discord/health").status_code, 200)
            # Bot X-API-Key bypasses browser passkey gate
            self.assertEqual(self.client.get("/api/formats", headers={"X-API-Key": "botsecret123"}).status_code, 200)

            # Wrong key rejected
            bad = self.client.post("/api/access/verify", json={"passkey": "WRONG"})
            self.assertEqual(bad.status_code, 403)

            # Correct key (case-insensitive) unlocks persistently
            ok = self.client.post("/api/access/verify", json={"passkey": "seven"})
            self.assertEqual(ok.status_code, 200)
            self.assertTrue(ok.get_json()["unlocked"])
            set_cookie = ok.headers.get("Set-Cookie", "")
            self.assertIn("pp_app_access=", set_cookie)
            self.assertIn("HttpOnly", set_cookie)

            # Returning visit requires no passkey prompt
            self.assertEqual(self.client.get("/").status_code, 200)
            self.assertEqual(self.client.get("/api/formats").status_code, 200)

            # Lock clears access
            self.client.post("/api/access/lock")
            self.assertEqual(self.client.get("/").status_code, 302)

    def test_discord_mikey_passkey_and_health(self):
        with mock.patch.dict(os.environ, {"POKEMONPILOT_ACCESS_PASSKEY": "MIKEY", "POKEMONPILOT_API_KEY": "k1"}, clear=False):
            h = self.client.get("/api/discord/health").get_json()
            self.assertTrue(h["ok"])
            self.assertTrue(h["api_key_configured"])
            self.assertTrue(h["passkey_configured"])
            self.assertNotIn("MIKEY", str(h))

            ok, code, payload = acct.verify_discord_passkey("999001", "mikey", discord_username="Tester")
            self.assertTrue(ok)
            self.assertEqual(code, 200)
            self.assertTrue(payload["verified"])

    def test_branding_pwa_and_optimized_assets(self):
        root = Path(flask_app.app.root_path)
        self.assertFalse((root / "live_coach_extension").exists())
        for icon in ("captain-pikachu-3d.png", "captain-pikachu-3d.webp", "icon-192.png", "icon-512.png", "icon-maskable-512.png"):
            self.assertTrue((root / "static" / "art" / icon).exists(), f"Missing {icon}")
        for bg in ("beach", "cave", "champion", "ruins", "sky", "volcano"):
            webp = root / "static" / "art" / "bg" / f"{bg}.webp"
            self.assertTrue(webp.exists(), f"Missing WebP bg: {bg}.webp")
            self.assertLess(webp.stat().st_size, 200_000, f"{bg}.webp not compressed enough")

        for tpl in (root / "templates").glob("*.html"):
            txt = tpl.read_text(encoding="utf-8")
            self.assertNotIn("captain-pikachu-art.png", txt, f"Stale 2D logo in {tpl.name}")
            self.assertNotIn("3D Sirfetch'd", txt, f"Stale Sirfetch'd logo alt text in {tpl.name}")

        mf = self.client.get("/static/manifest.json")
        self.assertEqual(mf.status_code, 200)
        mf_data = mf.get_json()
        self.assertTrue(any("icon-192.png" in i["src"] for i in mf_data["icons"]))
        self.assertTrue(any(i.get("purpose") == "maskable" for i in mf_data["icons"]))
        mf.close()

    def test_gzip_and_cache_headers(self):
        r = self.client.get("/api/formats", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get("Content-Encoding"), "gzip")

        s = self.client.get("/static/art/icon-192.png")
        self.assertEqual(s.status_code, 200)
        self.assertIn("max-age=", s.headers.get("Cache-Control", ""))
        s.close()

    def test_all_showdown_formats_loaded(self):
        reg = get_registry_payload()
        self.assertGreaterEqual(reg["totalFormats"], 300)
        ids = {f["id"] for f in reg["formats"]}
        for required in ("gen9ou", "gen9nationaldex", "gen9championsou", "gen9championsnatdexdraft", "gen9nationaldexdoubles"):
            self.assertIn(required, ids)

    def test_battle_fx_28_bgs_sfx_and_arena_gimmicks(self):
        fx_res = self.client.get("/static/battle-fx.js")
        fx_js = fx_res.get_data(as_text=True)
        fx_res.close()
        for tok in ("champion.webp", "volcano.webp", "tournament", "glacier", "sky_city", "SFX", "faint()", "switchIn()"):
            self.assertIn(tok, fx_js)
        arena_js = (Path(flask_app.app.root_path) / "arena-session.js").read_text(encoding="utf-8")
        self.assertIn("canMegaEvo", arena_js)
        self.assertIn("canZMove", arena_js)

    def test_pvp_private_room_online_and_unlimited_db_teams(self):
        r1 = self.client.post("/api/pvp/auth/register", json={"username": "HostOne", "password": "password123", "confirm_password": "password123"}).get_json()
        r2 = self.client.post("/api/pvp/auth/register", json={"username": "FriendTwo", "password": "password123", "confirm_password": "password123"}).get_json()
        h1 = {"Authorization": f"Bearer {r1['token']}"}
        h2 = {"Authorization": f"Bearer {r2['token']}"}

        # Online indicator
        on = self.client.get("/api/pvp/online")
        self.assertEqual(on.status_code, 200)
        self.assertIn("online_count", on.get_json())

        # Private room (random format so no external team validation delay)
        room = self.client.post("/api/pvp/rooms/create", json={"format": "gen9randombattle"}, headers=h1).get_json()
        self.assertEqual(len(room["code"]), 6)

        joined = self.client.post("/api/pvp/rooms/join", json={"code": room["code"]}, headers=h2).get_json()
        self.assertEqual(joined["status"], "matched")
        mid = joined["match_id"]
        # Cleanly forfeit test match
        self.client.post(f"/api/pvp/match/{mid}/forfeit", headers=h1)

        # Save, list, delete, and Clear Data for per-user DB teams
        team_payload = [{"species": "Pikachu", "item": "Light Ball", "ability": "Static", "moves": ["Volt Tackle", "Knock Off", "Surf", "Fake Out"]}]
        saved = self.client.post("/api/pvp/teams", json={"name": "Squad A", "format": "gen9ou", "team": team_payload}, headers=h1)
        self.assertEqual(saved.status_code, 201)
        tid = saved.get_json()["team"]["id"]
        self.client.post("/api/pvp/teams", json={"name": "Squad B", "format": "gen9ou", "team": team_payload}, headers=h1)

        lst = self.client.get("/api/pvp/teams", headers=h1).get_json()["teams"]
        self.assertEqual(len(lst), 2)
        self.assertEqual(len(self.client.get("/api/pvp/teams", headers=h2).get_json()["teams"]), 0)

        self.assertEqual(self.client.delete(f"/api/pvp/teams/{tid}", headers=h1).status_code, 200)
        cleared = self.client.delete("/api/pvp/account/data", headers=h1).get_json()
        self.assertTrue(cleared["cleared"])
        self.assertEqual(cleared["deleted_teams"], 1)
        self.assertEqual(len(self.client.get("/api/pvp/teams", headers=h1).get_json()["teams"]), 0)

    def test_replay_reconstructor_zero_blank_predicted_team(self):
        res = analyze_replay_intelligence(MINIMAL_LOG, player_name="Alice", run_calc=False)
        pred_team = res["predicted_complete_team"]
        self.assertEqual(len(pred_team), 1)
        mon = pred_team[0]
        self.assertTrue(mon["item"])
        self.assertTrue(mon["ability"])
        self.assertTrue(mon["nature"])
        self.assertTrue(mon["evs"])
        self.assertTrue(mon["ivs"])
        self.assertEqual(len(mon["moves"]), 4)
        self.assertIn("Kingambit (M) @", res["predicted_complete_paste"])
        self.assertIn("Ability:", res["predicted_complete_paste"])
        self.assertIn("EVs:", res["predicted_complete_paste"])

    def test_pokepaste_canonicalization(self):
        raw = "Urshi (urshifu rapid strike) (M) @ Mystic\u2019s Water\nAbility: Unseen Fist\n- Surging Strikes"
        norm = _canonicalize_paste_for_pokepaste(raw)
        self.assertIn("Urshi (Urshifu-Rapid-Strike) (M) @ Mystic's Water", norm)

    def test_phase2_discord_sync_and_import_ui(self):
        # Discord bot source contains upgraded commands & startup health check
        bot_src = (Path(flask_app.app.root_path) / "discord_bot" / "bot.py").read_text(encoding="utf-8")
        for tok in ('name="import-pokepaste"', 'name="status"', "get_pokemon_info", "create_pokepaste", "health_check"):
            self.assertIn(tok, bot_src, f"Missing Discord bot upgrade: {tok}")

        # Dynamic auto-sync discovers all downloaded stats JSONs
        from engine.data_sync_service import get_sync_status
        st = get_sync_status()
        self.assertGreaterEqual(len(st["tracked_formats"]), 30)
        self.assertIn("auto_sync_enabled", st)

        # Team Builder Import Modal supports PokéPaste URL import
        team_html = self.client.get("/team").get_data(as_text=True)
        self.assertIn("importPokepasteUrl", team_html)
        self.assertIn("/api/pokepaste/import", team_html)
        self.assertIn('value="PokémonPilot"', team_html)

        # Account page has live Discord health diagnostics; Settings has data sync button
        acc_html = self.client.get("/account").get_data(as_text=True)
        self.assertIn("/api/discord/health", acc_html)
        set_html = self.client.get("/settings").get_data(as_text=True)
        self.assertIn("triggerDataSync", set_html)
        # Battle Assistant tab no longer says Overlay Settings
        ba_html = self.client.get("/battle-assistant").get_data(as_text=True)
        self.assertNotIn("Overlay Settings", ba_html)
        self.assertIn("Manual Paste Guide", ba_html)


if __name__ == "__main__":
    unittest.main()
