import os
import subprocess
import unittest
from pathlib import Path

from engine.damage_engine import calculate_single
from engine.data_engine import search_species
from engine.generator_service import check_single_set_legality
from engine.node_runner import get_node_executable, node_subprocess_kwargs

ROOT = Path(__file__).resolve().parent.parent


class TestWindowsOptimization(unittest.TestCase):
    def test_launchers_exist(self):
        start_bat = ROOT / "start_pokemonpilot.bat"
        stop_bat = ROOT / "stop_pokemonpilot.bat"
        self.assertTrue(start_bat.exists())
        self.assertTrue(stop_bat.exists())
        txt = start_bat.read_text(encoding="utf-8")
        self.assertIn("PYTHONUTF8=1", txt)
        self.assertIn("app.py", txt)

    def test_node_runner_utf8_and_no_window(self):
        self.assertTrue(get_node_executable())
        kw = node_subprocess_kwargs()
        self.assertEqual(kw["encoding"], "utf-8")
        self.assertEqual(kw["errors"], "replace")
        if os.name == "nt":
            self.assertEqual(kw.get("creationflags"), getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def test_utf8_pokemon_round_trip(self):
        # Names with curly apostrophe (’) and accented é
        self.assertTrue(any("Sirfetch" in p["name"] for p in search_species("Sirfetch")))
        self.assertTrue(any("Flab" in p["name"] for p in search_species("Flabe")))

        res = calculate_single(
            {"species": "Sirfetch’d", "ability": "Scrappy", "nature": "Adamant", "evs": {"atk": 252}},
            {"species": "Flabébé", "nature": "Bold", "evs": {"hp": 252, "def": 252}},
            "Close Combat",
        )
        self.assertTrue(res["success"])
        self.assertGreater(res["damageRange"][1], 0)

        chk = check_single_set_legality("gen9nationaldex", {
            "species": "Sirfetch’d",
            "ability": "Scrappy",
            "item": "Leek",
            "nature": "Adamant",
            "moves": ["Close Combat", "First Impression", "Knock Off", "Poison Jab"],
            "evs": {"atk": 252, "spe": 252, "hp": 4},
            "level": 100,
        })
        self.assertTrue(chk["valid"], chk)


if __name__ == "__main__":
    unittest.main()
