import unittest

import app as flask_app
from engine.format_registry import (
    format_exists,
    get_categories,
    get_format,
    get_registry_payload,
    get_unavailable_requested,
    list_formats,
)


class TestMultiFormatRegistry(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.app.test_client()

    def test_registry_covers_all_8_categories_with_zero_fake_ids(self):
        payload = get_registry_payload()
        self.assertEqual(payload["source"], "pokemon-showdown")
        self.assertGreaterEqual(payload["totalFormats"], 65)

        cat_ids = {c["id"] for c in get_categories()}
        for req in ("featured", "nationaldex", "champions", "singles", "doubles", "om", "randomized", "past_gens"):
            self.assertIn(req, cat_ids)
            self.assertGreater(len(list_formats(category=req)), 0, f"Empty category: {req}")

        # Requested items not present in pokemon-showdown 0.11.11 MUST NOT be faked
        for fake in ("gen9oususpecttest", "gen9vgc2026regmd", "gen99for9randombattle"):
            self.assertFalse(format_exists(fake), f"Fake format leaked: {fake}")
        self.assertGreaterEqual(len(get_unavailable_requested()), 4)

    def test_format_mechanics_isolation(self):
        ou = get_format("gen9ou")
        self.assertTrue(ou["allowTera"])
        self.assertFalse(ou["allowMega"])
        self.assertFalse(ou["allowZ"])
        self.assertFalse(ou["allowDynamax"])

        nd = get_format("gen9nationaldex")
        self.assertFalse(nd["allowTera"])
        self.assertTrue(nd["allowMega"])
        self.assertTrue(nd["allowZ"])

        g8 = get_format("gen8ou")
        self.assertEqual(g8["gen"], 8)
        self.assertFalse(g8["allowTera"])

        g7 = get_format("gen7ou")
        self.assertTrue(g7["allowMega"])
        self.assertTrue(g7["allowZ"])
        self.assertFalse(g7["allowTera"])

        dbl = get_format("gen9doublesou")
        self.assertEqual(dbl["gameType"], "doubles")

        champ = get_format("gen9championsou")
        self.assertTrue(champ["isChampions"])

    def test_api_formats_endpoints_and_filters(self):
        res = self.client.get("/api/formats?category=champions")
        self.assertEqual(res.status_code, 200)
        d = res.get_json()
        self.assertGreaterEqual(d["filteredCount"], 6)

        d_dbl = self.client.get("/api/formats?game_type=doubles").get_json()
        self.assertTrue(all(f["gameType"] == "doubles" for f in d_dbl["formats"]))

        d_g7 = self.client.get("/api/formats?gen=7").get_json()
        self.assertTrue(all(f["gen"] == 7 for f in d_g7["formats"]))

        self.assertEqual(self.client.get("/api/formats/gen9uu").status_code, 200)
        self.assertEqual(self.client.get("/api/formats/notarealformat").status_code, 404)

    def test_validate_endpoint_supports_expanded_formats(self):
        bad_team = [{
            "species": "Koraidon",
            "item": "Choice Scarf",
            "ability": "Orichalcum Pulse",
            "nature": "Jolly",
            "evs": {"atk": 252, "spe": 252, "hp": 4},
            "moves": ["Collision Course", "Flare Blitz", "U-turn", "Outrage"],
        }]
        # Koraidon is banned in Gen 9 UU / OU
        r_uu = self.client.post("/api/team/validate", json={"format": "gen9uu", "team": bad_team})
        self.assertEqual(r_uu.status_code, 200)
        self.assertFalse(r_uu.get_json()["valid"])

        # Unknown fake format must return 400
        r_fake = self.client.post("/api/team/validate", json={"format": "gen9fakeformat", "team": bad_team})
        self.assertEqual(r_fake.status_code, 400)

    def test_global_format_selector_assets_served(self):
        css = self.client.get("/static/format-selector.css")
        self.assertEqual(css.status_code, 200)
        js = self.client.get("/static/format-selector.js")
        self.assertEqual(js.status_code, 200)
        theme_js = self.client.get("/static/theme.js").get_data(as_text=True)
        self.assertIn("/static/format-selector.js", theme_js)
        self.assertIn("/static/format-selector.css", theme_js)
        css.close(); js.close()


if __name__ == "__main__":
    unittest.main()
