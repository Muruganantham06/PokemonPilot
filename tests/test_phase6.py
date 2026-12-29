import unittest

from app import app
from engine.ai_coach import answer_coach_question
from engine.analytics_engine import get_format_analytics


class TestPhase6AnalyticsAndCoach(unittest.TestCase):
    def test_format_isolation_and_freshness(self):
        ou = get_format_analytics("gen9ou", limit=20)
        nd = get_format_analytics("gen9nationaldex", limit=20)
        self.assertNotEqual(ou["battles"], nd["battles"])
        self.assertEqual(ou["format"], "gen9ou")
        self.assertEqual(nd["format"], "gen9nationaldex")
        self.assertIn("source", ou)
        self.assertIn("freshness", ou)
        # Speed tiers sorted descending
        ou_spe = [s["effective_speed"] for s in ou["speed_tiers"]]
        self.assertEqual(ou_spe, sorted(ou_spe, reverse=True))
        # NatDex never populates top_tera
        self.assertTrue(all(r["top_tera"] == "" for r in nd["usage_rankings"]))

    def test_ai_coach_intents_grounded(self):
        c1 = answer_coach_question("How do I counter Kingambit?", format_id="gen9ou")
        self.assertEqual(c1["intent"], "counters")
        self.assertIn("Gen 9 OU", c1["source"])

        c2 = answer_coach_question("Best set for Gholdengo?", format_id="gen9ou")
        self.assertEqual(c2["intent"], "moveset")
        self.assertIn("Gholdengo", c2["answer"])

        c3 = answer_coach_question("Does Iron Valiant outspeed Roaring Moon?", format_id="gen9ou")
        self.assertEqual(c3["intent"], "speed_compare")
        self.assertIn("Speed", c3["answer"])

        c4 = answer_coach_question("What is top meta right now?", format_id="gen9ou")
        self.assertEqual(c4["intent"], "meta_overview")
        self.assertGreater(len(c4["highlights"]), 0)

        c5 = answer_coach_question("How is my Arena win rate?", format_id="gen9ou")
        self.assertEqual(c5["intent"], "training_stats")

    def test_all_10_pages_and_phase6_apis(self):
        client = app.test_client()
        for url in [
            "/", "/team", "/generator", "/evolution", "/calculator",
            "/arena", "/battle", "/analytics", "/history", "/settings",
        ]:
            res = client.get(url)
            self.assertEqual(res.status_code, 200, f"GET {url} returned {res.status_code}")

        r_an = client.get("/api/analytics/gen9ou?limit=15")
        self.assertEqual(r_an.status_code, 200)
        self.assertEqual(len(r_an.get_json()["usage_rankings"]), 15)

        r_coach = client.post("/api/coach/ask", json={"question": "How do I counter Great Tusk?", "format": "gen9ou"})
        self.assertEqual(r_coach.status_code, 200)
        self.assertIn("Great Tusk", r_coach.get_json()["answer"])

        r_empty = client.post("/api/coach/ask", json={"question": "   "})
        self.assertEqual(r_empty.status_code, 400)


if __name__ == "__main__":
    unittest.main()
