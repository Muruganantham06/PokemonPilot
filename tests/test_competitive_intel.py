import unittest

import app as web_app
import engine.competitive_intel as ci
import engine.opponent_scout as scout
import engine.performance_tracker as tracker
import engine.team_lab as lab
from engine.multiformat_generator import generate_multiformat_teams

SAMPLE_GROUND_WEAK_PASTE = """
Kingambit @ Leftovers
Ability: Supreme Overlord
EVs: 252 Atk / 4 Def / 252 Spe
Adamant Nature
- Kowtow Cleave
- Iron Head
- Sucker Punch
- Swords Dance

Gholdengo @ Heavy-Duty Boots
Ability: Good as Gold
EVs: 252 SpA / 4 SpD / 252 Spe
Timid Nature
- Make It Rain
- Shadow Ball
- Nasty Plot
- Recover

Heatran @ Leftovers
Ability: Flash Fire
EVs: 252 HP / 252 SpD / 4 Spe
Calm Nature
- Magma Storm
- Earth Power
- Stealth Rock
- Taunt

Raging Bolt @ Booster Energy
Ability: Protosynthesis
EVs: 252 SpA / 4 SpD / 252 Spe
Modest Nature
- Thunderclap
- Draco Meteor
- Thunderbolt
- Calm Mind

Garganacl @ Leftovers
Ability: Purifying Salt
EVs: 252 HP / 4 Def / 252 SpD
Careful Nature
- Salt Cure
- Recover
- Protect
- Curse

Iron Crown @ Assault Vest
Ability: Quark Drive
EVs: 252 SpA / 4 SpD / 252 Spe
Timid Nature
- Tachyon Cutter
- Psychic Noise
- Volt Switch
- Focus Blast
""".strip()

SAMPLE_OPP_LOG = """
|player|p1|ScoutTarget|1|
|player|p2|OtherPlayer|2|
|tier|[Gen 9] OU
|poke|p1|Great Tusk|
|poke|p1|Kingambit|
|poke|p1|Dragapult|
|start
|switch|p1a: Great Tusk|Great Tusk|100/100
|switch|p2a: Gholdengo|Gholdengo|100/100
|turn|1
|move|p1a: Great Tusk|Stealth Rock|p2a: Gholdengo
|-sidestart|p2: OtherPlayer|move: Stealth Rock
|turn|2
|switch|p1a: Kingambit|Kingambit|100/100
|-item|p1a: Kingambit|Leftovers
|move|p2a: Gholdengo|Shadow Ball|p1a: Kingambit
|turn|3
|move|p1a: Kingambit|Swords Dance|p1a: Kingambit
|win|ScoutTarget
""".strip()


class CompetitiveIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.client = web_app.app.test_client()

    def test_snapshot_provenance_and_format_isolation(self):
        ou = ci.get_format_snapshot("gen9ou")
        nd = ci.get_format_snapshot("gen9nationaldex")
        self.assertEqual(ou["format"], "gen9ou")
        self.assertEqual(nd["format"], "gen9nationaldex")
        self.assertGreater(ou["sample_size"], 0)
        self.assertIn("Strictly isolated", ou["isolation_notice"])
        self.assertNotEqual(ou["format_label"], nd["format_label"])

    def test_historical_trends_honest(self):
        tr = ci.get_historical_trends("gen9ou")
        self.assertIn("available", tr)
        self.assertIn("rising", tr)
        self.assertIn("declining", tr)
        if not tr["available"]:
            self.assertTrue(bool(tr.get("reason")))
            self.assertEqual(tr["rising"], [])

    def test_recommendations_typo_and_context(self):
        res = ci.recommend_items_and_moves(
            format_id="gen9ou",
            species="grate tusk",
            role="hazard removal",
            teammates=["Kingambit", "Gholdengo"],
        )
        self.assertEqual(res["species"], "Great Tusk")
        self.assertGreater(len(res["item_recommendations"]), 0)
        self.assertGreater(len(res["move_recommendations"]), 0)
        first_item = res["item_recommendations"][0]
        self.assertIn("pros", first_item)
        self.assertIn("cons", first_item)
        self.assertIn("why", first_item)

    def test_parse_team_instructions(self):
        parsed = ci.parse_team_instructions("rain team with stealth rock, rapid spin, and fast pivot")
        self.assertTrue(parsed["detected"])
        self.assertEqual(parsed["playstyle"], "rain")
        self.assertIn("hazards", parsed["needs"])
        self.assertIn("hazard_removal", parsed["needs"])
        self.assertIn("pivot", parsed["needs"])

    def test_multiformat_generator_stage5_output(self):
        res = generate_multiformat_teams(
            "gen9ou",
            instructions="balance with stealth rock and pivot",
            count=1,
            attempts=6,
            validate=False,
        )
        self.assertEqual(len(res["teams"]), 1)
        team = res["teams"][0]
        self.assertIn("recommended_leads", team)
        self.assertGreater(len(team["recommended_leads"]), 0)
        self.assertIn("weaknesses", team)
        self.assertIn("threats", team)
        self.assertIn("provenance", team)
        self.assertIn("alternatives", team["pokemon"][0])

    def test_lab_8_categories_and_shared_ground_weakness(self):
        ev = lab.evaluate_team_transparent(SAMPLE_GROUND_WEAK_PASTE, format_id="gen9ou")
        self.assertEqual(len(ev["categories"]), 8)
        for cat in ev["categories"]:
            self.assertIn("formula", cat)
            self.assertIn("evidence", cat)
            self.assertIn("missing_info", cat)
        weak_types = [w["type"] for w in ev["shared_weaknesses"]]
        self.assertIn("Ground", weak_types)
        self.assertGreater(len(ev["threats"]), 0)
        self.assertTrue(all(t["handling"] in ("reliably", "conditionally", "poorly") for t in ev["threats"]))

    def test_regenerate_one_pokemon_preserves_five(self):
        res = lab.replace_one_pokemon(
            SAMPLE_GROUND_WEAK_PASTE,
            slot_index=0,
            format_id="gen9ou",
            target_weakness="Ground",
        )
        self.assertEqual(len(res["preserved_pokemon"]), 5)
        self.assertNotIn("Kingambit", res["preserved_pokemon"])
        self.assertGreater(len(res["replacements"]), 0)
        top = res["replacements"][0]
        self.assertIn("improves", top)
        self.assertIn("sacrifices", top)
        self.assertIn("overall_delta", top)

    def test_matchup_simulator_uncertainty_aware(self):
        res = lab.simulate_team_matchup(
            SAMPLE_GROUND_WEAK_PASTE,
            SAMPLE_GROUND_WEAK_PASTE,
            format_id="gen9ou",
        )
        self.assertIn("uncertainty", res["uncertainty_note"].lower())
        self.assertEqual(len(res["speed_board"]), 12)
        self.assertIn("difficulty_estimate", res)
        self.assertGreater(len(res["key_damage_thresholds"]), 0)
        self.assertTrue(any(k["max_pct"] > 0 for k in res["key_damage_thresholds"]))

    def test_gen9ou_generator_with_instructions(self):
        from engine.generator_service import generate_live_teams
        res = generate_live_teams(
            "gen9ou",
            playstyle="any",
            instructions="balance with stealth rock and pivot",
            count=1,
            attempts=8,
            validate=False,
        )
        self.assertEqual(len(res["teams"]), 1)
        self.assertTrue(res["instructions_parsed"]["detected"])
        self.assertIn("hazards", res["needs"])
        self.assertIn("pivot", res["needs"])

    def test_opponent_scouting_confirmed_vs_estimated(self):
        rep = scout.scout_opponent(username="ScoutTarget", raw_logs=[SAMPLE_OPP_LOG])
        self.assertEqual(rep["replays_analyzed"], 1)
        conf = rep["confirmed_observations"]
        est = rep["estimated_tendencies"]
        self.assertIn("CONFIRMED", conf["label"])
        self.assertIn("ESTIMATE", est["label"])
        species_seen = [m["species"] for m in conf["frequently_used_pokemon"]]
        self.assertIn("Great Tusk", species_seen)
        self.assertIn("Kingambit", species_seen)
        self.assertEqual(conf["common_leads"][0]["species"], "Great Tusk")

    def test_routes_and_unified_nav(self):
        for route in ("/lab", "/scouting"):
            r = self.client.get(route)
            self.assertEqual(r.status_code, 200)
            html = r.get_data(as_text=True)
            self.assertIn('href="/battle-assistant"', html)

        # Verify key API endpoints respond cleanly
        self.assertEqual(self.client.get("/api/intel/snapshot?format=gen9ou").status_code, 200)
        self.assertEqual(self.client.get("/api/intel/learning").status_code, 200)
        self.assertEqual(self.client.get("/api/performance/summary").status_code, 200)
        r_prep = self.client.post("/api/battle-assistant/prep", json={
            "format": "gen9ou",
            "team_paste": SAMPLE_GROUND_WEAK_PASTE,
            "opponent_preview": "Great Tusk, Kingambit, Dragapult",
        })
        self.assertEqual(r_prep.status_code, 200)
        prep_data = r_prep.get_json()
        self.assertIsNotNone(prep_data["best_lead"])
        self.assertIn("uncertainty", prep_data["uncertainty_notice"].lower())


if __name__ == "__main__":
    unittest.main()
