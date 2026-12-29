import unittest

import app as flask_app
from engine.arena_engine import start_arena_battle, submit_arena_action


class TestMultiFormatPhase2(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.app.test_client()

    def test_real_stats_endpoints_uu_ubers_doubles(self):
        for fmt in ("gen9uu", "gen9ubers", "gen9doublesou"):
            res = self.client.get(f"/api/stats/{fmt}?limit=15")
            self.assertEqual(res.status_code, 200, f"Stats failed for {fmt}")
            data = res.get_json()
            self.assertEqual(data["format"], fmt)
            self.assertGreater(data["battles"], 1000)
            self.assertGreaterEqual(len(data["usage_rankings"]), 10)
            top = data["usage_rankings"][0]
            self.assertIn("name", top)
            self.assertGreater(top["usage_weighted"], 0)

        # Missing snapshot returns clean 404 with fetch hint
        r_miss = self.client.get("/api/stats/gen9doublesuu")
        self.assertEqual(r_miss.status_code, 404)
        self.assertIn("fetch", r_miss.get_json().get("error", "").lower())

    def test_arena_random_battle_starts_and_plays(self):
        start = start_arena_battle({
            "format": "gen9randombattle",
            "bot_level": "balanced",
        })
        self.assertEqual(start["format"], "gen9randombattle")
        self.assertEqual(start["status"], "active")
        self.assertEqual(len(start["p1_side"]), 6)
        self.assertTrue(start["p1_active"])
        self.assertTrue(start["p2_active"])
        self.assertIsNotNone(start["request"])

        # Play 1 real move and cleanly forfeit
        s2 = submit_arena_action(start["session_id"], "move 1")
        self.assertIn(s2["status"], ("active", "finished"))
        if s2["status"] == "active":
            done = submit_arena_action(start["session_id"], "forfeit")
            self.assertEqual(done["status"], "finished")
            self.assertEqual(done["winner"], "Opponent")

    def test_history_and_analytics_templates_updated(self):
        hist = self.client.get("/history").get_data(as_text=True)
        self.assertIn("histFormatFilter", hist)

        ana = self.client.get("/analytics").get_data(as_text=True)
        for fmt in ("gen9ubers", "gen9uu", "gen9doublesou"):
            self.assertIn(fmt, ana)
        self.assertIn("/api/stats/", ana)


if __name__ == "__main__":
    unittest.main()
