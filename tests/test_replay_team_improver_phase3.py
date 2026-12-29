import unittest

import app
from engine import replay_team_improver as rti

SAMPLE_TEAM = [
    {"species": "Great Tusk", "moves": ["Headlong Rush", "Rapid Spin"]},
    {"species": "Gholdengo", "moves": ["Make It Rain", "Shadow Ball"]},
    {"species": "Kingambit", "moves": ["Kowtow Cleave", "Sucker Punch"]},
    {"species": "Dragapult", "moves": ["Draco Meteor", "U-turn"]},
    {"species": "Corviknight", "moves": ["Brave Bird", "Roost"]},
    {"species": "Heatran", "moves": ["Magma Storm", "Stealth Rock"]},
]


class TestReplayTeamImproverPhase3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.app.test_client()

    def test_analyze_my_team_and_api(self):
        resp = self.client.post("/api/replay/my-team/analyze", json={"format": "gen9ou", "team": SAMPLE_TEAM})
        self.assertEqual(resp.status_code, 200)
        d = resp.get_json()
        self.assertEqual(d["team_size"], 6)
        self.assertFalse(d["is_partial"])
        self.assertIn("combined", d["scores"])
        self.assertIn("Stealth Rock", d["capabilities"]["hazards"])
        self.assertIn("Rapid Spin", d["capabilities"]["hazard_removal"])
        self.assertIn("validation", d)

    def test_improve_modes_a_b_c(self):
        orig_species = [m["species"] for m in SAMPLE_TEAM]

        # Mode A: Minimal preserves all 6 species and fills missing items/moves/EVs
        a = rti.improve_my_team(SAMPLE_TEAM, "gen9ou", mode="minimal", threats=["Valiant"])
        self.assertEqual([m["species"] for m in a["improved_team"]], orig_species)
        self.assertGreater(len(a["changes"]), 0)
        self.assertTrue(a["improved_team"][0].get("item"))
        self.assertIn("Great Tusk @", a["showdown_paste"])

        # Mode B: Balanced allows 1-2 replacements while preserving preferred species
        b = rti.improve_my_team(SAMPLE_TEAM, "gen9ou", mode="balanced", threats=["Great Tusk", "Kingambit"], preferred_species=["Gholdengo"])
        self.assertEqual(len(b["improved_team"]), 6)
        self.assertIn("Gholdengo", [m["species"] for m in b["improved_team"]])
        self.assertTrue(any(c["action"] == "replace" for c in b["changes"]))

        # Mode C: Complete Rebuild produces 6 valid Pokémon
        c = rti.improve_my_team(SAMPLE_TEAM, "gen9ou", mode="rebuild", threats=["Kingambit", "Dragapult"], preferred_species=["Zamazenta"])
        self.assertEqual(len(c["improved_team"]), 6)
        self.assertIn("Zamazenta", [m["species"] for m in c["improved_team"]])

    def test_threat_analysis_and_counter_teams(self):
        opp_roster = {
            "Kingambit": {"knockouts_scored": 2, "damage_dealt_pct": 140.0, "revealed_moves": {"Sucker Punch": 2, "Swords Dance": 1}},
            "Dragapult": {"knockouts_scored": 1, "damage_dealt_pct": 95.0, "revealed_moves": {"Draco Meteor": 2}},
        }
        tr = self.client.post("/api/replay/threats", json={"format": "gen9ou", "team": SAMPLE_TEAM, "opp_roster": opp_roster})
        self.assertEqual(tr.status_code, 200)
        threats = tr.get_json()["threats"]
        self.assertGreaterEqual(len(threats), 2)
        self.assertTrue(threats[0]["from_replay"])
        self.assertIn("severity", threats[0])

        ct = self.client.post("/api/replay/counter-teams", json={"format": "gen9ou", "opponent_team": ["Kingambit", "Dragapult"]})
        self.assertEqual(ct.status_code, 200)
        d = ct.get_json()
        self.assertEqual([a["mode"] for a in d["approaches"]], ["offensive", "balanced", "defensive"])
        for ap in d["approaches"]:
            self.assertEqual(len(ap["team"]), 6)
            self.assertIn("remaining_weaknesses", ap)
            self.assertTrue(ap["showdown_paste"])


if __name__ == "__main__":
    unittest.main()
