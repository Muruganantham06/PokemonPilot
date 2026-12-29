import unittest

import app
from engine import data_engine as de
from engine import format_registry as fr
from engine import multiformat_generator as mfg


class TestCompleteDBAndLCCups(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.app.test_client()

    def test_sirfetchd_apostrophe_forms_and_pokedex_number_search(self):
        # ASCII apostrophe MUST find Sirfetch’d, Farfetch’d, Farfetch’d-Galar
        res = self.client.get("/api/species?q=Sirfetch'd").get_json()
        self.assertTrue(any("Sirfetch" in s["name"] for s in res), f"Sirfetch'd not found: {res}")
        self.assertEqual(res[0]["sprite"], "sirfetchd")

        # Pokédex #865 finds Sirfetch'd
        by_num = self.client.get("/api/species?q=865").get_json()
        self.assertTrue(any("Sirfetch" in s["name"] for s in by_num))

        # Farfetch'd-Galar & Zorua-Hisui & Mega Charizard
        ff = self.client.get("/api/species?q=Farfetch'd").get_json()
        self.assertGreaterEqual(len(ff), 2)
        hz = self.client.get("/api/species?q=Zorua-Hisui").get_json()
        self.assertTrue(any("Hisui" in s["name"] for s in hz))
        mega = self.client.get("/api/species?q=Charizard-Mega").get_json()
        self.assertGreaterEqual(len(mega), 2)

        # Complete species+forms catalog exceeds 1000
        all_sp = self.client.get("/api/species?all=1&limit=2000").get_json()
        self.assertGreater(len(all_sp), 1000)

    def test_complete_item_db_mega_z_and_icons(self):
        all_items = self.client.get("/api/items/search?limit=1000").get_json()
        self.assertGreaterEqual(len(all_items), 500)
        names = {i["name"] for i in all_items}
        for must in ("Choice Band", "Choice Specs", "Choice Scarf", "Life Orb", "Leftovers", "Heavy-Duty Boots", "Eviolite", "Charizardite X", "Normalium Z"):
            self.assertIn(must, names)

        # Generation/format gating hides Mega & Z when disallowed
        no_mz = self.client.get("/api/items/search?allow_mega=0&allow_z=0&limit=1000").get_json()
        no_mz_names = {i["name"] for i in no_mz}
        self.assertNotIn("Charizardite X", no_mz_names)
        self.assertNotIn("Normalium Z", no_mz_names)

        # Icon sheet covers every battle item
        ispr = self.client.get("/api/item-sprites").get_json()
        missing = [i["name"] for i in all_items if i["name"].lower() not in ispr and i["id"] not in ispr]
        self.assertEqual(missing, [])

    def test_all_6_legacy_lc_cups_in_registry_and_generator(self):
        expected_lc = ["gen3lc", "gen4lc", "gen5lc", "gen6lc", "gen7lc", "gen8lc", "gen9lc"]
        reg_ids = {f["id"] for f in fr.list_formats()}
        gen_ids = {f["id"] for f in mfg.list_generator_formats()}
        self.assertGreaterEqual(len(gen_ids), 36)

        ban_counts = {}
        for fid in expected_lc:
            self.assertIn(fid, reg_ids, f"{fid} missing from global format registry")
            self.assertIn(fid, gen_ids, f"{fid} missing from generator formats")
            rules = fr.get_format_rules(fid)
            self.assertEqual(rules["rules"]["maxLevel"], 5, fid)
            ban_counts[fid] = len(rules["banlist"])

            # Generate real Level 5 LC Cup team WITH non-empty held-item recommendations
            out = mfg.generate_multiformat_teams(fid, count=1, validate=False)["teams"][0]
            self.assertEqual(len(out["pokemon"]), 6, fid)
            self.assertTrue(all(m["level"] == 5 for m in out["pokemon"]), fid)
            self.assertTrue(all(m.get("item") for m in out["pokemon"]), f"{fid} generated missing held item: {[(m['name'], m.get('item')) for m in out['pokemon']]}")

        # Verify distinct banlists (not cloned/renamed copies!)
        self.assertGreater(len(set(ban_counts.values())), 2)


if __name__ == "__main__":
    unittest.main()
