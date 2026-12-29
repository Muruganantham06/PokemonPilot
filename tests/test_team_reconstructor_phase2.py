import unittest

import app
from engine.replay_intelligence import analyze_replay_intelligence
from tests.test_replay_intelligence_phase1 import NATDEX_HIDDEN_IMMUNITY_LOG, SINGLES_OU_LOG


class TestTeamReconstructorPhase2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.app.test_client()

    def test_opponent_reconstruction_provenance_and_no_fabricated_evs(self):
        res = analyze_replay_intelligence(SINGLES_OU_LOG, player_name="Alice", run_calc=False)
        recon = res["opponent_reconstruction"]
        self.assertEqual(recon["format"], "gen9ou")
        self.assertTrue(recon["is_partial"])
        self.assertEqual(recon["known_count"], 2)
        self.assertEqual(recon["unseen_slots"], 4)

        by_sp = {m["species"]: m for m in recon["pokemon"]}
        draga = by_sp["Dragapult"]
        self.assertEqual(draga["item_confidence"], "CONFIRMED")
        self.assertEqual(draga["revealed_item"], "Choice Specs")
        self.assertEqual(draga["spread_confidence"], "UNKNOWN")
        self.assertIsNone(draga["estimated_evs"])
        self.assertIsNone(draga["estimated_ivs"])
        self.assertIsNone(draga["estimated_nature"])
        self.assertGreater(draga["speed_range"]["max_possible"], draga["speed_range"]["min_possible"])
        self.assertEqual(draga["speed_range"]["confidence"], "ESTIMATED")
        self.assertTrue(any("Great Tusk" in s for s in draga["speed_evidence"]["outsped"]))

        kambi = by_sp["Kingambit"]
        self.assertIsNone(kambi["revealed_item"])
        self.assertEqual(kambi["item_confidence"], "UNKNOWN")
        self.assertIsNone(kambi["revealed_ability"])
        self.assertEqual(kambi["ability_confidence"], "UNKNOWN")
        # Showdown export must NOT invent an item for Kingambit
        paste = res["opponent_showdown_paste"]
        self.assertIn("Dragapult (F) @ Choice Specs", paste)
        self.assertNotIn("Kingambit (M) @", paste)
        self.assertNotIn("Kingambit @", paste)

    def test_natdex_omits_tera_in_reconstruction(self):
        res = analyze_replay_intelligence(NATDEX_HIDDEN_IMMUNITY_LOG, player_name="NatUser", run_calc=False)
        recon = res["opponent_reconstruction"]
        self.assertFalse(recon["allow_tera"])
        heatran = recon["pokemon"][0]
        self.assertEqual(heatran["tera_confidence"], "N/A")
        self.assertNotIn("Tera Type:", res["opponent_showdown_paste"])

    def test_reconstruct_export_and_validate_endpoint(self):
        resp = self.client.post("/api/replay/reconstruct/export", json={
            "format": "gen9ou",
            "team": [{
                "species": "Dragapult",
                "revealed_item": "Choice Specs",
                "revealed_ability": "Infiltrator",
                "revealed_moves": ["Draco Meteor", "Shadow Ball"],
            }],
        })
        self.assertEqual(resp.status_code, 200)
        d = resp.get_json()
        self.assertIn("Dragapult @ Choice Specs", d["showdown_paste"])
        self.assertIn("- Draco Meteor", d["showdown_paste"])
        self.assertIsNotNone(d["validation"])


if __name__ == "__main__":
    unittest.main()
