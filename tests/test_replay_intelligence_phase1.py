import io
import unittest

import app
from engine import replay_intelligence as ri

SINGLES_OU_LOG = """|player|p1|Alice|100|1540
|player|p2|Bob|200|1585
|tier|[Gen 9] OU
|gen|9
|poke|p1|Great Tusk, M|
|poke|p1|Gholdengo|
|poke|p2|Kingambit, M|
|poke|p2|Dragapult, F|
|start
|switch|p1a: Great Tusk|Great Tusk|100/100
|switch|p2a: Dragapult|Dragapult|100/100
|turn|1
|move|p2a: Dragapult|Draco Meteor|p1a: Great Tusk
|-damage|p1a: Great Tusk|40/100
|-unboost|p2a: Dragapult|spa|2
|move|p1a: Great Tusk|Headlong Rush|p2a: Dragapult
|-damage|p2a: Dragapult|10/100
|-unboost|p1a: Great Tusk|def|1
|-unboost|p1a: Great Tusk|spd|1
|turn|2
|switch|p2a: Kingambit|Kingambit|100/100
|-sidestart|p2: Bob|move: Stealth Rock
|move|p1a: Great Tusk|Close Combat|p2a: Kingambit
|-supereffective|p2a: Kingambit
|-damage|p2a: Kingambit|0 fnt
|faint|p2a: Kingambit
|turn|3
|-terastallize|p1a: Great Tusk|Steel
|switch|p2a: Dragapult|Dragapult|10/100
|-damage|p2a: Dragapult|1/100|[from] Stealth Rock
|-item|p2a: Dragapult|Choice Specs
|move|p1a: Great Tusk|Earthquake|p2a: Dragapult
|-damage|p2a: Dragapult|0 fnt
|faint|p2a: Dragapult
|win|Alice"""

DOUBLES_VGC_LOG = """|player|p1|VgcPlayer|100|1420
|player|p2|RivalVgc|200|1450
|gametype|doubles
|tier|[Gen 9 Champions] VGC 2026 Reg M-A
|gen|9
|poke|p1|Incineroar, L50, M|
|poke|p1|Rillaboom, L50, M|
|poke|p2|Flutter Mane, L50|
|poke|p2|Amoonguss, L50, F|
|start
|switch|p1a: Incineroar|Incineroar, L50, M|100/100
|switch|p1b: Rillaboom|Rillaboom, L50, M|100/100
|switch|p2a: Flutter Mane|Flutter Mane, L50|100/100
|switch|p2b: Amoonguss|Amoonguss, L50, F|100/100
|-ability|p1a: Incineroar|Intimidate
|-fieldstart|move: Grassy Terrain|[from] ability: Grassy Surge|[of] p1b: Rillaboom
|turn|1
|move|p2a: Flutter Mane|Moonblast|p1a: Incineroar
|-damage|p1a: Incineroar|60/100
|move|p1a: Incineroar|Flare Blitz|p2b: Amoonguss
|-supereffective|p2b: Amoonguss
|-damage|p2b: Amoonguss|0 fnt
|faint|p2b: Amoonguss
|win|VgcPlayer"""

NATDEX_HIDDEN_IMMUNITY_LOG = """|player|p1|NatUser|100|1380
|player|p2|NatOpp|200|1400
|tier|[Gen 9] National Dex
|gen|9
|switch|p1a: Landorus-Therian|Landorus-Therian|100/100
|switch|p2a: Heatran|Heatran|100/100
|turn|1
|move|p1a: Landorus-Therian|Earthquake|p2a: Heatran
|-immune|p2a: Heatran|[from] item: Air Balloon
|turn|2
|move|p1a: Landorus-Therian|U-turn|p2a: Heatran
|-damage|p2a: Heatran|70/100
|-enditem|p2a: Heatran|Air Balloon
|win|NatUser"""

INCOMPLETE_LOG = """|player|p1|Alice|100|
|player|p2|Bob|200|
|tier|[Gen 9] OU
|switch|p1a: Great Tusk|Great Tusk|100/100
|switch|p2a: Gholdengo|Gholdengo|100/100
|turn|1
|move|p1a: Great Tusk|Headlong Rush|p2a: Gholdengo
|-damage|p2a: Gholdengo|15/100"""


