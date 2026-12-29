import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import engine.history_store as history_store
from app import app
from engine.win_probability import estimate_win_probability


class TestPhase5WinProbability(unittest.TestCase):
    def test_exact_sum_100_and_uncertainty(self):
        cases = [
            dict(player_alive=6, opp_alive=6, player_hp_avg=100, opp_hp_avg=100, opp_revealed_count=1, turn=1),
            dict(player_alive=5, opp_alive=2, player_hp_avg=85, opp_hp_avg=40, player_active="Great Tusk", opp_active="Gholdengo", player_faster=True, opp_revealed_count=6, turn=14),
            dict(player_alive=1, opp_alive=5, player_hp_avg=20, opp_hp_avg=90, opp_revealed_count=4, turn=10),
        ]
        for kwargs in cases:
            wp = estimate_win_probability(**kwargs)
            self.assertEqual(wp["player_win_pct"] + wp["opponent_win_pct"], 100)
            self.assertIn(wp["model_confidence_label"], ("Low", "Medium", "High"))
            self.assertIsInstance(wp["data_uncertainty"], list)
            self.assertGreater(len(wp["key_factors"]), 0)

        # Winning state > losing state
        win_wp = estimate_win_probability(player_alive=5, opp_alive=2, player_hp_avg=80, opp_hp_avg=40)
        lose_wp = estimate_win_probability(player_alive=2, opp_alive=5, player_hp_avg=40, opp_hp_avg=80)
        self.assertGreater(win_wp["player_win_pct"], 70)
        self.assertLess(lose_wp["player_win_pct"], 30)


class TestPhase5LiveModesAndSafety(unittest.TestCase):
    def test_adapters_and_win_prob_routes(self):
        client = app.test_client()
        ad = client.get("/api/battle/adapters")
        self.assertEqual(ad.status_code, 200)
        data = ad.get_json()
        self.assertEqual(data["modes"], ["suggestion", "semi_auto", "full_auto"])
        self.assertEqual(data["battle_limits"], [1, 2, 3, 4, 5])
        self.assertGreaterEqual(len(data["adapters"]), 4)

        wp = client.post("/api/battle/win-prob", json={"player_alive": 4, "opp_alive": 4, "player_active": "Great Tusk", "opp_active": "Gholdengo"}).get_json()
        self.assertEqual(wp["player_win_pct"] + wp["opponent_win_pct"], 100)

    def test_suggestion_semi_auto_and_emergency_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(history_store, "DB_PATH", Path(tmp) / "p5_a.db"):
                client = app.test_client()
                # Mode 1: Suggestion never auto-executes
                s1 = client.post("/api/battle/auto/start", json={"mode": "suggestion", "format": "gen9ou"}).get_json()
                self.assertEqual(s1["status"], "awaiting_user")
                self.assertEqual(len(s1["action_log"]), 0)
                client.post("/api/battle/auto/stop", json={"run_id": s1["id"]})

                # Mode 2: Semi-Auto requires approval, supports manual override & STOP
                s2 = client.post("/api/battle/auto/start", json={"mode": "semi_auto", "format": "gen9ou"}).get_json()
                self.assertEqual(s2["status"], "awaiting_user")
                self.assertTrue(s2["pending_action"]["requires_approval"])

                a1 = client.post("/api/battle/auto/approve", json={"run_id": s2["id"], "approved": True}).get_json()
                self.assertGreaterEqual(len(a1["action_log"]), 1)
                self.assertEqual(a1["action_log"][0]["approval"], "user_approved")

                if a1["status"] == "awaiting_user":
                    a2 = client.post("/api/battle/auto/approve", json={"run_id": s2["id"], "approved": False, "override_action": "forfeit"}).get_json()
                    self.assertEqual(a2["action_log"][-1]["approval"], "manual_override")

                stopped = client.post("/api/battle/auto/stop", json={"run_id": s2["id"]}).get_json()
                self.assertEqual(stopped["status"], "stopped")
                # Subsequent approvals blocked after STOP
                blocked = client.post("/api/battle/auto/approve", json={"run_id": s2["id"], "approved": True})
                self.assertEqual(blocked.status_code, 400)

    def test_full_auto_respects_battle_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(history_store, "DB_PATH", Path(tmp) / "p5_b.db"):
                client = app.test_client()
                run = client.post("/api/battle/auto/start", json={
                    "mode": "full_auto",
                    "format": "gen9ou",
                    "battle_limit": 2,
                    "bot_level": "low",
                }).get_json()
                run_id = run["id"]

                for _ in range(120):
                    st = client.get(f"/api/battle/auto/status/{run_id}").get_json()
                    if st["status"] in ("completed", "stopped", "error", "paused_low_confidence"):
                        break
                    time.sleep(0.25)

                self.assertEqual(st["status"], "completed", st)
                self.assertEqual(st["completed_battles"], 2)
                self.assertEqual(st["remaining_battles"], 0)
                self.assertGreater(len(st["action_log"]), 0)
                self.assertEqual(st["win_prob"]["player_win_pct"] + st["win_prob"]["opponent_win_pct"], 100)


if __name__ == "__main__":
    unittest.main()
