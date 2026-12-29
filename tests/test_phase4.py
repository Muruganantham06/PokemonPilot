import tempfile
import unittest
from pathlib import Path
from unittest import mock

import engine.history_store as history_store
from app import app
from engine.post_battle_coach import generate_coaching_report


class TestPhase4CoachAndHistory(unittest.TestCase):
    def test_post_battle_coach_verdicts(self):
        turns = [
            {
                "turn": 1, "player_active": "Great Tusk", "opp_active": "Gholdengo",
                "chosen_choice": "move 1", "chosen_label": "Headlong Rush", "chosen_score": 88,
                "chosen_is_immune": False, "best_choice": "move 1", "best_label": "Headlong Rush",
                "best_score": 88, "best_reason": "Super effective (2x)",
            },
            {
                "turn": 2, "player_active": "Great Tusk", "opp_active": "Gholdengo",
                "chosen_choice": "move 2", "chosen_label": "Close Combat", "chosen_score": -20,
                "chosen_is_immune": True, "best_choice": "move 1", "best_label": "Headlong Rush",
                "best_score": 88, "best_reason": "Super effective (2x)",
            },
            {
                "turn": 3, "player_active": "Great Tusk", "opp_active": "Landorus-Therian",
                "chosen_choice": "move 3", "chosen_label": "Ice Spinner", "chosen_score": 68,
                "chosen_is_immune": False, "best_choice": "move 4", "best_label": "Stealth Rock",
                "best_score": 78, "best_reason": "Hazard setup",
            },
        ]
        report = generate_coaching_report(turns, result="win", bot_level="high")
        self.assertEqual(report["turns_analyzed"], 3)
        self.assertEqual(report["counts"]["excellent"], 1)
        self.assertEqual(report["counts"]["mistake"], 1)
        self.assertEqual(report["counts"]["reasonable"], 1)
        self.assertIn("Attacked into immunity", report["recurring_tags"])
        self.assertGreater(len(report["recommendations"]), 0)

    def test_sqlite_history_store_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            test_db = Path(tmp) / "test_history.db"
            with mock.patch.object(history_store, "DB_PATH", test_db):
                bid = history_store.save_battle_record(
                    source="arena",
                    format_id="gen9ou",
                    result="win",
                    turns=18,
                    performance_score=84,
                    bot_level="high",
                    opponent_label="Test Bot",
                    coaching={"counts": {"mistake": 1, "suboptimal": 0, "excellent": 10}, "recurring_tags": ["Missed hazard setup"]},
                )
                self.assertGreater(bid, 0)
                battles = history_store.list_battles()
                self.assertEqual(len(battles), 1)
                self.assertEqual(battles[0]["result"], "win")
                detail = history_store.get_battle_detail(bid)
                self.assertEqual(detail["performance_score"], 84)
                stats = history_store.get_training_stats()
                self.assertEqual(stats["total_battles"], 1)
                self.assertEqual(stats["win_rate"], 100.0)
                self.assertEqual(stats["by_difficulty"][0]["level"], "high")


class TestPhase4ArenaRoutes(unittest.TestCase):
    def test_arena_lifecycle_and_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            test_db = Path(tmp) / "arena_history.db"
            with mock.patch.object(history_store, "DB_PATH", test_db):
                client = app.test_client()
                self.assertEqual(client.get("/arena").status_code, 200)
                self.assertEqual(client.get("/history").status_code, 200)

                opts = client.get("/api/arena/options").get_json()
                self.assertEqual([b["id"] for b in opts["bot_levels"]], ["low", "balanced", "high", "expert"])
                self.assertGreaterEqual(len(opts["team_sources"]), 4)

                start = client.post("/api/arena/start", json={
                    "format": "gen9ou",
                    "bot_level": "high",
                    "player_source": "random",
                    "bot_source": "sample",
                    "bot_sample_index": 0,
                })
                self.assertEqual(start.status_code, 200, start.get_json())
                st = start.get_json()
                self.assertEqual(st["status"], "active")
                self.assertTrue(st["p1_active"])
                self.assertTrue(st["p2_active"])
                sid = st["session_id"]

                # Submit one real move turn
                mv = client.post("/api/arena/action", json={"session_id": sid, "action": "move 1"})
                self.assertEqual(mv.status_code, 200)
                st2 = mv.get_json()
                self.assertIn(st2["status"], ("active", "finished"))

                # If still active, forfeit cleanly to trigger Coach Report + SQLite save
                if st2["status"] == "active":
                    fin = client.post("/api/arena/action", json={"session_id": sid, "action": "forfeit"}).get_json()
                else:
                    fin = st2

                self.assertEqual(fin["status"], "finished")
                self.assertIsNotNone(fin["coaching"])
                self.assertIsNotNone(fin["battle_id"])

                hist = client.get("/api/history/battles").get_json()
                self.assertEqual(hist["stats"]["total_battles"], 1)


if __name__ == "__main__":
    unittest.main()
