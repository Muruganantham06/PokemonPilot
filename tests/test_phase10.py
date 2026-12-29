import tempfile
import unittest
from pathlib import Path
from unittest import mock

import engine.history_store as history_store
from app import app
from engine.live_controller import _choose_recommended_action


class TestPhase10ExpertCalcAI(unittest.TestCase):
    def test_arena_emits_smogon_calc_recommendation(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(history_store, "DB_PATH", Path(tmp) / "p10.db"):
                client = app.test_client()
                st = client.post("/api/arena/start", json={
                    "format": "gen9ou",
                    "bot_level": "expert",
                    "player_source": "random",
                    "bot_source": "random",
                }).get_json()
                self.assertEqual(st["status"], "active")
                rec = st.get("recommendation")
                self.assertIsNotNone(rec)
                self.assertEqual(rec["engine"], "smogon_calc_expert")
                self.assertTrue(rec["action"])
                self.assertTrue(rec["reason"])
                client.post("/api/arena/action", json={"session_id": st["session_id"], "action": "forfeit"})

    def test_live_controller_prefers_expert_calc_recommendation(self):
        fake_state = {
            "request": {
                "active": [{"moves": [
                    {"move": "Quick Attack", "id": "quickattack", "pp": 30},
                    {"move": "Headlong Rush", "id": "headlongrush", "pp": 5},
                ]}]
            },
            "recommendation": {
                "action": "move 2",
                "label": "Headlong Rush",
                "score": 96,
                "reason": "Guaranteed KO (108.4–127.6%)",
                "engine": "smogon_calc_expert",
            },
            "p1_side": [],
        }
        action, reason, conf = _choose_recommended_action(fake_state)
        self.assertEqual(action, "move 2")
        self.assertIn("Guaranteed KO", reason)
        self.assertGreaterEqual(conf, 0.9)

    def test_semi_auto_surfaces_real_calc_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(history_store, "DB_PATH", Path(tmp) / "p10_sa.db"):
                client = app.test_client()
                run = client.post("/api/battle/auto/start", json={
                    "mode": "semi_auto",
                    "format": "gen9ou",
                    "bot_level": "high",
                }).get_json()
                self.assertEqual(run["status"], "awaiting_user")
                self.assertTrue(run["pending_action"]["reason"])
                self.assertGreaterEqual(run["pending_action"]["confidence"], 0.76)
                client.post("/api/battle/auto/stop", json={"run_id": run["id"]})


if __name__ == "__main__":
    unittest.main()
