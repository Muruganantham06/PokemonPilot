import unittest
from pathlib import Path

from app import app
from engine.data_engine import (
    get_available_tiers,
    get_learnset,
    get_move_types,
    parse_showdown_team_paste,
    search_moves,
    search_species,
)

ROOT = Path(__file__).resolve().parent.parent


class TestPhase1DataEngine(unittest.TestCase):
    def test_prefix_and_usage_search(self):
        pi = search_species("pi")
        self.assertGreater(len(pi), 0)
        self.assertEqual(pi[0]["name"], "Pikachu")
        self.assertEqual(pi[0]["sprite"], "pikachu")

        gr = search_species("gr")
        self.assertEqual(gr[0]["name"], "Great Tusk")
        self.assertEqual(gr[0]["sprite"], "greattusk")

    def test_type_and_tier_filters(self):
        ground_ou = search_species("", type_filter="Ground", tier_filter="OU", limit=50)
        self.assertGreater(len(ground_ou), 0)
        for sp in ground_ou:
            self.assertIn("Ground", sp["types"])
            self.assertEqual(sp["tier"], "OU")

        lc = search_species("", tier_filter="LC", limit=20)
        self.assertGreater(len(lc), 0)
        self.assertTrue(all(sp["tier"] == "LC" for sp in lc))

    def test_tiers_and_types_present(self):
        tiers = get_available_tiers()
        self.assertIn("OU", tiers)
        self.assertIn("Uber", tiers)
        self.assertIn("LC", tiers)
        types = get_move_types()
        self.assertIn("Stellar", types)
        self.assertEqual(len(types), 19)

    def test_move_search_sorting_and_variable_power(self):
        # Alphabetical A-Z and Z-A
        az = search_moves(sort_by="name", sort_order="asc", limit=10)["moves"]
        za = search_moves(sort_by="name", sort_order="desc", limit=10)["moves"]
        self.assertEqual(az, sorted(az, key=lambda m: m["name"].lower()))
        self.assertEqual(za, sorted(za, key=lambda m: m["name"].lower(), reverse=True))

        # Power descending: numeric moves first, N/A moves after
        pw = search_moves(sort_by="pow", sort_order="desc", limit=900)["moves"]
        numeric = [m["basePower"] for m in pw if m["basePower"] is not None]
        self.assertEqual(numeric, sorted(numeric, reverse=True))
        self.assertTrue(any(m["powerDisplay"] == "N/A" for m in pw))

        # Accuracy descending: guaranteed accuracy (True) before 100%
        acc = search_moves(sort_by="acc", sort_order="desc", limit=20)["moves"]
        self.assertEqual(acc[0]["accuracyDisplay"], "—")

        # PP descending: maxPP sorted properly
        pp = search_moves(sort_by="pp", sort_order="desc", limit=20)["moves"]
        self.assertEqual([m["maxPP"] for m in pp], sorted([m["maxPP"] for m in pp], reverse=True))

        # Category filter
        status_only = search_moves(category="Status", limit=50)["moves"]
        self.assertGreater(len(status_only), 0)
        self.assertTrue(all(m["category"] == "Status" for m in status_only))

    def test_learnset_legality(self):
        ou_tusk = get_learnset("gen9ou", "Great Tusk")
        self.assertIn("headlongrush", ou_tusk)
        self.assertNotIn("surf", ou_tusk)
        self.assertNotIn("hiddenpower", ou_tusk)

        legal_only = search_moves(species="Great Tusk", format_id="gen9ou", legal_only=True, limit=200)
        self.assertTrue(legal_only["has_learnset"])
        names = {m["name"] for m in legal_only["moves"]}
        self.assertIn("Headlong Rush", names)
        self.assertNotIn("Surf", names)

    def test_showdown_paste_import(self):
        paste = """
TuskKnight (Great Tusk) (M) @ Heavy-Duty Boots
Ability: Protosynthesis
Level: 100
Shiny: Yes
Tera Type: Steel
EVs: 252 Atk / 4 Def / 252 Spe
Jolly Nature
IVs: 0 SpA
- Headlong Rush
- Rapid Spin
- Ice Spinner
- Stealth Rock
"""
        ou_team = parse_showdown_team_paste(paste, format_id="gen9ou")
        self.assertEqual(len(ou_team), 1)
        mon = ou_team[0]
        self.assertEqual(mon["nickname"], "TuskKnight")
        self.assertEqual(mon["name"], "Great Tusk")
        self.assertEqual(mon["gender"], "M")
        self.assertTrue(mon["shiny"])
        self.assertEqual(mon["item"], "Heavy-Duty Boots")
        self.assertEqual(mon["tera"], "Steel")
        self.assertEqual(mon["evs"]["atk"], 252)
        self.assertEqual(mon["ivs"]["spa"], 0)
        self.assertEqual(mon["moves"], ["Headlong Rush", "Rapid Spin", "Ice Spinner", "Stealth Rock"])

        # NatDex import strips Tera Type
        nd_team = parse_showdown_team_paste(paste, format_id="gen9nationaldex")
        self.assertEqual(nd_team[0]["tera"], "")


class TestPhase1RoutesAndTemplates(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_pages_and_apis(self):
        for path in ["/", "/generator", "/team", "/battle", "/api/tiers", "/api/sprite-map", "/api/item-flags", "/api/item-sprites"]:
            res = self.client.get(path)
            self.assertEqual(res.status_code, 200, f"GET {path} failed with {res.status_code}")

        mv = self.client.get("/api/moves/search?q=earth&sort=pow&order=desc&type=Ground")
        self.assertEqual(mv.status_code, 200)
        data = mv.get_json()
        self.assertGreater(data["total"], 0)
        self.assertTrue(any(m["name"] == "Earthquake" for m in data["moves"]))

        sp = self.client.get("/api/species?type=Steel&tier=OU")
        self.assertEqual(sp.status_code, 200)
        self.assertGreater(len(sp.get_json()), 0)

    def test_team_import_endpoint(self):
        res = self.client.post("/api/team/import", json={"format": "gen9ou", "paste": "Gholdengo @ Air Balloon\nAbility: Good as Gold\n- Shadow Ball\n- Make It Rain"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["count"], 1)

        bad = self.client.post("/api/team/import", json={"format": "gen9ou", "paste": ""})
        self.assertEqual(bad.status_code, 400)

    def test_legality_checks_z_moves_and_unlearnable(self):
        bad = self.client.post("/api/builder/check-set", json={
            "format": "gen9ou",
            "set": {
                "species": "Great Tusk",
                "item": "Fightinium Z",
                "ability": "Protosynthesis",
                "nature": "Jolly",
                "moves": ["Surf", "Headlong Rush", "Close Combat", "Rapid Spin"],
                "evs": {"atk": 252, "def": 4, "spe": 252},
                "level": 100,
            },
        }).get_json()
        self.assertFalse(bad["valid"])
        self.assertTrue(bad["illegal_item"])
        self.assertIn("Surf", bad["illegal_moves"])

    def test_team_template_no_duplicate_has_undo_and_move_table(self):
        html = (ROOT / "templates" / "team.html").read_text(encoding="utf-8")
        self.assertNotIn("duplicatePokemon", html)
        self.assertIn("undoDelete()", html)
        self.assertIn("moveTableBody", html)
        self.assertIn('data-sort="pow"', html)
        self.assertIn('data-sort="acc"', html)
        self.assertIn('data-sort="pp"', html)


if __name__ == "__main__":
    unittest.main()
