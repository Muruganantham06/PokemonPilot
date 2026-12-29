import unittest

import app
from engine.damage_engine import calculate_moves, calculate_single, calculate_vs_team


class TestCalculatorUpgrade(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.app.test_client()

    def test_bidirectional_speed_metadata_and_rolls(self):
        resp = self.client.post("/api/calc/damage", json={
            "generation": 9,
            "attacker": {"species": "Great Tusk", "evs": {"atk": 252, "spe": 252}, "nature": "Jolly"},
            "defender": {"species": "Gholdengo", "evs": {"spa": 252, "spe": 252}, "nature": "Timid", "item": "Leftovers"},
            "moves": ["Headlong Rush", "Ice Spinner"],
            "defender_moves": ["Make It Rain", "Shadow Ball"],
            "include_reverse": True,
            "field": {"gameType": "Singles"},
        })
        self.assertEqual(resp.status_code, 200)
        d = resp.get_json()
        self.assertEqual(len(d["results"]), 2)
        self.assertEqual(len(d["reverseResults"]), 2)
        hr = d["results"][0]
        self.assertEqual(len(hr["rolls"]), 16)
        self.assertEqual(hr["accuracy"], 100)
        self.assertEqual(hr["priority"], 0)
        self.assertTrue(hr["guaranteedKO"] or hr["damagePercentRange"][1] > 100)
        # Gholdengo (base 84) vs Great Tusk (base 87) -> Tusk faster outside TR
        self.assertEqual(d["speedComparison"]["faster"], "attacker")

        # Trick Room flips speed order
        tr = calculate_moves(
            {"species": "Great Tusk", "evs": {"spe": 252}, "nature": "Jolly"},
            {"species": "Gholdengo", "evs": {"spe": 252}, "nature": "Timid"},
            ["Headlong Rush"],
            field={"isTrickRoom": True},
        )
        self.assertEqual(tr["speedComparison"]["faster"], "defender")
        self.assertTrue(tr["speedComparison"]["trickRoom"])

    def test_doubles_spread_helping_hand_friend_guard_and_ruin(self):
        base = calculate_single(
            {"species": "Flutter Mane", "evs": {"spa": 252}, "nature": "Timid"},
            {"species": "Incineroar", "evs": {"hp": 252, "spd": 4}},
            "Dazzling Gleam",
            field={"gameType": "Doubles"},
        )
        self.assertTrue(base["isSpread"])

        boosted = calculate_single(
            {"species": "Flutter Mane", "evs": {"spa": 252}, "nature": "Timid"},
            {"species": "Incineroar", "evs": {"hp": 252, "spd": 4}},
            "Dazzling Gleam",
            field={"gameType": "Doubles", "isBeadsOfRuin": True, "attackerSide": {"isHelpingHand": True}},
        )
        self.assertGreater(boosted["damageRange"][1], base["damageRange"][1])

        guarded = calculate_single(
            {"species": "Flutter Mane", "evs": {"spa": 252}, "nature": "Timid"},
            {"species": "Incineroar", "evs": {"hp": 252, "spd": 4}},
            "Dazzling Gleam",
            field={"gameType": "Doubles", "defenderSide": {"isFriendGuard": True}},
        )
        self.assertLess(guarded["damageRange"][1], base["damageRange"][1])

        prot = calculate_single(
            {"species": "Flutter Mane", "evs": {"spa": 252}, "nature": "Timid"},
            {"species": "Incineroar", "evs": {"hp": 252, "spd": 4}},
            "Moonblast",
            field={"gameType": "Doubles", "defenderSide": {"isProtected": True}},
        )
        self.assertEqual(prot["damageRange"][1], 0)

    def test_gen7_z_move_and_gen1_mechanics(self):
        z = calculate_single(
            {"species": "Garchomp", "evs": {"atk": 252}, "nature": "Jolly", "item": "Groundium Z"},
            {"species": "Toxapex", "evs": {"hp": 252, "def": 252}, "nature": "Bold"},
            "Earthquake",
            generation=7,
            options={"useZ": True},
        )
        self.assertTrue(z["useZ"])
        self.assertGreater(z["basePower"], 100)

        g1 = calculate_single(
            {"species": "Tauros"},
            {"species": "Alakazam"},
            "Body Slam",
            generation=1,
        )
        self.assertEqual(g1["generation"], 1)
        self.assertGreater(g1["damageRange"][1], 0)

    def test_vs_team_endpoint_and_ui_controls(self):
        resp = self.client.post("/api/calc/vs-team", json={
            "generation": 9,
            "attacker": {"species": "Great Tusk", "evs": {"atk": 252, "spe": 252}, "nature": "Jolly"},
            "defender_team": [
                {"species": "Kingambit"},
                {"species": "Gholdengo"},
                {"species": "Corviknight"},
            ],
            "moves": ["Headlong Rush", "Close Combat", "Ice Spinner"],
        })
        self.assertEqual(resp.status_code, 200)
        m = resp.get_json()["matchups"]
        self.assertEqual(len(m), 3)
        self.assertEqual(m[0]["defender"], "Kingambit")
        self.assertIn("speed", m[0])

        html = self.client.get("/calculator").get_data(as_text=True)
        for token in ("speedBadge", "revMovePills", "allMovesTable", "vsTeamBtn", "useZ", "isTrickRoom", "fld_isBeadsOfRuin", "def_isProtected", "resetCalcPanels", "copyCalcResult"):
            self.assertIn(token, html)


if __name__ == "__main__":
    unittest.main()
