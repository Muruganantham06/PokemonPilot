import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import app
from engine import history_store
from engine import pvp_matchmaker as mm
from engine import pvp_store as store
from engine.generator_service import import_from_pokepaste
from engine.multiformat_generator import generate_multiformat_teams
from engine.team_reconstructor import reconstruct_opponent_team


class TestPlatformUpgrade(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_db = history_store.DB_PATH
        history_store.DB_PATH = Path(self._tmp.name) / "test_pvp.db"
        store.reset_auth_rate_limits()
        mm.reset_queue()
        self.client = app.app.test_client()

    def tearDown(self):
        mm.reset_queue()
        history_store.DB_PATH = self._orig_db
        self._tmp.cleanup()

    def test_pwa_adaptive_theme_and_favorite_format_first(self):
        self.assertEqual(self.client.get("/static/manifest.json").status_code, 200)
        self.assertEqual(self.client.get("/sw.js").status_code, 200)
        self.assertEqual(self.client.get("/offline").status_code, 200)
        self.assertEqual(self.client.get("/my-teams").status_code, 200)
        self.assertEqual(self.client.get("/pvp-arena").status_code, 200)

        theme_js = self.client.get("/static/theme.js").get_data(as_text=True)
        self.assertIn("prefers-color-scheme", theme_js)
        self.assertIn("serviceWorker", theme_js)
        self.assertIn("beforeinstallprompt", theme_js)

        fmt_js = self.client.get("/static/format-selector.js").get_data(as_text=True)
        self.assertIn("★ Favorite Formats", fmt_js)

    def test_overlay_and_tampermonkey_removed_from_assistant_ui(self):
        ba_html = self.client.get("/battle-assistant").get_data(as_text=True)
        self.assertNotIn("live-coach/extension", ba_html)
        self.assertIn("manual, read-only", ba_html.lower())

        bt_html = self.client.get("/battle").get_data(as_text=True)
        self.assertNotIn("pokemonpilot-showdown-reader.user.js", bt_html)

    def test_generator_5_line_explanations_and_team_strategy(self):
        res = generate_multiformat_teams("gen9ou", count=1)
        self.assertEqual(len(res["teams"]), 1)
        t = res["teams"][0]
        self.assertIn("strategy", t)
        self.assertTrue(t["strategy"]["game_plan"])
        self.assertTrue(t["strategy"]["win_condition"])
        for mon in t["pokemon"]:
            self.assertGreaterEqual(len(mon.get("explanation_lines") or []), 5, mon.get("name"))
            joined = " ".join(mon["explanation_lines"])
            self.assertIn("Item Choice:", joined)
            self.assertIn("Teammate Synergy:", joined)

    def test_pokepaste_import_ssrf_guard(self):
        with self.assertRaises(ValueError):
            import_from_pokepaste("http://127.0.0.1:5000/secret")
        with self.assertRaises(ValueError):
            import_from_pokepaste("not-a-paste-id")

    def test_pvp_auth_scrypt_reset_and_rate_limit(self):
        # Register P1
        r1 = self.client.post("/api/pvp/auth/register", json={"username": "RedChamp", "password": "password123", "confirm_password": "password123"})
        self.assertEqual(r1.status_code, 201)
        t1 = r1.get_json()["token"]
        # Duplicate username rejected (case-insensitive)
        dup = self.client.post("/api/pvp/auth/register", json={"username": "redchamp", "password": "password123", "confirm_password": "password123"})
        self.assertEqual(dup.status_code, 400)
        # Wrong password rejected
        bad = self.client.post("/api/pvp/auth/login", json={"username": "RedChamp", "password": "wrong"})
        self.assertEqual(bad.status_code, 401)
        # Valid login works
        ok = self.client.post("/api/pvp/auth/login", json={"username": "RedChamp", "password": "password123"})
        self.assertEqual(ok.status_code, 200)
        # Me returns real profile
        me = self.client.get("/api/pvp/auth/me", headers={"Authorization": f"Bearer {t1}"}).get_json()
        self.assertEqual(me["account"]["username"], "RedChamp")
        self.assertEqual(me["account"]["rating"], 1000)

        # Password reset flow (dev token mode explicitly enabled for test)
        with mock.patch.dict(os.environ, {"POKEMONPILOT_ALLOW_DEV_RESET_TOKEN": "1"}):
            req = self.client.post("/api/pvp/auth/password-reset/request", json={"username": "RedChamp"}).get_json()
            rst = self.client.post("/api/pvp/auth/password-reset/confirm", json={"token": req["dev_reset_token"], "new_password": "newpassword456"})
            self.assertEqual(rst.status_code, 200)
        # Old session revoked & new password works
        self.assertEqual(self.client.get("/api/pvp/auth/me", headers={"Authorization": f"Bearer {t1}"}).status_code, 401)
        self.assertEqual(self.client.post("/api/pvp/auth/login", json={"username": "RedChamp", "password": "newpassword456"}).status_code, 200)

    def test_pvp_matchmaker_rules_30s_timeout_and_elo_history(self):
        a1 = store.register_account("PlayerOne", "pass1234", "pass1234")["account"]
        a2 = store.register_account("PlayerTwo", "pass1234", "pass1234")["account"]

        # Intended matchmaking window is 30 seconds for real queue joins.
        self.assertEqual(mm.QUEUE_TIMEOUT_SEC, 30.0)

        # Controlled clock: freeze pvp_matchmaker's monotonic clock inside this
        # block so neither the incompatible-format join's stale sweep nor the
        # background janitor thread (which also calls cleanup_expired every 1s)
        # can consume the expired ticket before this test observes it.
        t0 = time.monotonic()

        class _FrozenClock:
            def monotonic(self):
                return t0

        with mock.patch.object(mm, "time", _FrozenClock()):
            # Self-match prevented & duplicate queue returns existing ticket
            pair, t1 = mm.join_queue(a1, "gen9ou", "ranked", [], timeout_sec=0.25)
            self.assertIsNone(pair)
            self.assertEqual(t1["status"], "searching")
            pair_dup, _ = mm.join_queue(a1, "gen9ou", "ranked", [], timeout_sec=0.25)
            self.assertIsNone(pair_dup)

            # Incompatible format does NOT match!
            pair_bad, _ = mm.join_queue(a2, "gen9nationaldex", "ranked", [], timeout_sec=1.0)
            self.assertIsNone(pair_bad)

            # Timeout expires cleanly after window (NO fake bot match!)
            exp = mm.cleanup_expired(now=t0 + 0.35)
            self.assertTrue(any(e["account_id"] == a1["id"] for e in exp))

        # Compatible format matches 2 real humans!
        mm.reset_queue()
        mm.join_queue(a1, "gen9ou", "ranked", [])
        pair_ok, _ = mm.join_queue(a2, "gen9ou", "ranked", [])
        self.assertIsNotNone(pair_ok)
        self.assertNotEqual(pair_ok[0]["account_id"], pair_ok[1]["account_id"])

        # Completed ranked match updates Elo + persists replay history
        res = store.record_completed_match(
            match_id="m_test_1",
            format_id="gen9ou",
            mode="ranked",
            p1_account_id=a1["id"],
            p2_account_id=a2["id"],
            winner_side="p1",
            result_reason="battle",
            turns=14,
            duration_sec=180,
            battle_log=["— Turn 1 —", "PlayerOne won!"],
        )
        self.assertGreater(res["p1_rating_after"], 1000)
        self.assertLess(res["p2_rating_after"], 1000)
        lb = self.client.get("/api/pvp/leaderboard").get_json()["leaderboard"]
        self.assertEqual(lb[0]["username"], "PlayerOne")
        self.assertIsNotNone(store.get_match_replay("m_test_1"))

    def test_replay_best_estimate_keeps_honest_provenance(self):
        parsed = {
            "format": "gen9ou",
            "opp_side": "p2",
            "speed_observations": [],
            "roster": {
                "opponent": {
                    "Great Tusk": {
                        "level": 100,
                        "level_confidence": "CONFIRMED",
                        "gender": None,
                        "gender_confidence": "UNKNOWN",
                        "revealed_moves": {"Headlong Rush": 1},
                        "revealed_item": "Heavy-Duty Boots",
                        "item_confidence": "CONFIRMED",
                        "revealed_ability": None,
                        "ability_confidence": "UNKNOWN",
                        "revealed_tera": None,
                        "tera_confidence": "UNKNOWN",
                        "knockouts_scored": 1,
                        "damage_dealt_pct": 85.0,
                        "damage_taken_pct": 20.0,
                        "fainted": False,
                        "turns_active": 3,
                    }
                }
            },
        }
        rec = reconstruct_opponent_team(parsed)["pokemon"][0]
        # Strict honesty field remains None/UNKNOWN
        self.assertIsNone(rec["estimated_evs"])
        self.assertIsNone(rec["revealed_ability"])
        # Separate best_estimate fills plausible legal suggestions labeled honestly
        be = rec["best_estimate"]
        self.assertEqual(be["item_status"], "Confirmed from replay")
        self.assertEqual(be["ability_status"], "Predicted")
        self.assertEqual(be["moves"][0]["label"], "Confirmed from replay")
        self.assertGreaterEqual(len(be["moves"]), 2)

    def test_arena_has_mega_and_z_controls_and_local_teams_js(self):
        arena = self.client.get("/arena").get_data(as_text=True)
        self.assertIn("megaWrap", arena)
        self.assertIn("zWrap", arena)
        self.assertIn("/pvp-arena", arena)
        lt = self.client.get("/static/local-teams.js").get_data(as_text=True)
        self.assertIn("indexedDB", lt)
        self.assertIn("pokemonpilot_local_teams", lt)
        self.assertIn("exportAllBackup", lt)


if __name__ == "__main__":
    unittest.main()
