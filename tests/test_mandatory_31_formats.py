import unittest

import app
from engine.data_engine import parse_showdown_team_paste
from engine.format_registry import get_format
from engine.mandatory_formats import MANDATORY_31_FORMATS


class TestMandatory31Formats(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.app.test_client()
        resp = cls.client.get("/api/generator/mandatory-formats")
        assert resp.status_code == 200
        cls.catalog = resp.get_json()
        cls.by_index = {e["index"]: e for e in cls.catalog["entries"]}
        cls.group_ids = {
            grp: {item["id"] for item in items}
            for grp, items in cls.catalog["groups"].items()
        }

    def test_catalog_counts_and_groups_and_page_ui(self):
        self.assertEqual(self.catalog["total_mandatory"], 31)
        self.assertEqual(len(MANDATORY_31_FORMATS), 31)
        self.assertEqual(self.catalog["supported_mandatory"], 22)
        self.assertEqual(self.catalog["unavailable_mandatory"], 9)
        self.assertEqual(
            self.catalog["groups_order"],
            ["Random Battles", "Singles", "Doubles", "Pokémon Champions", "Other Formats"],
        )
        page = self.client.get("/generator")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("formatSearchInput", html)
        self.assertIn("fmtGroupsBar", html)
        self.assertIn("/api/generator/mandatory-formats", html)
        self.assertIn("/api/generator/regenerate-slot", html)

    def _assert_entry(self, index, expected_name, expected_id, expected_group, expected_status, expected_engine):
        entry = self.by_index[index]
        self.assertEqual(entry["requested_name"], expected_name)
        self.assertEqual(entry["resolved_id"], expected_id)
        self.assertEqual(entry["group"], expected_group)
        self.assertEqual(entry["status"], expected_status)
        self.assertEqual(entry["engine_type"], expected_engine)

        # 1. Appears in selector catalog group
        sel_id = expected_id or f"__unavailable_{index}"
        self.assertIn(sel_id, self.group_ids[expected_group])

        # Unavailable formats MUST honestly return 400 + reason + alternatives (never faked)
        if expected_status == "unavailable":
            self.assertTrue(entry.get("reason"))
            self.assertTrue(entry.get("alternatives"))
            resp = self.client.post("/api/generator/generate", json={"format": sel_id, "count": 1})
            self.assertEqual(resp.status_code, 400, expected_name)
            body = resp.get_json()
            self.assertEqual(body.get("status"), "unavailable")
            self.assertTrue(body.get("reason"))
            self.assertTrue(body.get("alternatives"))
            return None

        # 2 & 3. Format ID resolves and ruleset loads from Showdown registry
        fmt_meta = get_format(expected_id)
        self.assertIsNotNone(fmt_meta, expected_id)
        self.assertIn("rules", fmt_meta)
        self.assertTrue(entry.get("ruleSummary"))

        # 4 & 5. Generate team using correct engine
        resp = self.client.post(
            "/api/generator/generate",
            json={"format": expected_id, "count": 1, "attempts": 18, "validate": True},
        )
        self.assertEqual(resp.status_code, 200, f"{expected_name}: {resp.get_data(as_text=True)[:300]}")
        data = resp.get_json()
        self.assertGreaterEqual(len(data.get("teams") or []), 1, expected_name)
        team = data["teams"][0]
        mons = team["pokemon"]
        self.assertEqual(len(mons), 6, expected_name)

        # Required metadata across ALL generated formats
        self.assertTrue(team.get("win_conditions"), f"Missing win_conditions on {expected_name}")
        self.assertIsInstance(team.get("mechanics"), dict)
        self.assertIn("showdown_paste", team)
        self.assertIn("weaknesses", team)
        self.assertIn("threats", team)
        for m in mons:
            self.assertGreaterEqual(len(m.get("explanation_lines") or []), 5, expected_name)
            for k in ("species", "name", "ability", "nature", "evs", "ivs", "moves", "level"):
                self.assertIn(k, m)

        # 6. Random vs Constructed legality & engine verification
        if expected_engine == "showdown_random":
            self.assertTrue(data.get("is_random"))
            self.assertTrue(str(data.get("generator_engine", "")).startswith("pokemon-showdown:Teams.generate("))
            self.assertTrue(team["legality"]["valid"])
        else:
            self.assertFalse(data.get("is_random"))
            self.assertTrue(
                team["legality"]["valid"],
                f"{expected_name} ({expected_id}) failed legality: {team['legality']}",
            )
            if fmt_meta["rules"].get("itemClause"):
                items = [str(m.get("item") or "").lower() for m in mons if m.get("item")]
                self.assertEqual(len(items), len(set(items)), f"Item Clause violated in {expected_name}: {items}")

        # Format-specific invariants
        if expected_id == "gen9freeforallrandombattle":
            self.assertEqual(team["mechanics"]["gameType"], "freeforall")
        elif fmt_meta["gameType"] == "doubles":
            self.assertEqual(team["mechanics"]["gameType"], "doubles")
        if expected_id == "gen9lc":
            self.assertTrue(all(int(m["level"]) == 5 for m in mons))
        if expected_id == "gen9monotype":
            common = set(mons[0]["types"])
            for m in mons[1:]:
                common &= set(m["types"])
            self.assertTrue(common, f"Monotype has no shared type: {[m['types'] for m in mons]}")
        if expected_id.startswith("gen9champions"):
            self.assertFalse(team["mechanics"]["allowTera"])
            self.assertLessEqual(team["mechanics"]["evLimit"] or 66, 66)
            for m in mons:
                self.assertLessEqual(sum(m["evs"].values()), 66)
                self.assertTrue(all(v <= 32 for v in m["evs"].values()))
        if expected_id == "gen9doublesubers":
            self.assertEqual(team["provenance"]["source_type"], "composite_pool")
        if expected_id == "gen9doublesuu":
            self.assertEqual(team["provenance"]["source_type"], "composite_pool")

        # 7. Exported Showdown paste re-parses cleanly
        parsed = parse_showdown_team_paste(team["showdown_paste"], format_id=expected_id)
        self.assertEqual(len(parsed), 6, f"Paste failed to re-parse 6 mons for {expected_name}")
        for pm in parsed:
            self.assertTrue(pm.get("name") or pm.get("species"))
            self.assertGreaterEqual(len(pm.get("moves") or []), 1)

        # 8. Builder / Arena compatibility checks
        for m in mons:
            self.assertIsInstance(m["moves"], list)
            self.assertGreaterEqual(len(m["moves"]), 1)
            self.assertIsInstance(m["evs"], dict)
            self.assertIsInstance(m["ivs"], dict)
        return team

    # --- 1–5 Random Battles ---
    def test_01_random_battle(self):
        self._assert_entry(1, "Random Battle", "gen9randombattle", "Random Battles", "supported", "showdown_random")

    def test_02_unrated_random_battle(self):
        self._assert_entry(2, "Unrated Random Battle", "gen9unratedrandombattle", "Random Battles", "supported", "showdown_random")

    def test_03_ffa_random_battle(self):
        self._assert_entry(3, "Free-For-All Random Battle", "gen9freeforallrandombattle", "Random Battles", "supported", "showdown_random")

    def test_04_random_battle_blitz(self):
        self._assert_entry(4, "Random Battle (Blitz)", "gen9randombattleblitz", "Random Battles", "supported", "showdown_random")

    def test_05_random_doubles_battle(self):
        self._assert_entry(5, "Random Doubles Battle", "gen9randomdoublesbattle", "Random Battles", "supported", "showdown_random")

    # --- 6–16 Standard Singles ---
    def test_06_ou(self):
        self._assert_entry(6, "OU", "gen9ou", "Singles", "supported", "ou_live")

    def test_07_ou_suspect_test(self):
        self._assert_entry(7, "OU (Suspect Test)", None, "Singles", "unavailable", "unavailable")

    def test_08_ubers(self):
        self._assert_entry(8, "Ubers", "gen9ubers", "Singles", "supported", "multiformat_smogon")

    def test_09_uu(self):
        self._assert_entry(9, "UU", "gen9uu", "Singles", "supported", "multiformat_smogon")

    def test_10_ru(self):
        self._assert_entry(10, "RU", "gen9ru", "Singles", "supported", "multiformat_smogon")

    def test_11_nu(self):
        self._assert_entry(11, "NU", "gen9nu", "Singles", "supported", "multiformat_smogon")

    def test_12_pu(self):
        self._assert_entry(12, "PU", "gen9pu", "Singles", "supported", "multiformat_smogon")

    def test_13_lc(self):
        self._assert_entry(13, "LC", "gen9lc", "Singles", "supported", "multiformat_smogon")

    def test_14_monotype(self):
        self._assert_entry(14, "Monotype", "gen9monotype", "Singles", "supported", "multiformat_smogon")

    def test_15_cap(self):
        self._assert_entry(15, "CAP", "gen9cap", "Singles", "supported", "multiformat_smogon")

    def test_16_sv_singles(self):
        t = self._assert_entry(16, "S/V Singles", "gen9bssregi", "Singles", "section_mapped", "multiformat_smogon")
        self.assertEqual(t["mechanics"]["pickedTeamSize"], 3)

    # --- 17–27 Pokémon Champions ---
    def test_17_champions_ou(self):
        t = self._assert_entry(17, "[Champions] OU", "gen9championsou", "Pokémon Champions", "supported", "multiformat_smogon")
        self.assertTrue(t["mechanics"]["allowMega"])
        self.assertTrue(t["mechanics"]["itemClause"])

    def test_18_champions_ou_suspect(self):
        self._assert_entry(18, "[Champions] OU (Suspect Test)", None, "Pokémon Champions", "unavailable", "unavailable")

    def test_19_champions_national_dex(self):
        self._assert_entry(19, "[Champions] National Dex", None, "Pokémon Champions", "unavailable", "unavailable")

    def test_20_champions_doubles_ou(self):
        self._assert_entry(20, "[Champions] Doubles OU", None, "Pokémon Champions", "unavailable", "unavailable")

    def test_21_champions_vgc_2026_reg_md(self):
        self._assert_entry(21, "[Champions] VGC 2026 Reg M-D", None, "Pokémon Champions", "unavailable", "unavailable")

    def test_22_champions_vgc_2026_reg_md_bo3(self):
        self._assert_entry(22, "[Champions] VGC 2026 Reg M-D (Bo3)", None, "Pokémon Champions", "unavailable", "unavailable")

    def test_23_champions_bss_reg_md(self):
        self._assert_entry(23, "[Champions] BSS Reg M-D", None, "Pokémon Champions", "unavailable", "unavailable")

    def test_24_champions_section(self):
        self._assert_entry(24, "Champions", "gen9championsou", "Pokémon Champions", "section_mapped", "multiformat_smogon")

    def test_25_champions_random_battle(self):
        t = self._assert_entry(25, "[Champions] Random Battle", "gen9championsrandombattle", "Pokémon Champions", "supported", "showdown_random")
        self.assertEqual(t["mechanics"]["mod"], "champions")

    def test_26_champions_random_doubles(self):
        self._assert_entry(26, "[Champions] Random Doubles Battle", None, "Pokémon Champions", "unavailable", "unavailable")

    def test_27_champions_roster_ranch_rumble(self):
        self._assert_entry(27, "[Champions] Roster Ranch Rumble", None, "Pokémon Champions", "unavailable", "unavailable")

    # --- 28–31 Doubles ---
    def test_28_doubles_ou(self):
        self._assert_entry(28, "Doubles OU", "gen9doublesou", "Doubles", "supported", "multiformat_smogon")

    def test_29_sv_doubles(self):
        t = self._assert_entry(29, "S/V Doubles", "gen9vgc2025regi", "Doubles", "section_mapped", "multiformat_smogon")
        self.assertEqual(t["mechanics"]["pickedTeamSize"], 4)

    def test_30_doubles_ubers(self):
        self._assert_entry(30, "Doubles Ubers", "gen9doublesubers", "Doubles", "supported", "doubles_legality_pool")

    def test_31_doubles_uu(self):
        self._assert_entry(31, "Doubles UU", "gen9doublesuu", "Doubles", "supported", "doubles_legality_pool")

    def test_extra_champions_vgc_bss_and_regenerate_slot(self):
        for fid in ("gen9championsvgc2026regmb", "gen9championsbssregmb"):
            r = self.client.post("/api/generator/generate", json={"format": fid, "count": 1, "validate": True})
            self.assertEqual(r.status_code, 200, fid)
            t = r.get_json()["teams"][0]
            self.assertTrue(t["legality"]["valid"], f"{fid}: {t['legality']}")
            self.assertFalse(t["mechanics"]["allowTera"])

        # Slot regeneration preserves the other 5 slots on constructed + random formats
        gen = self.client.post("/api/generator/generate", json={"format": "gen9championsou", "count": 1, "validate": True}).get_json()["teams"][0]
        old_species = [m["species"] for m in gen["pokemon"]]
        rep_r = self.client.post(
            "/api/generator/regenerate-slot",
            json={"format": "gen9championsou", "team": gen["pokemon"], "slot_index": 2, "validate": True},
        )
        self.assertEqual(rep_r.status_code, 200)
        rep = rep_r.get_json()
        self.assertTrue(rep["ok"])
        new_species = [m["species"] for m in rep["team"]["pokemon"]]
        self.assertNotEqual(new_species[2], old_species[2])
        for i in (0, 1, 3, 4, 5):
            self.assertEqual(new_species[i], old_species[i])
        self.assertTrue(rep["team"]["legality"]["valid"], rep["team"]["legality"])

        # Random slot regeneration
        rb = self.client.post("/api/generator/generate", json={"format": "gen9randombattle", "count": 1}).get_json()["teams"][0]
        rr = self.client.post(
            "/api/generator/regenerate-slot",
            json={"format": "gen9randombattle", "team": rb["pokemon"], "slot_index": 0},
        )
        self.assertEqual(rr.status_code, 200)
        self.assertEqual(len(rr.get_json()["team"]["pokemon"]), 6)

    def test_random_meta_and_pool_endpoints(self):
        meta = self.client.get("/api/generator/meta/gen9randombattle")
        self.assertEqual(meta.status_code, 200)
        self.assertTrue(meta.get_json()["isRandom"])
        pool = self.client.get("/api/generator/pool/gen9randombattle")
        self.assertEqual(pool.status_code, 200)
        self.assertEqual(pool.get_json()["species"], [])


if __name__ == "__main__":
    unittest.main()
