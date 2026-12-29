import unittest

import app
from engine import live_coach_service as lcs


class TestMultiFormatPhase3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.app.test_client()

    def test_extra_tier_stats_compute_real_speed_tiers_and_trends(self):
        for fmt in ("gen9uu", "gen9ubers", "gen9doublesou"):
            resp = self.client.get(f"/api/stats/{fmt}")
            self.assertEqual(resp.status_code, 200, fmt)
            data = resp.get_json()
            self.assertGreater(data["battles"], 0, fmt)
            self.assertGreater(len(data["usage_rankings"]), 10, fmt)
            speeds = data["speed_tiers"]
            self.assertGreater(len(speeds), 10, f"{fmt} should compute real speed_tiers")
            effs = [s["effective_speed"] for s in speeds]
            self.assertEqual(effs, sorted(effs, reverse=True), f"{fmt} speed_tiers not sorted desc")
            sample = speeds[0]
            for key in ("name", "base_spe", "nature", "spe_ev", "raw_speed", "effective_speed"):
                self.assertIn(key, sample, fmt)
            self.assertGreater(sample["effective_speed"], 0, fmt)
            # Check metagame trends list is well-formed (may be empty only if upstream omitted tags)
            for tr in data["metagame_trends"]:
                self.assertIn("tag", tr)
                self.assertIn("pct", tr)

    def test_arena_random_battle_ux_notice_and_analytics_sync(self):
        arena_html = self.client.get("/arena").get_data(as_text=True)
        self.assertIn("randomBattleNotice", arena_html)
        self.assertIn("isRandomFormat", arena_html)
        self.assertIn("syncRandomMode", arena_html)

        analytics_html = self.client.get("/analytics").get_data(as_text=True)
        self.assertIn("pp:format-change", analytics_html)

    def test_live_coach_doubles_4_slot_active_tracking(self):
        fmt_ids = {f["id"] for f in lcs.SUPPORTED_FORMATS}
        for required in ("gen9doublesou", "gen9nationaldexdoubles", "gen9championsvgc2026regma"):
            self.assertIn(required, fmt_ids)

        doubles_log = "\n".join([
            "|player|p1|PilotDouble|",
            "|player|p2|RivalDouble|",
            "|tier|[Gen 9] Doubles OU",
            "|poke|p1|Incineroar, M|",
            "|poke|p1|Rillaboom, M|",
            "|poke|p2|Flutter Mane|",
            "|poke|p2|Amoonguss, F|",
            "|turn|1",
            "|switch|p1a: Incineroar|Incineroar, M|100/100",
            "|switch|p1b: Rillaboom|Rillaboom, M|100/100",
            "|switch|p2a: Flutter Mane|Flutter Mane|100/100",
            "|switch|p2b: Amoonguss|Amoonguss, F|100/100",
            "|-damage|p2a: Flutter Mane|45/100",
            "|faint|p2b: Amoonguss",
        ])
        ext = lcs._parse_extended_state(doubles_log, player_side="p1", username="PilotDouble")
        self.assertTrue(ext["is_doubles"])
        p_slots = ext["active_slots"]["player"]
        o_slots = ext["active_slots"]["opponent"]
        self.assertEqual([s["slot"] for s in p_slots], ["p1a", "p1b"])
        self.assertEqual([s["slot"] for s in o_slots], ["p2a", "p2b"])
        self.assertEqual(o_slots[0]["hp_pct"], 45)
        self.assertFalse(o_slots[0]["fainted"])
        self.assertEqual(o_slots[1]["hp_pct"], 0)
        self.assertTrue(o_slots[1]["fainted"])

        coach_html = self.client.get("/live-coach").get_data(as_text=True)
        self.assertIn("Doubles / VGC 4-Slot Active Field", coach_html)


if __name__ == "__main__":
    unittest.main()
