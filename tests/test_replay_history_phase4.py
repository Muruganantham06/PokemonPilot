import tempfile
import unittest
from pathlib import Path

import app
from engine import history_store
from tests.test_replay_intelligence_phase1 import SINGLES_OU_LOG


class TestReplayHistoryPhase4(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.app.test_client()

    def test_save_filter_reopen_and_delete_replay_isolated_db(self):
        with tempfile.TemporaryDirectory() as td:
            orig_db = history_store.DB_PATH
            history_store.DB_PATH = Path(td) / "test_replay_hist.db"
            try:
                resp = self.client.post("/api/replay/intelligence", json={
                    "log": SINGLES_OU_LOG,
                    "player_name": "Alice",
                    "save_to_history": True,
                    "run_calc": False,
                })
                self.assertEqual(resp.status_code, 200)
                bid = resp.get_json()["battle_id"]
                self.assertIsNotNone(bid)

                # Filter & search
                lst = self.client.get("/api/history/battles?q=bob&format=gen9ou&result=win&sort=score_desc").get_json()
                self.assertEqual(len(lst["battles"]), 1)
                self.assertTrue(lst["battles"][0]["has_analysis"])

                # Non-matching filter
                empty = self.client.get("/api/history/battles?result=loss").get_json()
                self.assertEqual(len(empty["battles"]), 0)

                # Reopen full analysis via battle_id
                reopen = self.client.post("/api/replay/intelligence", json={"battle_id": bid})
                self.assertEqual(reopen.status_code, 200)
                self.assertEqual(reopen.get_json()["overview"]["opponent_name"], "Bob")
                self.assertIn("opponent_reconstruction", reopen.get_json())

                # Delete
                d_res = self.client.delete(f"/api/history/battle/{bid}")
                self.assertEqual(d_res.status_code, 200)
                after = self.client.get(f"/api/history/battle/{bid}")
                self.assertEqual(after.status_code, 404)
            finally:
                history_store.DB_PATH = orig_db

    def test_history_template_has_all_9_tabs_and_controls(self):
        html = self.client.get("/history").get_data(as_text=True)
        for label in (
            "1. Overview",
            "2. Turn-by-Turn",
            "3. Why You Won/Lost",
            "4. Opponent Team",
            "5. My Team Analysis",
            "6. Improve My Team",
            "7. Threat Analysis",
            "8. Counter Team",
            "9. Export & Save",
            "histSearch",
            "histFormatFilter",
            "histResultFilter",
            "histSort",
            "compareSelectedBattles",
            "replayFile",
        ):
            self.assertIn(label, html)


if __name__ == "__main__":
    unittest.main()