class TestReplayIntelligencePhase1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.app.test_client()

    def test_url_and_id_validation_and_ssrf_block(self):
        self.assertEqual(ri.extract_replay_id("https://replay.pokemonshowdown.com/gen9ou-2154321098"), "gen9ou-2154321098")
        self.assertEqual(ri.extract_replay_id("https://replay.pokemonshowdown.com/gen9ou-2154321098.log"), "gen9ou-2154321098")
        self.assertEqual(ri.extract_replay_id("gen9ou-2154321098"), "gen9ou-2154321098")
        for bad in ("", "not-a-valid-id", "https://evil.example.com/gen9ou-1234", "http://127.0.0.1:5000/secret"):
            with self.assertRaises(ValueError):
                ri.extract_replay_id(bad)

    def test_singles_full_parse_turn_analysis_and_outcome(self):
        res = ri.analyze_replay_intelligence(SINGLES_OU_LOG, player_name="Alice", run_calc=True)
        ov = res["overview"]
        self.assertEqual(ov["format"], "gen9ou")
        self.assertEqual(ov["result"], "win")
        self.assertEqual(ov["turns_count"], 3)
        self.assertEqual(ov["player_elo"], 1540)
        self.assertEqual(ov["opponent_elo"], 1585)
        self.assertFalse(ov["is_incomplete"])
        self.assertGreaterEqual(len(res["outcome"]["turning_points"]), 1)
        self.assertTrue(res["outcome"]["confirmed_facts"])
        # Confirmed revealed info ONLY — no invented items for Kingambit!
        opp = res["roster"]["opponent"]
        self.assertEqual(opp["Dragapult"]["revealed_item"], "Choice Specs")
        self.assertEqual(opp["Dragapult"]["item_confidence"], "CONFIRMED")
        self.assertIsNone(opp["Kingambit"]["revealed_item"])
        self.assertEqual(opp["Kingambit"]["item_confidence"], "UNKNOWN")
        # Speed observation captured on Turn 1 (Dragapult outsped Great Tusk)
        self.assertTrue(any(so["faster_species"] == "Dragapult" for so in res["speed_observations"]))

    def test_doubles_vgc_and_champions_format_detection(self):
        res = ri.analyze_replay_intelligence(DOUBLES_VGC_LOG, player_name="VgcPlayer", run_calc=False)
        ov = res["overview"]
        self.assertEqual(ov["format"], "gen9championsvgc2026regma")
        self.assertTrue(ov["is_doubles"])
        self.assertTrue(ov["is_vgc"])
        self.assertEqual(len(res["turns"][0]["player_active"]), 2)
        self.assertEqual(len(res["turns"][0]["opp_active"]), 2)
        self.assertEqual(res["roster"]["player"]["Incineroar"]["level"], 50)
        self.assertEqual(res["roster"]["player"]["Incineroar"]["revealed_ability"], "Intimidate")

    def test_natdex_hidden_immunity_not_hindsight_punished(self):
        res = ri.analyze_replay_intelligence(NATDEX_HIDDEN_IMMUNITY_LOG, player_name="NatUser", run_calc=False)
        self.assertEqual(res["overview"]["format"], "gen9nationaldex")
        self.assertFalse(res["format_info"]["allowTera"])
        # Turn 1 Earthquake into UNREVEALED Air Balloon must NOT be flagged as a mistake
        t1_verdict = res["coaching"]["turns"][0]["verdict"]
        self.assertNotEqual(t1_verdict, "mistake")
        self.assertTrue(res["roster"]["opponent"]["Heatran"]["item_consumed"])

    def test_incomplete_log_and_api_file_upload(self):
        inc = ri.analyze_replay_intelligence(INCOMPLETE_LOG, player_name="Alice", run_calc=False)
        self.assertTrue(inc["overview"]["is_incomplete"])
        self.assertEqual(inc["outcome"]["result"], "incomplete")
        self.assertEqual(inc["outcome"]["confidence"], "Low")

        # API JSON invalid URL -> 400
        bad = self.client.post("/api/replay/intelligence", json={"url": "https://evil.example.com/foo"})
        self.assertEqual(bad.status_code, 400)

        # API file upload -> 200
        resp = self.client.post(
            "/api/replay/intelligence",
            data={"file": (io.BytesIO(SINGLES_OU_LOG.encode("utf-8")), "sample.log"), "player_name": "Alice", "run_calc": "0"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["overview"]["result"], "win")


if __name__ == "__main__":
    unittest.main()
