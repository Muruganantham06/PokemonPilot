import unittest

from app import app
from engine.damage_engine import calculate_moves, calculate_single
from engine.damage_evaluator import calculate_damage as legacy_calculate_damage


class TestPhase2DamageEngine(unittest.TestCase):
    def setUp(self):
        self.tusk = {
            "species": "Great Tusk",
            "level": 100,
            "ability": "Protosynthesis",
            "item": "Heavy-Duty Boots",
            "nature": "Jolly",
            "evs": {"atk": 252, "def": 4, "spe": 252},
        }
        self.ghold = {
            "species": "Gholdengo",
            "level": 100,
            "ability": "Good as Gold",
            "item": "Leftovers",
            "nature": "Timid",
            "evs": {"hp": 252, "spa": 4, "spe": 252},
        }

    def test_multi_move_and_roll_distribution(self):
        res = calculate_moves(self.tusk, self.ghold, ["Headlong Rush", "Close Combat", "Ice Spinner"])
        self.assertTrue(res["success"])
        self.assertEqual(len(res["results"]), 3)
        eq = res["results"][0]
        self.assertEqual(eq["move"], "Headlong Rush")
        self.assertEqual(len(eq["rolls"]), 16)
        self.assertTrue(eq["guaranteedKO"])
        self.assertEqual(eq["effectiveness"], 2)
        self.assertIsNotNone(eq["critRange"])
        # Ghost is immune to Fighting
        cc = res["results"][1]
        self.assertEqual(cc["damageRange"], [0, 0])
        self.assertEqual(cc["effectiveness"], 0)

    def test_fixed_damage_seismic_toss(self):
        blissey = {"species": "Blissey", "level": 100, "ability": "Natural Cure"}
        res = calculate_single(blissey, self.tusk, "Seismic Toss")
        self.assertTrue(res["success"])
        self.assertEqual(res["damageRange"], [100, 100])

    def test_burn_halves_physical_not_special(self):
        healthy_phys = calculate_single(self.tusk, self.ghold, "Ice Spinner")["damageRange"][1]
        burned_tusk = dict(self.tusk, status="brn")
        burned_phys = calculate_single(burned_tusk, self.ghold, "Ice Spinner")["damageRange"][1]
        self.assertLess(burned_phys, healthy_phys * 0.6)

        healthy_spec = calculate_single(self.ghold, self.tusk, "Shadow Ball")["damageRange"][1]
        burned_ghold = dict(self.ghold, status="brn")
        burned_spec = calculate_single(burned_ghold, self.tusk, "Shadow Ball")["damageRange"][1]
        self.assertEqual(healthy_spec, burned_spec)

    def test_reflect_and_crit_ignores_reflect(self):
        no_scr = calculate_single(self.tusk, self.ghold, "Ice Spinner")["damageRange"][1]
        with_ref = calculate_single(self.tusk, self.ghold, "Ice Spinner", field={"defenderSide": {"isReflect": True}})["damageRange"][1]
        crit_ref = calculate_single(self.tusk, self.ghold, "Ice Spinner", field={"defenderSide": {"isReflect": True}}, options={"isCrit": True})["damageRange"][1]
        self.assertLess(with_ref, no_scr * 0.6)
        self.assertGreater(crit_ref, no_scr)

    def test_rain_boosts_water_move(self):
        peli = {"species": "Pelipper", "level": 100, "ability": "Drizzle", "nature": "Modest", "evs": {"spa": 252}}
        dry = calculate_single(peli, self.ghold, "Surf")["damageRange"][1]
        rain = calculate_single(peli, self.ghold, "Surf", field={"weather": "Rain"})["damageRange"][1]
        self.assertGreater(rain, dry * 1.4)

    def test_multihit_icicle_spear(self):
        kyurem = {"species": "Kyurem", "level": 100, "item": "Loaded Dice", "nature": "Jolly", "evs": {"atk": 252}}
        one = calculate_single(kyurem, self.tusk, "Icicle Spear", options={"hits": 1})["damageRange"][1]
        five = calculate_single(kyurem, self.tusk, "Icicle Spear", options={"hits": 5})["damageRange"][1]
        self.assertGreater(five, one * 4)

    def test_doubles_spread_reduction(self):
        s_dmg = calculate_single(self.tusk, self.ghold, "Earthquake", field={"gameType": "Singles"})["damageRange"][1]
        d_dmg = calculate_single(self.tusk, self.ghold, "Earthquake", field={"gameType": "Doubles"})["damageRange"][1]
        self.assertLess(d_dmg, s_dmg * 0.8)

    def test_tera_defensive_immunity_change(self):
        tera_ghold = dict(self.ghold, teraType="Flying")
        res = calculate_single(self.tusk, tera_ghold, "Headlong Rush")
        self.assertEqual(res["damageRange"], [0, 0])
        self.assertEqual(res["effectiveness"], 0)

    def test_legacy_single_move_wrapper(self):
        res = legacy_calculate_damage(self.tusk, self.ghold, "Headlong Rush")
        self.assertTrue(res["success"])
        self.assertEqual(len(res["damageRange"]), 2)
        self.assertIn("description", res)


class TestPhase2Routes(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_calc_page_and_options(self):
        self.assertEqual(self.client.get("/calculator").status_code, 200)
        opts = self.client.get("/api/calc/options")
        self.assertEqual(opts.status_code, 200)
        self.assertIn("Singles", opts.get_json()["game_types"])
        self.assertIn("Rain", opts.get_json()["weathers"])

    def test_calc_damage_endpoint(self):
        res = self.client.post("/api/calc/damage", json={
            "generation": 9,
            "attacker": {"species": "Great Tusk", "evs": {"atk": 252}},
            "defender": {"species": "Gholdengo", "evs": {"hp": 252}},
            "moves": ["Headlong Rush", "Ice Spinner"],
        })
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(len(data["results"]), 2)

        bad = self.client.post("/api/calc/damage", json={"attacker": {"species": "Great Tusk"}, "defender": {"species": "Gholdengo"}, "moves": []})
        self.assertEqual(bad.status_code, 400)


if __name__ == "__main__":
    unittest.main()
