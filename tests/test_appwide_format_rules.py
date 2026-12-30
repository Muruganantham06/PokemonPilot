import unittest

import app


class TestAppWideFormatRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.app.test_client()

    def test_format_rules_endpoint_matches_official_ruletable(self):
        cases = {
            "gen9ou": dict(allowTera=True, evLimit=510, defaultLevel=100, sleepMovesClause=True, sleepClause=False),
            "gen9nationaldex": dict(allowTera=False, allowMega=True, allowZ=True, sleepClause=True),
            "gen9lc": dict(maxLevel=5, defaultLevel=5, allowTera=True),
            "gen9championsou": dict(adjustLevel=50, evLimit=66, itemClause=True, allowTera=False, allowMega=True),
            "gen9championsvgc2026regma": dict(adjustLevel=50, evLimit=66, pickedTeamSize=4, itemClause=True, openTeamSheets=True),
            "gen9almostanyability": dict(allowTera=False, abilityClause=True),
            "gen9balancedhackmons": dict(allowTera=False, evLimit=None),
            "gen91v1": dict(maxTeamSize=3, pickedTeamSize=1, allowTera=False),
            "gen8ou": dict(allowTera=False, allowDynamax=False, sleepClause=True),
            "gen7ou": dict(allowMega=True, allowZ=True, allowTera=False),
            "gen1ou": dict(allowAbilities=False, allowItems=False, allowTera=False),
        }
        for fmt_id, expected in cases.items():
            resp = self.client.get(f"/api/formats/{fmt_id}/rules")
            self.assertEqual(resp.status_code, 200, fmt_id)
            data = resp.get_json()
            rules = data["rules"]
            self.assertTrue(rules.get("ruleSummary"), f"{fmt_id} missing ruleSummary")
            for k, val in expected.items():
                self.assertEqual(rules.get(k), val, f"{fmt_id}.{k}: expected {val}, got {rules.get(k)}")

        missing = self.client.get("/api/formats/gen9fakeformat999/rules")
        self.assertEqual(missing.status_code, 404)

    def test_validate_returns_format_info_with_rules(self):
        resp = self.client.post("/api/team/validate", json={"format": "gen9ou", "team": []})
        self.assertIn(resp.status_code, (200, 400))
        if resp.status_code == 200:
            data = resp.get_json()
            self.assertIn("format_info", data)
            self.assertIn("rules", data["format_info"])

    def test_all_pages_return_200_and_wire_global_formats(self):
        routes = [
            "/", "/generator", "/team", "/calculator", "/evolution",
            "/arena", "/history", "/analytics", "/battle", "/live-coach",
            "/compare", "/settings",
        ]
        for route in routes:
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 200, f"Route {route} failed")
            html = resp.get_data(as_text=True)
            self.assertIn("pp:format-change", html, f"{route} missing pp:format-change listener")

        fs_js = self.client.get("/static/format-selector.js").get_data(as_text=True)
        self.assertIn("renderGlobalRulesBar", fs_js)
        self.assertIn("getRules", fs_js)
        self.assertIn("readyState", fs_js)
        fs_css = self.client.get("/static/format-selector.css").get_data(as_text=True)
        self.assertIn("#ppGlobalRulesBar", fs_css)

        # Extra-tier analytics returns 200 directly (no 400 console error)
        uu = self.client.get("/api/analytics/gen9uu")
        self.assertEqual(uu.status_code, 200)
        self.assertGreater(len(uu.get_json().get("speed_tiers", [])), 0)


if __name__ == "__main__":
    unittest.main()
