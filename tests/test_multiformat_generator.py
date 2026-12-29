import unittest

import app
from engine import multiformat_generator as mfg


class TestMultiFormatTeamGenerator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.app.test_client()

    def test_30_real_formats_exposed_in_options(self):
        fmts = self.client.get("/api/generator/formats").get_json()
        self.assertGreaterEqual(len(fmts), 30)
        ids = {f["id"] for f in fmts}
        for req in ("gen9ou", "gen9ubers", "gen9uu", "gen9ru", "gen9nu", "gen9pu", "gen9lc", "gen9monotype", "gen9doublesou", "gen9nationaldex", "gen9nationaldexdoubles", "gen91v1", "gen8ou", "gen7ou", "gen1ou"):
            self.assertIn(req, ids)

    def test_uu_ubers_doubles_generate_real_synergy_teams(self):
        for fmt in ("gen9uu", "gen9ubers", "gen9doublesou"):
            res = self.client.post("/api/generator/generate", json={"format": fmt, "playstyle": "balanced", "count": 2, "validate": False})
            self.assertEqual(res.status_code, 200, fmt)
            d = res.get_json()
            self.assertEqual(len(d["teams"]), 2, fmt)
            t0 = d["teams"][0]
            self.assertEqual(len(t0["pokemon"]), 6, fmt)
            self.assertGreater(t0["scores"]["overall"], 0, fmt)
            self.assertGreater(t0["scores"]["synergy"], 0, fmt)
            self.assertIn("showdown_paste", t0)
            self.assertIn("meta_matchups", t0)

    def test_format_specific_rules_lc_monotype_1v1_natdex_gen1(self):
        # Little Cup enforces Level 5
        lc = mfg.generate_multiformat_teams("gen9lc", count=1, validate=False)["teams"][0]
        self.assertTrue(all(m["level"] == 5 for m in lc["pokemon"]))

        # 1v1 builds 3-Pokémon teams
        v1 = mfg.generate_multiformat_teams("gen91v1", count=1, validate=False)["teams"][0]
        self.assertEqual(len(v1["pokemon"]), 3)

        # Monotype shares a common type across all 6 Pokémon
        mono = mfg.generate_multiformat_teams("gen9monotype", count=1, validate=False)["teams"][0]
        common = set(mono["pokemon"][0]["types"])
        for m in mono["pokemon"][1:]:
            common &= set(m["types"])
        self.assertTrue(bool(common), f"Monotype team has no shared type: {[m['types'] for m in mono['pokemon']]}")

        # National Dex Doubles omits Tera
        ndd = mfg.generate_multiformat_teams("gen9nationaldexdoubles", count=1, validate=False)["teams"][0]
        self.assertNotIn("Tera Type:", ndd["showdown_paste"])

        # Gen 1 OU omits abilities and items
        g1 = mfg.generate_multiformat_teams("gen1ou", count=1, validate=False)["teams"][0]
        self.assertNotIn("Ability:", g1["showdown_paste"])
        self.assertNotIn("@", g1["showdown_paste"])

    def test_meta_pool_and_ranked_endpoints_work_on_extra_formats(self):
        meta = self.client.get("/api/generator/meta/gen9uu")
        self.assertEqual(meta.status_code, 200)
        self.assertGreater(meta.get_json()["stats_species_count"], 50)

        pool = self.client.get("/api/generator/pool/gen9ubers")
        self.assertEqual(pool.status_code, 200)
        self.assertGreater(len(pool.get_json()), 50)

        ranked = self.client.get("/api/generator/ranked/gen9doublesou?limit=2")
        self.assertEqual(ranked.status_code, 200)
        self.assertEqual(len(ranked.get_json()["teams"]), 2)


if __name__ == "__main__":
    unittest.main()
