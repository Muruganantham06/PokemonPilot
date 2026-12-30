"""Regression tests for the PokémonPilot Team Generator IQ upgrade.

Covers:
- Showdown-grounded weather and terrain mechanics
- Move / ability / item evaluation
- 16-role inference
- National Dex Mega Evolution and Z-Move intelligence
- Centralized format restrictions and never-falsely-legal guarantees
- 14-criterion transparent team scoring and legality caps
- Actionable quality-checker warnings and detailed explanations
- Live and multiformat generation integration

Mechanics data is exported directly from the installed pokemon-showdown package
(data/showdown-mechanics.json via export-mechanics.js) and team legality is
cross-checked with the real Showdown TeamValidator where possible.
"""

import unittest
from pathlib import Path

import engine.battle_intelligence as bi
from engine.format_registry import get_format, get_format_rules
from engine.generator_service import generate_live_teams
from engine.multiformat_generator import generate_multiformat_teams
from engine.team_normalizer import normalize_team
from engine.team_validator import validate_team

ROOT = Path(__file__).resolve().parent.parent


def _fmt(fmt_id):
    return get_format(fmt_id) or {}, (get_format_rules(fmt_id) or {}).get("rules") or {}


def _mon(species, item="", ability="", moves=None, nature="Serious", evs=None, level=100):
    full_evs = {"hp": 0, "atk": 0, "def": 0, "spa": 0, "spd": 0, "spe": 0}
    if isinstance(evs, dict):
        full_evs.update(evs)
    return {
        "species": species,
        "name": species,
        "item": item,
        "ability": ability,
        "moves": list(moves or []),
        "nature": nature,
        "level": level,
        "evs": full_evs,
        "ivs": {"hp": 31, "atk": 31, "def": 31, "spa": 31, "spd": 31, "spe": 31},
    }


def _weather_ctx(kind):
    setters = {
        "sun": _mon("Torkoal", "Heat Rock", "Drought", ["Lava Plume", "Stealth Rock", "Rapid Spin", "Body Press"]),
        "rain": _mon("Pelipper", "Damp Rock", "Drizzle", ["Scald", "Hurricane", "Roost", "U-turn"]),
        "sand": _mon("Tyranitar", "Smooth Rock", "Sand Stream", ["Stone Edge", "Stealth Rock", "Knock Off", "Ice Punch"]),
        "snow": _mon("Abomasnow", "Icy Rock", "Snow Warning", ["Blizzard", "Aurora Veil", "Earth Power", "Leech Seed"]),
    }
    return bi.derive_context([setters[kind]], kind)


def _terrain_ctx(kind):
    setters = {
        "electric": _mon("Pincurchin", "Terrain Extender", "Electric Surge", ["Discharge", "Surf", "Recover", "Toxic Spikes"]),
        "grassy": _mon("Rillaboom", "Terrain Extender", "Grassy Surge", ["Grassy Glide", "Wood Hammer", "U-turn", "Knock Off"]),
        "psychic": _mon("Indeedee", "Terrain Extender", "Psychic Surge", ["Psychic", "Hyper Voice", "Trick", "Healing Wish"]),
        "misty": _mon("Tapu Fini", "Terrain Extender", "Misty Surge", ["Moonblast", "Surf", "Taunt", "Defog"]),
    }
    return bi.derive_context([setters[kind]], "any")


def _legal_natdex_team():
    return [
        _mon("Charizard", "Charizardite Y", "Blaze", ["Flamethrower", "Hurricane", "Roost", "Solar Beam"], "Timid", {"spa": 252, "spe": 252, "hp": 4}),
        _mon("Garchomp", "Life Orb", "Rough Skin", ["Earthquake", "Outrage", "Swords Dance", "Stone Edge"], "Jolly", {"atk": 252, "spe": 252, "hp": 4}),
        _mon("Gholdengo", "Choice Specs", "Good as Gold", ["Make It Rain", "Shadow Ball", "Trick", "Focus Blast"], "Timid", {"spa": 252, "spe": 252, "hp": 4}),
        _mon("Great Tusk", "Heavy-Duty Boots", "Protosynthesis", ["Headlong Rush", "Close Combat", "Rapid Spin", "Stealth Rock"], "Jolly", {"atk": 252, "spe": 252, "hp": 4}),
        _mon("Iron Valiant", "Choice Scarf", "Quark Drive", ["Moonblast", "Close Combat", "Knock Off", "Trick"], "Jolly", {"atk": 252, "spe": 252, "hp": 4}),
        _mon("Blissey", "Leftovers", "Natural Cure", ["Soft-Boiled", "Seismic Toss", "Heal Bell", "Toxic"], "Calm", {"hp": 252, "spd": 252, "def": 4}),
    ]


class TestBattleIntelligenceMechanics(unittest.TestCase):
    def test_showdown_mechanics_data_loaded_and_cached(self):
        data = bi._load_data()
        self.assertIs(data, bi._load_data())
        raw = data["raw"]
        self.assertGreaterEqual(len(raw["moves"]), 900)
        self.assertGreaterEqual(len(raw["items"]), 580)
        self.assertGreaterEqual(len(raw["abilities"]), 315)
        self.assertGreaterEqual(len(raw["species"]), 1500)
        self.assertEqual(len(data["mega_stones"]), 93)
        self.assertEqual(len(data["z_crystals"]), 35)

        hurricane = bi.get_move("Hurricane")
        self.assertEqual(hurricane["basePower"], 110)
        self.assertEqual(hurricane["accuracy"], 70)
        self.assertEqual(bi.get_ability("Drizzle")["name"], "Drizzle")
        charizard = bi.get_species("Charizard")
        self.assertEqual(charizard["types"], ["Fire", "Flying"])
        self.assertEqual(bi.get_item("Choice Band")["name"], "Choice Band")

    def test_hurricane_thunder_sun_rain_accuracy_warnings(self):
        sun_ctx = _weather_ctx("sun")
        rain_ctx = _weather_ctx("rain")
        mon = _mon("Tornadus-Therian", "Life Orb", "Regenerator", ["Hurricane"])
        sun_ev = bi.evaluate_move("Hurricane", mon, sun_ctx)
        rain_ev = bi.evaluate_move("Hurricane", mon, rain_ctx)

        self.assertEqual(sun_ev["environment"]["accuracy"], 50)
        self.assertEqual(sun_ev["environment"]["accuracy_state"], "reduced")
        self.assertLess(sun_ev["score"], rain_ev["score"])
        msgs = [w["message"] for w in sun_ev["warnings"]]
        self.assertIn("WARNING: Hurricane has reduced accuracy in Sun.", msgs)
        warn = next(w for w in sun_ev["warnings"] if w["message"] == "WARNING: Hurricane has reduced accuracy in Sun.")
        self.assertTrue(warn["recommendation"].startswith("Recommendation:"))
        self.assertIn("Air Slash", warn["recommendation"])
        self.assertIn("Recommendation:", warn["text"])

        self.assertIsNone(rain_ev["environment"]["accuracy"])
        self.assertEqual(rain_ev["environment"]["accuracy_state"], "perfect")
        self.assertEqual(rain_ev["warnings"], [])
        self.assertTrue(any("perfect accuracy in Rain" in n for n in rain_ev["environment"]["notes"]))

        thunder_sun = bi.evaluate_move("Thunder", _mon("Dragapult", "Choice Specs", "Infiltrator", ["Thunder"]), sun_ctx)
        thunder_rain = bi.evaluate_move("Thunder", _mon("Dragapult", "Choice Specs", "Infiltrator", ["Thunder"]), rain_ctx)
        self.assertEqual(thunder_sun["environment"]["accuracy"], 50)
        self.assertTrue(any("Thunder has reduced accuracy in Sun." in w["message"] for w in thunder_sun["warnings"]))
        self.assertEqual(thunder_rain["warnings"], [])
        self.assertEqual(thunder_rain["environment"]["accuracy_state"], "perfect")

    def test_solar_moves_weather_ball_hydro_steam_and_weather_moves(self):
        sun_ctx = _weather_ctx("sun")
        rain_ctx = _weather_ctx("rain")
        snow_ctx = _weather_ctx("snow")
        sand_ctx = _weather_ctx("sand")
        none_ctx = bi.derive_context([_mon("Pikachu", "", "Static", ["Thunderbolt"])], "any")

        solar_mon = _mon("Venusaur", "Life Orb", "Chlorophyll", ["Solar Beam"])
        sun_solar = bi.evaluate_move("Solar Beam", solar_mon, sun_ctx)
        rain_solar = bi.evaluate_move("Solar Beam", solar_mon, rain_ctx)
        self.assertEqual(sun_solar["power_mult"], 1.0)
        self.assertEqual(sun_solar["warnings"], [])
        self.assertTrue(any("without charging in Sun" in n for n in sun_solar["environment"]["notes"]))
        self.assertEqual(rain_solar["power_mult"], 0.5)
        self.assertTrue(any("halved in power in Rain" in w["message"] for w in rain_solar["warnings"]))
        self.assertLess(rain_solar["score"], sun_solar["score"])

        solar_blade_rain = bi.evaluate_move("Solar Blade", _mon("Ceruledge", "Life Orb", "Flash Fire", ["Solar Blade"]), rain_ctx)
        self.assertEqual(solar_blade_rain["power_mult"], 0.5)
        self.assertTrue(solar_blade_rain["warnings"])

        weather_ball = bi.evaluate_move("Weather Ball", _mon("Venusaur", "Life Orb", "Chlorophyll", ["Weather Ball"]), sun_ctx)
        self.assertEqual(weather_ball["power_mult"], 3.0)
        self.assertEqual(weather_ball["type_override"], "Fire")
        self.assertTrue(any("100 BP Fire-type" in n and "150 BP" in n for n in weather_ball["environment"]["notes"]))

        # Generic Sun/Rain type modifiers: Fire 1.5x in Sun, Water halved in Sun
        # (except Hydro Steam); Water 1.5x in Rain, Fire halved in Rain.
        flamethrower_sun = bi.evaluate_move("Flamethrower", _mon("Charizard", "Life Orb", "Blaze", ["Flamethrower"]), sun_ctx)
        self.assertEqual(flamethrower_sun["power_mult"], 1.5)
        self.assertTrue(any("boosted 1.5x in Sun" in n for n in flamethrower_sun["environment"]["notes"]))
        scald_sun = bi.evaluate_move("Scald", _mon("Pelipper", "Damp Rock", "Drizzle", ["Scald"]), sun_ctx)
        self.assertEqual(scald_sun["power_mult"], 0.5)
        self.assertTrue(any(w["code"] == "weather_water_sun" and "halved in power in Sun" in w["message"] for w in scald_sun["warnings"]))
        surges_sun = bi.evaluate_move("Surging Strikes", _mon("Urshifu-Rapid-Strike", "Choice Band", "Unseen Fist", ["Surging Strikes"]), sun_ctx)
        self.assertEqual(surges_sun["power_mult"], 0.5)
        scald_rain = bi.evaluate_move("Scald", _mon("Pelipper", "Damp Rock", "Drizzle", ["Scald"]), rain_ctx)
        self.assertEqual(scald_rain["power_mult"], 1.5)
        self.assertTrue(any("boosted 1.5x in Rain" in n for n in scald_rain["environment"]["notes"]))
        flamethrower_rain = bi.evaluate_move("Flamethrower", _mon("Charizard", "Life Orb", "Blaze", ["Flamethrower"]), rain_ctx)
        self.assertEqual(flamethrower_rain["power_mult"], 0.5)
        self.assertTrue(any(w["code"] == "weather_fire_rain" and "halved in power in Rain" in w["message"] for w in flamethrower_rain["warnings"]))
        hydro_steam_rain = bi.evaluate_move("Hydro Steam", _mon("Walking Wake", "Booster Energy", "Protosynthesis", ["Hydro Steam"]), rain_ctx)
        self.assertEqual(hydro_steam_rain["power_mult"], 1.5)

        hydro_steam = bi.evaluate_move("Hydro Steam", _mon("Walking Wake", "Booster Energy", "Protosynthesis", ["Hydro Steam"]), sun_ctx)
        self.assertEqual(hydro_steam["power_mult"], 1.5)
        self.assertTrue(any("boosted 1.5x in Sun" in n for n in hydro_steam["environment"]["notes"]))

        electro_shot = bi.evaluate_move("Electro Shot", _mon("Archaludon", "Assault Vest", "Stamina", ["Electro Shot"]), rain_ctx)
        self.assertTrue(any("without charging in Rain" in n for n in electro_shot["environment"]["notes"]))

        blizzard_snow = bi.evaluate_move("Blizzard", _mon("Abomasnow", "", "Snow Warning", ["Blizzard"]), snow_ctx)
        blizzard_none = bi.evaluate_move("Blizzard", _mon("Abomasnow", "", "Snow Warning", ["Blizzard"]), none_ctx)
        self.assertIsNone(blizzard_snow["environment"]["accuracy"])
        self.assertEqual(blizzard_snow["warnings"], [])
        self.assertEqual(blizzard_none["environment"]["accuracy"], 70)
        self.assertTrue(any("70% accuracy without Snow" in w["message"] for w in blizzard_none["warnings"]))

        veil_snow = bi.evaluate_move("Aurora Veil", _mon("Ninetales-Alola", "Icy Rock", "Snow Warning", ["Aurora Veil"]), snow_ctx)
        veil_none = bi.evaluate_move("Aurora Veil", _mon("Ninetales-Alola", "Icy Rock", "Snow Warning", ["Aurora Veil"]), none_ctx)
        self.assertEqual(veil_snow["warnings"], [])
        self.assertGreater(veil_snow["score"], veil_none["score"])
        self.assertTrue(any(w["code"] == "weather_aurora_veil" and w["severity"] == "error" for w in veil_none["warnings"]))

        growth = bi.evaluate_move("Growth", _mon("Venusaur", "Life Orb", "Chlorophyll", ["Growth"]), sun_ctx)
        self.assertTrue(any("both Attack and Sp. Atk by 2 stages in Sun" in n for n in growth["environment"]["notes"]))

        morning_sun = bi.evaluate_move("Morning Sun", _mon("Torkoal", "Heat Rock", "Drought", ["Morning Sun"]), sun_ctx)
        morning_rain = bi.evaluate_move("Morning Sun", _mon("Torkoal", "Heat Rock", "Drought", ["Morning Sun"]), rain_ctx)
        self.assertTrue(any("2/3 HP in Sun" in n for n in morning_sun["environment"]["notes"]))
        self.assertTrue(any("only 1/4 HP in Rain" in n for n in morning_rain["environment"]["notes"]))
        shore_up = bi.evaluate_move("Shore Up", _mon("Palossand", "Leftovers", "Water Compaction", ["Shore Up"]), sand_ctx)
        self.assertTrue(any("2/3 HP in Sandstorm" in n for n in shore_up["environment"]["notes"]))

    def test_weather_abilities_and_items_synergy(self):
        fi, ru = _fmt("gen9nationaldex")
        rain_ctx = _weather_ctx("rain")
        sun_ctx = _weather_ctx("sun")
        none_ctx = bi.derive_context([_mon("Pikachu", "", "Static", ["Thunderbolt"])], "any")

        swampert = _mon("Swampert", "Life Orb", "Swift Swim", ["Waterfall", "Earthquake", "Ice Punch", "Liquidation"])
        rain_ab = bi.evaluate_ability(swampert, "Swift Swim", rain_ctx, None, fi, ru)
        no_ab = bi.evaluate_ability(swampert, "Swift Swim", none_ctx, None, fi, ru)
        self.assertGreater(rain_ab["score"], no_ab["score"])
        self.assertTrue(any("doubles Speed in Rain" in r for r in rain_ab["reasons"]))
        self.assertTrue(any(w["code"] == "ability_weather_missing" for w in no_ab["warnings"]))

        slush = bi.evaluate_ability(
            _mon("Sandslash-Alola", "Life Orb", "Slush Rush", ["Icicle Crash"]), "Slush Rush", none_ctx, None, fi, ru
        )
        self.assertTrue(any("no effect without Snow" in w["message"] for w in slush["warnings"]))

        proto = _mon("Great Tusk", "Heavy-Duty Boots", "Protosynthesis", ["Headlong Rush", "Close Combat", "Rapid Spin", "Stealth Rock"])
        proto_none = bi.evaluate_ability(proto, "Protosynthesis", none_ctx, None, fi, ru)
        self.assertTrue(any(w["code"] == "ability_weather_missing" and "Protosynthesis" in w["message"] for w in proto_none["warnings"]))
        proto_booster = _mon("Great Tusk", "Booster Energy", "Protosynthesis", proto["moves"])
        proto_active = bi.evaluate_ability(proto_booster, "Protosynthesis", none_ctx, None, fi, ru)
        self.assertFalse(any(w["code"] == "ability_weather_missing" for w in proto_active["warnings"]))
        self.assertTrue(any("Booster Energy" in r for r in proto_active["reasons"]))
        item_ev = bi.evaluate_item(proto_booster, "Booster Energy", none_ctx, fi, ru, team=[proto_booster])
        self.assertGreaterEqual(item_ev["score"], 75)
        self.assertTrue(any("activates Protosynthesis" in r for r in item_ev["reasons"]))

        quark_none = bi.evaluate_ability(
            _mon("Iron Valiant", "Life Orb", "Quark Drive", ["Moonblast"]), "Quark Drive", none_ctx, None, fi, ru
        )
        self.assertTrue(any(w["code"] == "ability_terrain_missing" for w in quark_none["warnings"]))
        e_ctx = _terrain_ctx("electric")
        quark_active = bi.evaluate_ability(
            _mon("Iron Valiant", "Life Orb", "Quark Drive", ["Moonblast"]), "Quark Drive", e_ctx, None, fi, ru
        )
        self.assertTrue(any("activated by Electric Terrain" in r for r in quark_active["reasons"]))

        # Weather conflicts and same-weather setters
        mixed = bi.derive_context([
            _mon("Pelipper", "Damp Rock", "Drizzle", ["Scald", "Hurricane"]),
            _mon("Torkoal", "Heat Rock", "Drought", ["Lava Plume", "Stealth Rock"]),
        ], "rain")
        self.assertEqual(mixed["weather"], "rain")
        self.assertTrue(any(w["code"] == "weather_setter_conflict" for w in mixed["weather_conflicts"]))
        self.assertIn("Drizzle", [s["source"] for s in mixed["weather_sources"]])
        self.assertIn("Drought", [s["source"] for s in mixed["weather_sources"]])

        # Sand immunity / chip warnings
        sand_ctx = _weather_ctx("sand")
        ttar = bi.evaluate_ability(_mon("Tyranitar", "Smooth Rock", "Sand Stream", ["Stone Edge"]), "Sand Stream", sand_ctx, None, fi, ru)
        self.assertTrue(any("immune to sand chip" in r for r in ttar["reasons"]))
        self.assertFalse(any(w["code"] == "sand_chip_vulnerable" for w in ttar["warnings"]))
        blissey_sand = bi.evaluate_ability(_mon("Blissey", "Leftovers", "Natural Cure", ["Soft-Boiled"]), "Natural Cure", sand_ctx, None, fi, ru)
        self.assertTrue(any(w["code"] == "sand_chip_vulnerable" for w in blissey_sand["warnings"]))
        self.assertTrue(any(w["recommendation"].startswith("Recommendation:") for w in blissey_sand["warnings"]))

        # Snow Ice Defense boost
        snow_ctx = _weather_ctx("snow")
        aboma = bi.evaluate_ability(_mon("Abomasnow", "Icy Rock", "Snow Warning", ["Blizzard"]), "Snow Warning", snow_ctx, None, fi, ru)
        self.assertTrue(any("Defense is boosted 1.5x in Snow" in r for r in aboma["reasons"]))

        # Weather rocks, terrain extender, seeds
        damp_rock = bi.evaluate_item(_mon("Pelipper", "Damp Rock", "Drizzle", ["Scald", "Hurricane", "Roost", "U-turn"]), "Damp Rock", rain_ctx, fi, ru)
        self.assertGreaterEqual(damp_rock["score"], 80)
        self.assertTrue(any("extends Rain to 8 turns" in r for r in damp_rock["reasons"]))
        heat_bad = bi.evaluate_item(_mon("Garchomp", "Heat Rock", "Rough Skin", ["Earthquake"]), "Heat Rock", none_ctx, fi, ru)
        self.assertTrue(any(w["code"] == "weather_rock_no_synergy" for w in heat_bad["warnings"]))
        extender = bi.evaluate_item(_mon("Rillaboom", "Terrain Extender", "Grassy Surge", ["Grassy Glide"]), "Terrain Extender", _terrain_ctx("grassy"), fi, ru)
        self.assertTrue(any("extends the team's terrain to 8 turns" in r for r in extender["reasons"]))
        seed_ok = bi.evaluate_item(_mon("Rillaboom", "Grassy Seed", "Grassy Surge", ["Grassy Glide"]), "Grassy Seed", _terrain_ctx("grassy"), fi, ru)
        seed_bad = bi.evaluate_item(_mon("Garchomp", "Grassy Seed", "Rough Skin", ["Earthquake"]), "Grassy Seed", none_ctx, fi, ru)
        self.assertFalse(any(w["code"] == "seed_no_terrain" for w in seed_ok["warnings"]))
        self.assertTrue(any(w["code"] == "seed_no_terrain" for w in seed_bad["warnings"]))

    def test_terrain_effects_and_surge_setters(self):
        electric = _terrain_ctx("electric")
        grassy = _terrain_ctx("grassy")
        psychic = _terrain_ctx("psychic")
        misty = _terrain_ctx("misty")
        none_ctx = bi.derive_context([_mon("Pikachu", "", "Static", ["Thunderbolt"])], "any")

        for kind, ctx in (("electric", electric), ("grassy", grassy), ("psychic", psychic), ("misty", misty)):
            self.assertEqual(ctx["terrain"], kind)
            self.assertTrue(ctx["terrain_sources"])

        def mv(move, ctx, species="Regieleki", ability="Transistor"):
            return bi.evaluate_move(move, _mon(species, "Life Orb", ability, [move]), ctx)

        tb = mv("Thunderbolt", electric)
        self.assertAlmostEqual(tb["power_mult"], 1.3, places=2)
        rising = mv("Rising Voltage", electric)
        self.assertGreaterEqual(rising["power_mult"], 2.5)
        self.assertTrue(any("doubles in power" in n for n in rising["environment"]["notes"]))

        glide = mv("Grassy Glide", grassy, "Rillaboom", "Grassy Surge")
        self.assertEqual(glide["priority"], 1)
        self.assertAlmostEqual(glide["power_mult"], 1.3, places=2)
        self.assertTrue(any("+1 priority" in n for n in glide["environment"]["notes"]))

        eq = mv("Earthquake", grassy, "Garchomp", "Rough Skin")
        self.assertEqual(eq["power_mult"], 0.5)
        self.assertTrue(any(w["code"] == "terrain_grassy_quake" and "halved in power" in w["message"] for w in eq["warnings"]))

        expanding = mv("Expanding Force", psychic, "Indeedee", "Psychic Surge")
        self.assertGreaterEqual(expanding["power_mult"], 1.9)
        self.assertTrue(any("hits both foes" in n for n in expanding["environment"]["notes"]))

        draco = mv("Draco Meteor", misty, "Latios", "Levitate")
        self.assertEqual(draco["power_mult"], 0.5)
        self.assertTrue(any(w["code"] == "terrain_misty_dragon" and "Misty Terrain" in w["message"] for w in draco["warnings"]))

        misty_explosion = mv("Misty Explosion", misty, "Tapu Fini", "Misty Surge")
        self.assertEqual(misty_explosion["power_mult"], 1.5)

        expected_types = {"electric": "Electric", "grassy": "Grass", "psychic": "Psychic", "misty": "Fairy"}
        for kind, ctx in (("electric", electric), ("grassy", grassy), ("psychic", psychic), ("misty", misty)):
            pulse = mv("Terrain Pulse", ctx)
            self.assertEqual(pulse["power_mult"], 2.0)
            self.assertEqual(pulse["type_override"], expected_types[kind])
            self.assertTrue(any("Terrain Pulse becomes 100 BP" in n for n in pulse["environment"]["notes"]))
        pulse_none = bi.evaluate_move("Terrain Pulse", _mon("Regieleki", "Life Orb", "Transistor", ["Terrain Pulse"]), none_ctx)
        self.assertEqual(pulse_none["power_mult"], 1.0)
        self.assertTrue(any("loses its terrain bonus" in n for n in pulse_none["environment"]["notes"]))

        # Surge setters / roles
        for ability, kind in (("Electric Surge", "electric"), ("Grassy Surge", "grassy"), ("Psychic Surge", "psychic"), ("Misty Surge", "misty")):
            self.assertEqual(bi.WEATHER_NAMES.get(kind), None)
        rilla = _mon("Rillaboom", "Terrain Extender", "Grassy Surge", ["Grassy Glide", "Wood Hammer", "U-turn", "Knock Off"])
        self.assertIn("Terrain Setter", bi.infer_roles(rilla))
        self.assertIn("Terrain Setter", bi.infer_roles(_mon("Indeedee", "", "Psychic Surge", ["Psychic"])))
        tera = bi.infer_roles(_mon("Terapagos", "", "Tera Shift", ["Tera Starstorm"]))
        self.assertTrue(isinstance(tera, list) and tera)

    def test_move_scoring_fields_warnings_and_redundancy(self):
        ctx = bi.derive_context([], "any")
        unknown = bi.evaluate_move("Definitely Not A Move", _mon("Garchomp", "", "Rough Skin", ["Definitely Not A Move"]), ctx)
        self.assertEqual(unknown["score"], 0.0)
        self.assertTrue(any(w["code"] == "unknown_move" for w in unknown["warnings"]))

        illegal_z = bi.evaluate_move("Devastating Drake", _mon("Garchomp", "", "Rough Skin", ["Devastating Drake"]), ctx)
        self.assertTrue(any(w["code"] == "zmove_in_moveset" and w["severity"] == "error" for w in illegal_z["warnings"]))

        garchomp_ev = bi.evaluate_move("Earthquake", _mon("Garchomp", "Life Orb", "Rough Skin", ["Earthquake"]), ctx)
        for key in ("score", "reasons", "warnings", "environment", "category", "type", "power_mult"):
            self.assertIn(key, garchomp_ev)
        self.assertTrue(any("Ground STAB" in r for r in garchomp_ev["reasons"]))
        self.assertGreater(garchomp_ev["score"], 60)

        wrong_stat = bi.evaluate_move("Earthquake", _mon("Alakazam", "Life Orb", "Magic Guard", ["Earthquake"]), ctx)
        self.assertTrue(any(w["code"] == "move_wrong_stat" and "lower Attack stat" in w["message"] for w in wrong_stat["warnings"]))
        self.assertTrue(any("uses the lower Attack stat" in r for r in wrong_stat["reasons"]))

        low_acc = bi.evaluate_move("Inferno", _mon("Chandelure", "Choice Specs", "Flash Fire", ["Inferno"]), ctx)
        self.assertTrue(any(w["code"] == "move_low_accuracy" for w in low_acc["warnings"]))
        self.assertTrue(any(r["recommendation"].startswith("Recommendation:") for r in low_acc["warnings"]))

        single = bi.evaluate_move("Flamethrower", _mon("Charizard", "Life Orb", "Blaze", ["Flamethrower", "Fire Blast"]), ctx)
        with_other = bi.evaluate_move(
            "Flamethrower", _mon("Charizard", "Life Orb", "Blaze", ["Flamethrower", "Fire Blast"]), ctx,
            team_moves=["Fire Blast"],
        )
        self.assertLess(with_other["score"], single["score"])
        self.assertTrue(any("shares Fire Special coverage" in r for r in with_other["reasons"]))

        choice_setup = bi.evaluate_move(
            "Swords Dance", _mon("Garchomp", "Choice Scarf", "Rough Skin", ["Swords Dance", "Earthquake"]), ctx
        )
        self.assertTrue(any(w["code"] == "choice_setup_conflict" for w in choice_setup["warnings"]))
        self.assertTrue(any("blocked by Choice lock" in r for r in choice_setup["reasons"]))

        # PP is part of move evaluation: 5 PP nuke moves are flagged as limited.
        low_pp = bi.evaluate_move("Roar of Time", _mon("Dialga", "Choice Specs", "Pressure", ["Roar of Time"]), ctx)
        self.assertTrue(any("only 5 PP" in r for r in low_pp["reasons"]), low_pp["reasons"])

    def test_item_evaluation_and_best_item_selection(self):
        fi, ru = _fmt("gen9nationaldex")
        ctx = bi.derive_context([], "any")

        def ev(mon, item, fmt_info=fi, rules=ru, team=None):
            return bi.evaluate_item(mon, item, ctx, fmt_info, rules, team=team)

        band_phys = ev(_mon("Garchomp", "Choice Band", "Rough Skin", ["Earthquake", "Outrage", "Stone Edge", "Fire Fang"]), "Choice Band")
        self.assertTrue(any("1.5x Attack" in r for r in band_phys["reasons"]))
        band_spec = ev(_mon("Dragapult", "Choice Band", "Infiltrator", ["Draco Meteor", "Shadow Ball", "Fire Blast", "U-turn"]), "Choice Band")
        self.assertTrue(any(w["code"] == "choice_wrong_stat" for w in band_spec["warnings"]))
        scarf = ev(_mon("Dragapult", "Choice Scarf", "Infiltrator", ["Draco Meteor", "Shadow Ball", "U-turn", "Flamethrower"]), "Choice Scarf")
        self.assertTrue(any("1.5x Speed" in r for r in scarf["reasons"]))
        specs = ev(_mon("Dragapult", "Choice Specs", "Infiltrator", ["Draco Meteor", "Shadow Ball", "Fire Blast", "U-turn"]), "Choice Specs")
        self.assertTrue(any("1.5x Special Attack" in r for r in specs["reasons"]))

        orb = ev(_mon("Garchomp", "Life Orb", "Rough Skin", ["Earthquake"]), "Life Orb")
        self.assertTrue(any("1.3x damage" in r for r in orb["reasons"]))
        boots = ev(_mon("Charizard", "Heavy-Duty Boots", "Blaze", ["Flamethrower"]), "Heavy-Duty Boots")
        self.assertTrue(any("ignores Stealth Rock" in r for r in boots["reasons"]))
        lefties = ev(_mon("Blissey", "Leftovers", "Natural Cure", ["Soft-Boiled"]), "Leftovers")
        self.assertTrue(any("passive 1/16 HP recovery" in r for r in lefties["reasons"]))

        av = ev(_mon("Garchomp", "Assault Vest", "Rough Skin", ["Earthquake", "Swords Dance"]), "Assault Vest")
        self.assertTrue(any(w["code"] == "assault_vest_status_conflict" for w in av["warnings"]))
        sludge = ev(_mon("Garchomp", "Black Sludge", "Rough Skin", ["Earthquake"]), "Black Sludge")
        self.assertTrue(any(w["code"] == "black_sludge_non_poison" for w in sludge["warnings"]))
        dice = ev(_mon("Garchomp", "Loaded Dice", "Rough Skin", ["Earthquake"]), "Loaded Dice")
        self.assertTrue(any(w["code"] == "loaded_dice_no_synergy" for w in dice["warnings"]))
        booster_bad = ev(_mon("Garchomp", "Booster Energy", "Rough Skin", ["Earthquake"]), "Booster Energy")
        self.assertTrue(any(w["code"] == "booster_energy_no_synergy" for w in booster_bad["warnings"]))
        sash = ev(_mon("Garchomp", "Focus Sash", "Rough Skin", ["Earthquake"]), "Focus Sash")
        self.assertTrue(any("survives one lethal hit" in r for r in sash["reasons"]))

        # pick_best_item respects item clause and blocks extra Mega/Z when requested
        mon = _mon("Garchomp", "", "Rough Skin", ["Earthquake", "Outrage", "Swords Dance", "Stone Edge"])
        rec = {"items": {"Life Orb": 0.6, "Choice Band": 0.4}}
        pick, reason, evd = bi.pick_best_item(
            mon, rec, ctx, {"allowItems": True, "itemClause": True}, {"allowMega": False, "allowZ": False},
            used_items=["Life Orb"],
        )
        self.assertEqual(pick, "Choice Band")
        self.assertTrue(reason)
        self.assertIn("score", evd)

        rec_mega = {"items": {"Tyranitarite": 0.9, "Leftovers": 0.5}}
        pick2, _, _ = bi.pick_best_item(
            mon, rec_mega, ctx, {"allowItems": True}, {"allowMega": True, "allowZ": True}, block_mega=True, block_z=True
        )
        self.assertEqual(pick2, "Leftovers")
        rec_z = {"items": {"Ghostium Z": 0.9, "Life Orb": 0.4}}
        pick3, _, _ = bi.pick_best_item(
            mon, rec_z, ctx, {"allowItems": True}, {"allowMega": True, "allowZ": True}, block_mega=True, block_z=True
        )
        self.assertEqual(pick3, "Life Orb")

    def test_all_16_roles_and_multirole_taxonomy(self):
        taxonomy = {
            "Physical Sweeper", "Special Sweeper", "Wallbreaker", "Setup Sweeper",
            "Defensive Wall", "Special Wall", "Hazard Setter", "Hazard Remover",
            "Pivot", "Revenge Killer", "Speed Control", "Weather Setter",
            "Weather Abuser", "Support", "Stallbreaker", "Cleaner",
        }
        fixtures = {
            "Physical Sweeper": _mon("Garchomp", "Choice Scarf", "Rough Skin", ["Earthquake", "Outrage", "Stone Edge", "Fire Fang"]),
            "Special Sweeper": _mon("Dragapult", "Choice Specs", "Infiltrator", ["Draco Meteor", "Shadow Ball", "Fire Blast", "U-turn"]),
            "Wallbreaker": _mon("Garchomp", "Choice Band", "Rough Skin", ["Earthquake", "Outrage", "Stone Edge", "Fire Fang"]),
            "Setup Sweeper": _mon("Garchomp", "Life Orb", "Rough Skin", ["Swords Dance", "Earthquake", "Outrage", "Stone Edge"]),
            "Defensive Wall": _mon("Skarmory", "Rocky Helmet", "Sturdy", ["Stealth Rock", "Roost", "Whirlwind", "Body Press"]),
            "Special Wall": _mon("Blissey", "Leftovers", "Natural Cure", ["Soft-Boiled", "Seismic Toss", "Toxic", "Stealth Rock"]),
            "Hazard Setter": _mon("Garchomp", "Life Orb", "Rough Skin", ["Stealth Rock", "Earthquake", "Outrage", "Stone Edge"]),
            "Hazard Remover": _mon("Great Tusk", "Heavy-Duty Boots", "Protosynthesis", ["Rapid Spin", "Headlong Rush", "Close Combat", "Ice Spinner"]),
            "Pivot": _mon("Zapdos", "Heavy-Duty Boots", "Static", ["Volt Switch", "Hurricane", "Roost", "Thunder Wave"]),
            "Revenge Killer": _mon("Dragapult", "Choice Scarf", "Infiltrator", ["Draco Meteor", "Shadow Ball", "U-turn", "Flamethrower"]),
            "Speed Control": _mon("Whimsicott", "Leftovers", "Prankster", ["Tailwind", "Moonblast", "Encore", "U-turn"]),
            "Weather Setter": _mon("Pelipper", "Damp Rock", "Drizzle", ["Scald", "Hurricane", "Roost", "U-turn"]),
            "Weather Abuser": _mon("Swampert", "Life Orb", "Swift Swim", ["Waterfall", "Earthquake", "Ice Punch", "Liquidation"]),
            "Support": _mon("Incineroar", "Sitrus Berry", "Intimidate", ["Fake Out", "Parting Shot", "Flare Blitz", "Knock Off"]),
            "Stallbreaker": _mon("Gliscor", "Toxic Orb", "Poison Heal", ["Taunt", "Knock Off", "Earthquake", "Protect"]),
            "Cleaner": _mon("Scizor", "Choice Band", "Technician", ["Bullet Punch", "U-turn", "Knock Off", "Close Combat"]),
        }
        self.assertEqual(len(taxonomy), 16)
        for expected, mon in fixtures.items():
            roles = bi.infer_roles(mon)
            self.assertIn(expected, roles, f"{expected} not inferred for {mon['species']}: {roles}")
            self.assertTrue(set(roles) <= taxonomy | {"Terrain Setter", "Doubles Support", "Spread Attacker", "Flex Threat"})
            self.assertTrue(any(r in taxonomy for r in roles))

        multi = bi.infer_roles(fixtures["Setup Sweeper"])
        self.assertGreater(len(multi), 1)
        self.assertIn("Physical Sweeper", multi)
        # All-out attackers must not be mislabeled as walls
        scarf_chomp = bi.infer_roles(fixtures["Physical Sweeper"])
        self.assertNotIn("Defensive Wall", scarf_chomp)
        self.assertNotIn("Special Wall", scarf_chomp)


class TestMegaZLegalityAndScoring(unittest.TestCase):
    def test_mega_evolution_effective_stats_types_and_abilities(self):
        fi, ru = _fmt("gen9nationaldex")

        zard_y = bi.effective_mon(_mon("Charizard", "Charizardite Y", "Blaze", ["Flamethrower", "Hurricane", "Roost", "Solar Beam"]))
        self.assertTrue(zard_y["is_mega"])
        self.assertEqual(zard_y["mega_forme"], "Charizard-Mega-Y")
        self.assertEqual(zard_y["mega_stone"], "Charizardite Y")
        self.assertEqual(zard_y["pre_mega_types"], ["Fire", "Flying"])
        self.assertEqual(zard_y["post_mega_types"], ["Fire", "Flying"])
        self.assertEqual(zard_y["pre_mega_stats"]["spa"], 109)
        self.assertEqual(zard_y["post_mega_stats"]["spa"], 159)
        self.assertEqual(zard_y["post_mega_stats"]["spe"], 100)
        self.assertEqual(zard_y["post_mega_ability"], "Drought")
        self.assertEqual(zard_y["pre_mega_ability"], "Blaze")
        self.assertGreater(zard_y["post_mega_stats"]["atk"], zard_y["pre_mega_stats"]["atk"])

        zard_x = bi.effective_mon(_mon("Charizard", "Charizardite X", "Blaze", ["Flare Blitz", "Dragon Claw"]))
        self.assertEqual(zard_x["post_mega_types"], ["Fire", "Dragon"])
        self.assertEqual(zard_x["post_mega_ability"], "Tough Claws")
        self.assertEqual(zard_x["post_mega_stats"]["atk"], 130)

        venusaur = bi.effective_mon(_mon("Venusaur", "Venusaurite", "Overgrow", ["Giga Drain", "Sludge Bomb"]))
        self.assertEqual(venusaur["post_mega_ability"], "Thick Fat")
        self.assertEqual(venusaur["post_mega_stats"]["def"], 123)
        self.assertEqual(venusaur["post_mega_stats"]["spd"], 120)

        # Native Mega forme + matching stone is recognised too
        native = bi.effective_mon(_mon("Gengar-Mega", "Gengarite", "Shadow Tag", ["Shadow Ball"]))
        self.assertTrue(native["is_mega"])
        self.assertEqual(native["post_mega_ability"], "Shadow Tag")

        # Evaluate the Mega item correctly in a Mega-enabled format
        ev = bi.evaluate_item(
            _mon("Charizard", "Charizardite Y", "Blaze", ["Flamethrower", "Hurricane", "Roost", "Solar Beam"]),
            "Charizardite Y", None, fi, ru,
        )
        self.assertTrue(ev.get("is_mega"))
        self.assertGreaterEqual(ev["score"], 85)
        self.assertFalse(any(w["severity"] in ("error", "critical") for w in ev["warnings"]))
        self.assertTrue(any("Charizard-Mega-Y" in r for r in ev["reasons"]))
        self.assertIn("Drought", ev["reasons"][0])

    def test_every_showdown_mega_stone_mapping_and_future_block(self):
        data = bi._load_data()
        fi, ru = _fmt("gen9nationaldex")
        ou_fi, ou_ru = _fmt("gen9ou")
        self.assertGreaterEqual(len(data["mega_stones"]), 90)
        future_count = 0
        legal_count = 0
        for stone, info in data["mega_stones"].items():
            forme = info["forme"]
            base = info["base"]
            self.assertEqual(bi.mega_stone_for_forme(forme), stone)
            self.assertEqual(bi.base_species_name(forme), base)
            self.assertIn(forme, bi.mega_stone_for_forme_map(base))
            base_sp = bi.get_species(base) or {}
            abilities = list((base_sp.get("abilities") or {}).values()) or ["Pressure"]
            mon = _mon(base, stone, abilities[0], ["Protect", "Return", "Earthquake", "Substitute"])
            score, issues = bi.check_format_legality([mon], fi, ru)
            codes = {w["code"] for w in issues if w["severity"] in ("warning", "error", "critical")}
            forme_data = bi.get_species(forme) or {}
            if forme_data.get("isNonstandard") == "Future":
                future_count += 1
                self.assertIn("mega_future_unobtainable", codes, f"Future Mega {forme} not flagged")
                self.assertLess(score, 100)
                ev = bi.evaluate_item(mon, stone, None, fi, ru)
                self.assertTrue(any(w["code"] == "mega_future_unobtainable" for w in ev["warnings"]))
            else:
                legal_count += 1
                self.assertEqual(score, 100.0, f"Legal Mega {forme} with {stone} flagged: {issues}")
                self.assertEqual(codes, set(), f"Unexpected issue for {forme}: {issues}")
                # Mega is disallowed in standard Gen 9 OU
                score_ou, issues_ou = bi.check_format_legality([mon], ou_fi, ou_ru)
                self.assertEqual(score_ou, 0.0)
                self.assertTrue(any(w["code"] == "mega_disallowed" and w["severity"] == "critical" for w in issues_ou))
        self.assertGreater(future_count, 0)
        self.assertGreater(legal_count, 30)
        # No invented Mega Stones
        self.assertIsNone(bi.mega_stone_info("Fakeiumite"))
        self.assertIsNone(bi.mega_stone_for_forme("Charizard-Mega-Z"))

    def test_mega_conflict_detection_and_legality_caps(self):
        fi, ru = _fmt("gen9nationaldex")
        ou_fi, ou_ru = _fmt("gen9ou")

        base_team = _legal_natdex_team()
        score, issues = bi.check_format_legality(base_team, fi, ru)
        self.assertEqual(score, 100.0, issues)
        self.assertEqual(issues, [])

        # Wrong Mega Stone on a species with Mega Evolutions
        wrong = [dict(m) for m in base_team]
        wrong[0]["item"] = "Venusaurite"
        score_w, issues_w = bi.check_format_legality(wrong, fi, ru)
        self.assertEqual(score_w, 0.0)
        w_msg = next(w for w in issues_w if w["code"] == "wrong_mega_stone")
        self.assertEqual(w_msg["severity"], "critical")
        self.assertIn("Charizard", w_msg["message"])
        self.assertIn("Venusaurite", w_msg["message"])
        self.assertIn("Charizardite Y", w_msg["recommendation"])

        # Wrong stone on a species with no Mega Evolution
        no_mega = _mon("Gholdengo", "Venusaurite", "Good as Gold", ["Make It Rain", "Shadow Ball", "Trick", "Focus Blast"])
        sc_nm, issues_nm = bi.check_format_legality([no_mega], fi, ru)
        self.assertEqual(sc_nm, 0.0)
        nm = next(w for w in issues_nm if w["code"] == "wrong_mega_stone")
        self.assertIn("has no Mega Evolution", nm["recommendation"])

        # Native Mega forme without its stone
        mega_no_stone = _mon("Charizard-Mega-Y", "Leftovers", "Drought", ["Flamethrower", "Hurricane", "Roost", "Solar Beam"])
        sc_ms, issues_ms = bi.check_format_legality([mega_no_stone], fi, ru)
        self.assertTrue(any(w["code"] == "mega_forme_missing_stone" for w in issues_ms))

        # Multiple Mega users on one team
        multi = [dict(m) for m in base_team]
        multi[1]["item"] = "Garchompite"
        sc_m, issues_m = bi.check_format_legality(multi, fi, ru)
        self.assertTrue(any(w["code"] == "multiple_mega_users" and w["severity"] == "error" for w in issues_m))
        self.assertGreater(sc_m, 0.0)
        intel = bi.score_team_intelligence(multi, fmt_info=fi, rules=ru, playstyle="any")
        self.assertLessEqual(intel["combined"]["score"], 42)
        self.assertEqual(intel["criteria"]["mega_strategy"]["score"], 10.0)
        self.assertTrue(intel["hard_penalties"])

        # Mega disallowed in OU: critical and capped
        ou_team = [dict(m) for m in base_team]
        intel_ou = bi.score_team_intelligence(ou_team, fmt_info=ou_fi, rules=ou_ru, playstyle="any")
        self.assertEqual(intel_ou["criteria"]["format_legality"]["score"], 0.0)
        self.assertLessEqual(intel_ou["combined"]["score"], 42)
        self.assertTrue(any(w["code"] == "mega_disallowed" for w in intel_ou["quality_warnings"]))
        self.assertEqual(intel_ou["criteria"]["mega_strategy"]["score"], 0.0)

    def test_z_move_calculation_compatibility_and_restrictions(self):
        fi, ru = _fmt("gen9nationaldex")
        ou_fi, ou_ru = _fmt("gen9ou")

        # Base-move -> Z-move power conversion thresholds from Showdown mechanics
        expectations = {40: 100, 55: 100, 56: 120, 60: 120, 65: 120, 70: 140, 80: 160, 90: 175, 100: 180, 110: 185, 120: 190, 130: 195, 140: 200}
        for bp, expected in expectations.items():
            self.assertEqual(bi.compute_z_power({"category": "Physical", "basePower": bp}), expected)
        self.assertEqual(bi.compute_z_power({"category": "Status", "basePower": 0}), 0)

        # Generic type crystal
        dragapult = _mon("Dragapult", "Ghostium Z", "Infiltrator", ["Draco Meteor", "Shadow Ball", "Flamethrower", "U-turn"])
        zi = bi.z_move_for_mon(dragapult)
        self.assertTrue(zi["is_z"] and zi["valid"])
        self.assertEqual(zi["crystal_type"], "Ghost")
        self.assertEqual(zi["z_move"], "Never-Ending Nightmare")
        self.assertEqual(zi["base_move"], "Shadow Ball")
        self.assertEqual(zi["power"], 160)
        self.assertEqual(zi["type"], "Ghost")
        self.assertFalse(zi["species_specific"])
        self.assertIn("Shadow Ball", zi["purpose"])
        self.assertIn("Single use per battle", zi["limitations"])

        # Generic crystal with no matching move is incompatible (not invented)
        no_match = _mon("Dragapult", "Normalium Z", "Infiltrator", ["Draco Meteor", "Shadow Ball", "Flamethrower", "U-turn"])
        z_bad = bi.z_move_for_mon(no_match)
        self.assertTrue(z_bad["is_z"])
        self.assertFalse(z_bad["valid"])
        self.assertIn("no matching Normal move", z_bad["warning"])
        ev_bad = bi.evaluate_item(no_match, "Normalium Z", None, fi, ru)
        self.assertTrue(any(w["code"] == "z_crystal_incompatible" and w["severity"] == "error" for w in ev_bad["warnings"]))

        # Species-specific crystals
        kommo = _mon("Kommo-o", "Kommonium Z", "Bulletproof", ["Clanging Scales", "Close Combat", "Poison Jab", "Dragon Dance"])
        zk = bi.z_move_for_mon(kommo)
        self.assertTrue(zk["valid"] and zk["species_specific"])
        self.assertEqual(zk["z_move"], "Clangorous Soulblaze")
        self.assertEqual(zk["base_move"], "Clanging Scales")
        self.assertEqual(zk["power"], 185)

        wrong_user = _mon("Pikachu", "Kommonium Z", "Static", ["Clanging Scales"])
        self.assertFalse(bi.z_move_for_mon(wrong_user)["valid"])
        self.assertIn("cannot use Kommonium Z", bi.z_move_for_mon(wrong_user)["warning"])

        missing_move = _mon("Kommo-o", "Kommonium Z", "Bulletproof", ["Close Combat", "Poison Jab", "Dragon Dance", "Protect"])
        self.assertFalse(bi.z_move_for_mon(missing_move)["valid"])
        self.assertIn("requires Clanging Scales", bi.z_move_for_mon(missing_move)["warning"])

        snorlax = _mon("Snorlax", "Snorlium Z", "Thick Fat", ["Giga Impact", "Body Slam", "Crunch", "Rest"])
        zs = bi.z_move_for_mon(snorlax)
        self.assertTrue(zs["valid"] and zs["species_specific"])
        self.assertEqual(zs["z_move"], "Pulverizing Pancake")
        self.assertEqual(zs["base_move"], "Giga Impact")

        # Status Z-move effect
        mew = _mon("Mew", "Normalium Z", "Synchronize", ["Swords Dance", "Roost", "Taunt", "Stealth Rock"])
        zstat = bi.z_move_for_mon(mew)
        self.assertTrue(zstat["valid"])
        self.assertEqual(zstat["category"], "Status")
        self.assertEqual(zstat["power"], 0)
        self.assertTrue(any("negative stat changes" in e for e in zstat["effects"]), zstat["effects"])
        self.assertIn("Breakneck Blitz", zstat["purpose"])
        self.assertIn("Swords Dance", zstat["purpose"])

        # Valid Z in NatDex, disallowed in OU
        z_team = [dict(m) for m in _legal_natdex_team()]
        z_team[1]["item"] = "Dragonium Z"
        z_team[1]["moves"] = ["Outrage", "Earthquake", "Swords Dance", "Stone Edge"]
        sc_z, issues_z = bi.check_format_legality(z_team, fi, ru)
        self.assertEqual(sc_z, 100.0, issues_z)
        intel_z = bi.score_team_intelligence(z_team, fmt_info=fi, rules=ru, playstyle="any")
        self.assertGreaterEqual(intel_z["criteria"]["z_strategy"]["score"], 70)
        self.assertIn("Devastating Drake", intel_z["criteria"]["z_strategy"]["reason"])

        sc_ou, issues_ou = bi.check_format_legality(z_team, ou_fi, ou_ru)
        self.assertEqual(sc_ou, 0.0)
        self.assertTrue(any(w["code"] == "z_disallowed" and w["severity"] == "critical" for w in issues_ou))
        intel_ou = bi.score_team_intelligence(z_team, fmt_info=ou_fi, rules=ou_ru, playstyle="any")
        self.assertEqual(intel_ou["criteria"]["z_strategy"]["score"], 0.0)
        self.assertLessEqual(intel_ou["combined"]["score"], 42)

        # Wrong-user crystal flagged as incompatible even in NatDex
        wrong_z_team = [dict(m) for m in _legal_natdex_team()]
        wrong_z_team[1]["item"] = "Kommonium Z"
        wrong_z_team[1]["moves"] = ["Outrage", "Earthquake", "Swords Dance", "Stone Edge"]
        sc_bad, issues_bad = bi.check_format_legality(wrong_z_team, fi, ru)
        self.assertTrue(any(w["code"] == "z_crystal_incompatible" for w in issues_bad))
        intel_bad = bi.score_team_intelligence(wrong_z_team, fmt_info=fi, rules=ru, playstyle="any")
        self.assertEqual(intel_bad["criteria"]["z_strategy"]["score"], 8.0)
        self.assertLessEqual(intel_bad["combined"]["score"], 42)

        # No invented crystals / Z moves
        self.assertFalse(bi.is_z_crystal("Fakeium Z"))
        self.assertEqual(len(bi.Z_MOVE_NAMES), 18)
        for move_name in ("Breakneck Blitz", "Hydro Vortex", "Devastating Drake", "Twinkle Tackle"):
            self.assertIsNotNone(bi.get_move(move_name), f"Missing Showdown Z-Move {move_name}")

    def test_centralized_format_registry_and_real_showdown_validation(self):
        coverage = {
            "gen9ou": {"gameType": "singles", "allowMega": False, "allowZ": False, "allowTera": True},
            "gen9uu": {"gameType": "singles"},
            "gen9ubers": {"gameType": "singles"},
            "gen9nationaldex": {"gameType": "singles", "allowMega": True, "allowZ": True, "allowTera": False},
            "gen9doublesou": {"gameType": "doubles", "allowMega": False, "allowZ": False},
            "gen9lc": {"gameType": "singles", "allowMega": False, "allowZ": False, "defaultLevel": 5},
            "gen9monotype": {"gameType": "singles"},
            "gen9vgc2025regi": {"gameType": "doubles", "allowMega": False, "allowZ": False, "defaultLevel": 50},
            "gen9championsou": {"gameType": "singles"},
            "gen9randombattle": {"isRandom": True},
        }
        for fmt_id, expected in coverage.items():
            info = get_format(fmt_id)
            self.assertIsNotNone(info, f"Format {fmt_id} missing from registry")
            for key, value in expected.items():
                self.assertEqual(info.get(key), value, f"{fmt_id}.{key}")
        self.assertEqual(_fmt("gen9ou")[1].get("itemClause"), False)
        self.assertEqual(_fmt("gen9vgc2025regi")[1].get("itemClause"), True)
        self.assertEqual(_fmt("gen9lc")[0].get("defaultLevel"), 5)

        # The real Showdown TeamValidator accepts the hand-built NatDex Mega team
        team = _legal_natdex_team()
        res = validate_team(normalize_team(team), "gen9nationaldex")
        self.assertTrue(res.get("valid"), res)
        self.assertEqual(res.get("problems"), [])

        # Showdown rejects the same Mega set in Gen 9 OU
        res_ou = validate_team(normalize_team(team), "gen9ou")
        self.assertFalse(res_ou.get("valid"))
        self.assertTrue(res_ou.get("problems"))

        # Documented Showdown validator gap: it does NOT reject wrong Z crystals or
        # two Mega Stones, while our intelligence layer enforces both rules.
        gap_team = [dict(m) for m in team]
        gap_team[1]["item"] = "Ghostium Z"
        self.assertTrue(validate_team(normalize_team(gap_team), "gen9nationaldex").get("valid"))
        fi, ru = _fmt("gen9nationaldex")
        sc_gap, issues_gap = bi.check_format_legality(gap_team, fi, ru)
        self.assertTrue(any(w["code"] == "z_crystal_incompatible" for w in issues_gap))
        self.assertLess(sc_gap, 100)

        gap_mega = [dict(m) for m in team]
        gap_mega[2]["item"] = "Gengarite"
        sc_gm, issues_gm = bi.check_format_legality(gap_mega, fi, ru)
        self.assertTrue(any(w["code"] == "multiple_mega_users" for w in issues_gm))

        # Validator problems must be critical and cap scores (never falsely legal)
        score, issues = bi.check_format_legality(team, fi, ru, validator_problems=["Illegal test problem from Showdown"])
        self.assertEqual(score, 0.0)
        self.assertTrue(any(w["code"] == "showdown_validator" and w["severity"] == "critical" for w in issues))
        intel = bi.score_team_intelligence(team, fmt_info=fi, rules=ru, validator_problems=["Illegal test problem from Showdown"])
        self.assertEqual(intel["criteria"]["format_legality"]["score"], 0.0)
        self.assertLessEqual(intel["combined"]["score"], 42)
        self.assertTrue(any(p.get("code") == "legality_cap" for p in intel["hard_penalties"]))

        # Clause checks: species / item / team size / itemless generation
        dup_species = [dict(m) for m in team]
        dup_species[1] = _mon("Charizard", "Life Orb", "Blaze", ["Flamethrower", "Hurricane", "Roost", "Solar Beam"])
        _, issues_sp = bi.check_format_legality(dup_species, fi, ru)
        self.assertTrue(any(w["code"] == "species_clause" for w in issues_sp))

        vgc_fi, vgc_ru = _fmt("gen9vgc2025regi")
        dup_items = [_mon(sp, "Leftovers", ab, ["Protect"]) for sp, ab in (
            ("Incineroar", "Intimidate"), ("Rillaboom", "Grassy Surge"), ("Amoonguss", "Regenerator"),
            ("Urshifu-Rapid-Strike", "Unseen Fist"), ("Flutter Mane", "Protosynthesis"), ("Tornadus", "Prankster"),
        )]
        _, issues_item = bi.check_format_legality(dup_items, vgc_fi, vgc_ru)
        self.assertTrue(any(w["code"] == "item_clause" for w in issues_item))

        gen1_fi, gen1_ru = _fmt("gen1ou")
        if gen1_fi:
            _, issues_no_items = bi.check_format_legality(
                [_mon("Tauros", "Leftovers", "", ["Body Slam", "Hyper Beam", "Blizzard", "Earthquake"])], gen1_fi, gen1_ru
            )
            self.assertTrue(any(w["code"] in ("items_unavailable", "showdown_validator") for w in issues_no_items))

    def test_fourteen_criteria_weights_and_scoring_transparency(self):
        self.assertEqual(len(bi.WEIGHTS), 14)
        self.assertEqual(sum(bi.WEIGHTS.values()), 100)
        self.assertEqual(set(bi.CRITERIA_LABELS), set(bi.WEIGHTS))
        fi, ru = _fmt("gen9nationaldex")
        team = _legal_natdex_team()
        intel = bi.score_team_intelligence(team, fmt_info=fi, rules=ru, playstyle="any")
        criteria = intel["criteria"]
        self.assertEqual(set(criteria), set(bi.WEIGHTS))
        for key, weight in bi.WEIGHTS.items():
            c = criteria[key]
            self.assertEqual(c["weight"], weight)
            self.assertTrue(c["label"])
            self.assertTrue(c["reason"])
            self.assertGreaterEqual(c["score"], 0)
            self.assertLessEqual(c["score"], 100)
            self.assertAlmostEqual(c["weighted"], round(c["score"] * weight / 100.0, 2), places=2)

        weighted = round(sum(c["score"] * c["weight"] / 100.0 for c in criteria.values()))
        self.assertEqual(intel["combined"]["score"], weighted)
        self.assertEqual(intel["criteria"]["format_legality"]["score"], 100.0)
        self.assertFalse(intel["hard_penalties"])
        self.assertIn("quality_warnings", intel)
        self.assertIn("context", intel)

        # Illegal team: legality criterion zero, hard penalty, score capped far below legal score
        illegal = [dict(m) for m in team]
        illegal[0]["item"] = "Venusaurite"
        bad = bi.score_team_intelligence(illegal, fmt_info=fi, rules=ru, playstyle="any")
        self.assertEqual(bad["criteria"]["format_legality"]["score"], 0.0)
        self.assertLessEqual(bad["combined"]["score"], 42)
        self.assertLess(bad["combined"]["score"], intel["combined"]["score"])
        self.assertTrue(bad["hard_penalties"])
        self.assertTrue(any(p["code"] == "legality_cap" for p in bad["hard_penalties"]))

    def test_quality_checker_actionable_warnings(self):
        fi, ru = _fmt("gen9ou")
        sun_team = [
            _mon("Torkoal", "Heat Rock", "Drought", ["Lava Plume", "Stealth Rock", "Rapid Spin", "Body Press"]),
            _mon("Tornadus-Therian", "Life Orb", "Regenerator", ["Hurricane", "Heat Wave", "Knock Off", "U-turn"]),
            _mon("Garchomp", "Life Orb", "Rough Skin", ["Flamethrower", "Fire Blast", "Earthquake", "Outrage"]),
            _mon("Gholdengo", "Choice Specs", "Good as Gold", ["Make It Rain", "Shadow Ball", "Trick", "Focus Blast"]),
            _mon("Great Tusk", "Heavy-Duty Boots", "Protosynthesis", ["Headlong Rush", "Close Combat", "Ice Spinner", "Stone Edge"]),
            _mon("Dragonite", "Choice Band", "Multiscale", ["Outrage", "Extreme Speed", "Fire Punch", "Earthquake"]),
        ]
        warnings = bi.check_team_quality(sun_team, fmt_info=fi, rules=ru, playstyle="any")
        self.assertTrue(warnings)
        for w in warnings:
            self.assertIn("code", w)
            self.assertIn(w["severity"], ("warning", "error", "critical"))
            self.assertTrue(w["message"].startswith(("WARNING:", "ERROR:", "CRITICAL:")))
            self.assertTrue(w["recommendation"].startswith("Recommendation:"), w)
            self.assertIn("Recommendation:", w["text"])

        hurr = next(w for w in warnings if w["message"] == "WARNING: Hurricane has reduced accuracy in Sun.")
        self.assertEqual(hurr["code"], "weather_accuracy_hurricane_sun")
        self.assertIn("Air Slash", hurr["recommendation"])
        self.assertTrue(any(w["code"] == "redundant_moves" and "redundant Fire attacks" in w["message"] for w in warnings))
        # Torkoal has Rapid Spin, Great Tusk deliberately has no removal; Stealth Rock present
        self.assertFalse(any(w["code"] == "missing_hazards" for w in warnings))

        # Missing hazards / removal / speed control / win condition on a passive 6-mon squad
        passive = [
            _mon("Garchomp", "Life Orb", "Rough Skin", ["Earthquake", "Dragon Claw", "Stone Edge", "Fire Fang"]),
            _mon("Gholdengo", "Leftovers", "Good as Gold", ["Make It Rain", "Shadow Ball", "Focus Blast", "Thunderbolt"]),
            _mon("Pelipper", "Damp Rock", "Drizzle", ["Scald", "Hurricane", "Ice Beam", "Roost"]),
            _mon("Toxapex", "Black Sludge", "Regenerator", ["Scald", "Toxic", "Recover", "Haze"]),
            _mon("Garchomp", "Rocky Helmet", "Rough Skin", ["Earthquake", "Outrage", "Stone Edge", "Iron Head"]),
            _mon("Blissey", "Leftovers", "Natural Cure", ["Soft-Boiled", "Seismic Toss", "Heal Bell", "Toxic"]),
        ]
        # Avoid species dup by swapping second Garchomp to another species
        passive[4] = _mon("Hippowdon", "Leftovers", "Sand Stream", ["Earthquake", "Slack Off", "Toxic", "Whirlwind"])
        w_passive = bi.check_team_quality(passive, fmt_info=fi, rules=ru, playstyle="any")
        codes = {w["code"] for w in w_passive}
        self.assertIn("missing_hazards", codes)
        self.assertIn("missing_hazard_removal", codes)
        self.assertIn("missing_speed_control", codes)
        self.assertIn("missing_win_condition", codes)
        for w in w_passive:
            self.assertTrue(w["recommendation"].startswith("Recommendation:"))

        # Wrong Mega Stone warning in Mega-enabled format
        nd_fi, nd_ru = _fmt("gen9nationaldex")
        wrong_mega = [dict(m) for m in _legal_natdex_team()]
        wrong_mega[0]["item"] = "Venusaurite"
        w_mega = bi.check_team_quality(wrong_mega, fmt_info=nd_fi, rules=nd_ru)
        wm = next(w for w in w_mega if w["code"] == "wrong_mega_stone")
        self.assertEqual(wm["severity"], "critical")
        self.assertIn("Wrong Mega Stone", wm["message"])
        self.assertIn("Charizardite Y", wm["recommendation"])

        # Weather and terrain conflicts
        conflict_team = [
            _mon("Pelipper", "Damp Rock", "Drizzle", ["Scald", "Hurricane", "Roost", "U-turn"]),
            _mon("Torkoal", "Heat Rock", "Drought", ["Lava Plume", "Stealth Rock", "Rapid Spin", "Body Press"]),
            _mon("Rillaboom", "Terrain Extender", "Grassy Surge", ["Grassy Glide", "Wood Hammer", "U-turn", "Knock Off"]),
            _mon("Indeedee", "Terrain Extender", "Psychic Surge", ["Psychic", "Hyper Voice", "Trick", "Healing Wish"]),
        ]
        w_conf = bi.check_team_quality(conflict_team, fmt_info=fi, rules=ru, playstyle="rain")
        c_codes = {w["code"] for w in w_conf}
        self.assertIn("weather_setter_conflict", c_codes)
        self.assertIn("terrain_setter_conflict", c_codes)

        # Unchecked meta threat warning: pure Psychic team with only Normal status/attacks
        # resists neither Gholdengo's Steel STAB nor Ghost STAB and cannot hit it super-effectively.
        weak_team = [
            _mon(sp, "Leftovers", ab, ["Splash", "Tackle", "Growl", "Tail Whip"])
            for sp, ab in (
                ("Abra", "Synchronize"), ("Kadabra", "Synchronize"), ("Alakazam", "Synchronize"),
                ("Drowzee", "Insomnia"), ("Spoink", "Thick Fat"), ("Munna", "Synchronize"),
            )
        ]
        w_threat = bi.check_team_quality(weak_team, fmt_info=fi, rules=ru, playstyle="any", meta_threats=[{"species": "Gholdengo"}])
        self.assertTrue(any(w["code"] == "unchecked_meta_threats" for w in w_threat))

    def test_missing_weather_playstyle_warning_and_red_team_weather_score(self):
        fi, ru = _fmt("gen9ou")
        team_no_setter = [
            _mon("Garchomp", "Life Orb", "Rough Skin", ["Earthquake", "Outrage", "Swords Dance", "Stone Edge"]),
            _mon("Gholdengo", "Choice Specs", "Good as Gold", ["Make It Rain", "Shadow Ball", "Trick", "Focus Blast"]),
            _mon("Great Tusk", "Heavy-Duty Boots", "Protosynthesis", ["Headlong Rush", "Close Combat", "Rapid Spin", "Stealth Rock"]),
            _mon("Dragapult", "Choice Scarf", "Infiltrator", ["Draco Meteor", "Shadow Ball", "U-turn", "Flamethrower"]),
        ]
        w = bi.check_team_quality(team_no_setter, fmt_info=fi, rules=ru, playstyle="rain")
        self.assertTrue(any(x["code"] == "missing_weather_setter" and "Rain playstyle requested" in x["message"] for x in w))
        intel = bi.score_team_intelligence(team_no_setter, fmt_info=fi, rules=ru, playstyle="rain")
        self.assertLess(intel["criteria"]["weather"]["score"], 40)

        rain_team = [
            _mon("Pelipper", "Damp Rock", "Drizzle", ["Scald", "Hurricane", "Roost", "U-turn"]),
            _mon("Swampert", "Life Orb", "Swift Swim", ["Waterfall", "Earthquake", "Ice Punch", "Liquidation"]),
            _mon("Gholdengo", "Choice Specs", "Good as Gold", ["Make It Rain", "Shadow Ball", "Trick", "Focus Blast"]),
            _mon("Great Tusk", "Heavy-Duty Boots", "Protosynthesis", ["Headlong Rush", "Close Combat", "Rapid Spin", "Stealth Rock"]),
            _mon("Dragapult", "Choice Scarf", "Infiltrator", ["Draco Meteor", "Shadow Ball", "U-turn", "Flamethrower"]),
            _mon("Zapdos", "Heavy-Duty Boots", "Static", ["Hurricane", "Thunder", "Volt Switch", "Roost"]),
        ]
        rain_intel = bi.score_team_intelligence(rain_team, fmt_info=fi, rules=ru, playstyle="rain")
        self.assertGreater(rain_intel["criteria"]["weather"]["score"], intel["criteria"]["weather"]["score"])
        self.assertIn("Rain", rain_intel["criteria"]["weather"]["reason"])
        self.assertEqual(rain_intel["context"]["weather"], "rain")
        # Hurricane/Thunder in rain have no accuracy warning
        self.assertFalse(any(
            w["code"] in ("weather_accuracy_hurricane_sun", "weather_accuracy_thunder_sun")
            for w in rain_intel["quality_warnings"]
        ))


class TestTeamGenerationIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.live_ou = generate_live_teams("gen9ou", count=1, attempts=6, validate=True)
        cls.live_rain = generate_live_teams("gen9ou", playstyle="rain", count=1, attempts=6, validate=True)
        cls.live_natdex = generate_live_teams(
            "gen9nationaldex", seed_species=["Charizard"], count=1, attempts=6, validate=True
        )
        cls.multi_natdex = generate_multiformat_teams("gen9nationaldex", count=2, attempts=8, validate=True)

    def _assert_common_team(self, team, fmt_id):
        self.assertTrue(team["legality"].get("valid"), team.get("legality"))
        scores = team["scores"]
        self.assertGreater(scores["overall"], 0)
        self.assertIn("criteria", scores)
        self.assertEqual(set(scores["criteria"]), set(bi.WEIGHTS))
        for c in scores["criteria"].values():
            self.assertTrue(c["reason"])
            self.assertIn("weight", c)
        self.assertIn("quality_warnings", team)
        self.assertIsInstance(team["quality_warnings"], list)
        for w in team["quality_warnings"]:
            self.assertTrue(w["recommendation"].startswith("Recommendation:"))
            self.assertTrue(w["message"].startswith(("WARNING:", "ERROR:", "CRITICAL:")))
        self.assertEqual(len(team["pokemon"]), 6)
        species = [m["species"] for m in team["pokemon"]]
        self.assertEqual(len(set(species)), 6)
        for mon in team["pokemon"]:
            self.assertTrue(mon.get("sprite"))
            self.assertTrue(mon.get("types"))
            self.assertTrue(mon.get("baseStats"))
            self.assertTrue(mon.get("role"))
            self.assertTrue(mon.get("roles"))
            self.assertTrue(mon.get("ability_reason"))
            self.assertTrue(mon.get("item_reason"))
            self.assertTrue(mon.get("nature"))
            self.assertIn("evs", mon)
            self.assertIn("ivs", mon)
            lines = mon.get("explanation_lines") or []
            self.assertGreaterEqual(len(lines), 5, mon.get("species"))
            joined = " ".join(lines)
            self.assertIn("Purpose & Role:", joined)
            self.assertIn("Moveset:", joined)
            self.assertIn("Item Choice:", joined)
            self.assertIn("Ability & Spread:", joined)
            self.assertIn("Teammate Synergy:", joined)
            self.assertTrue(mon.get("move_reasons"))
            for mv in mon.get("moves") or []:
                self.assertIn(mv, mon["move_reasons"])
            self.assertIsInstance(mon.get("quality_warnings"), list)
        self.assertTrue(team.get("showdown_paste"))
        self.assertIn("Ability:", team["showdown_paste"])
        self.assertTrue(team.get("recommended_leads"))
        self.assertTrue(team.get("win_conditions"))
        self.assertIn("strategy", team)
        strategy = team["strategy"]
        self.assertTrue(strategy.get("game_plan"))
        self.assertIn("quality_warnings", strategy)
        self.assertIn("context", strategy)
        self.assertTrue(team.get("mechanics"))
        self.assertTrue(team.get("provenance"))
        self.assertIn(fmt_id, str(team.get("provenance", {}).get("format")))
        # Validate the generated roster again with the real TeamValidator
        normalized = normalize_team([
            dict(
                m,
                evs=m.get("evs") or {},
                ivs=m.get("ivs") or {},
                moves=list(m.get("moves") or []),
            )
            for m in team["pokemon"]
        ])
        val = validate_team(normalized, fmt_id)
        self.assertTrue(val.get("valid"), val)

    def test_live_ou_generation_rich_and_legal(self):
        self.assertEqual(len(self.live_ou.get("teams") or []), 1)
        team = self.live_ou["teams"][0]
        self._assert_common_team(team, "gen9ou")
        self.assertEqual(team.get("generator_engine"), "ou_live")
        self.assertIn("Smogon", str(team.get("provenance", {}).get("source")))
        self.assertIsInstance(team.get("weaknesses"), list)
        self.assertIsInstance(team.get("threats"), list)
        # No Mega stones/Z crystals in OU
        for mon in team["pokemon"]:
            self.assertFalse(bi.mega_stone_info(mon.get("item") or ""))
            self.assertFalse(bi.is_z_crystal(mon.get("item") or ""))

    def test_live_rain_generation_weather_plan(self):
        team = self.live_rain["teams"][0]
        self._assert_common_team(team, "gen9ou")
        ctx = team["strategy"]["context"]
        self.assertEqual(ctx.get("weather"), "rain")
        setters = [s["species"] for s in ctx.get("weather_setters") or [] if s.get("weather") == "rain"]
        self.assertTrue(setters)
        self.assertTrue(team["strategy"].get("weather_plan"))
        self.assertIn("Rain", team["strategy"]["weather_plan"])
        self.assertFalse(any(w["code"] == "weather_setter_conflict" for w in team["quality_warnings"]))
        # At least one rain beneficiary should be present on a rain team
        all_roles = [r for m in team["pokemon"] for r in m.get("roles") or []]
        self.assertTrue(any(r in ("Weather Setter", "Weather Abuser") for r in all_roles))

    def test_live_natdex_mega_and_z_move_intelligence(self):
        team = self.live_natdex["teams"][0]
        self._assert_common_team(team, "gen9nationaldex")
        mons = team["pokemon"]
        megas = [m for m in mons if m.get("is_mega") or bi.mega_stone_info(m.get("item") or "")]
        z_users = [m for m in mons if bi.is_z_crystal(m.get("item") or "")]
        self.assertLessEqual(len(megas), 1)
        self.assertLessEqual(len(z_users), 1)
        self.assertGreaterEqual(len(megas), 1, "Seeded Charizard NatDex team should use a Mega")
        mega = megas[0]
        self.assertEqual(mega["species"], "Charizard")
        self.assertEqual(mega["item"], "Charizardite Y")
        self.assertEqual(mega["mega_forme"], "Charizard-Mega-Y")
        self.assertTrue(mega.get("pre_mega_stats"))
        self.assertTrue(mega.get("post_mega_stats"))
        self.assertTrue(mega.get("pre_mega_ability"))
        self.assertEqual(mega.get("post_mega_ability"), "Drought")
        self.assertNotEqual(mega["pre_mega_stats"], mega["post_mega_stats"])
        mega_join = " ".join(mega["explanation_lines"])
        self.assertIn("Mega Evolution:", mega_join)
        self.assertIn("Charizardite Y", mega_join)
        self.assertIn("Drought", mega_join)
        self.assertIn("limitation", mega_join.lower())
        self.assertIn("mega_plan", team["strategy"])
        self.assertIn("Charizardite Y", team["strategy"]["mega_plan"])

        if z_users:
            zmon = z_users[0]
            zm = zmon.get("z_move") or {}
            self.assertTrue(zm.get("valid"), zm)
            self.assertTrue(zm.get("z_move"))
            self.assertTrue(zm.get("base_move"))
            self.assertGreater(zm.get("power", 0), 0)
            self.assertTrue(zm.get("purpose"))
            self.assertTrue(zm.get("limitations"))
            z_join = " ".join(zmon["explanation_lines"])
            self.assertIn("Z-Move:", z_join)
            self.assertIn(zm["z_move"], z_join)
            self.assertIn("single use", zm["limitations"].lower())
            self.assertIn("z_move_plan", team["strategy"])
            self.assertIn(zm["z_move"], team["strategy"]["z_move_plan"])
        if ctx_terrain := team["strategy"]["context"].get("terrain"):
            self.assertTrue(team["strategy"].get("terrain_plan"))
            self.assertIn(str(ctx_terrain).title(), team["strategy"]["terrain_plan"])
        if team["strategy"]["context"].get("weather"):
            self.assertTrue(team["strategy"].get("weather_plan"))
        # NatDex must not include Tera types
        for mon in mons:
            self.assertEqual(mon.get("teraType", ""), "")
        # Team strictly contains legal one-Mega configuration
        self.assertEqual(
            len({bi.mega_stone_info(m.get("item") or "")["base"] for m in megas if bi.mega_stone_info(m.get("item") or "")}),
            len(megas),
        )

    def test_multiformat_natdex_generation_uses_mega_and_z_legally(self):
        teams = self.multi_natdex.get("teams") or []
        self.assertGreaterEqual(len(teams), 1)
        saw_mega = False
        saw_z = False
        for team in teams:
            self._assert_common_team(team, "gen9nationaldex")
            mons = team["pokemon"]
            megas = [m for m in mons if m.get("is_mega") or bi.mega_stone_info(m.get("item") or "")]
            z_users = [m for m in mons if bi.is_z_crystal(m.get("item") or "")]
            self.assertLessEqual(len(megas), 1)
            self.assertLessEqual(len(z_users), 1)
            if megas:
                saw_mega = True
                self.assertIn("mega_plan", team["strategy"])
                self.assertIn("Mega Evolution:", " ".join(megas[0]["explanation_lines"]))
            if z_users:
                saw_z = True
                self.assertIn("z_move_plan", team["strategy"])
                self.assertIn("Z-Move:", " ".join(z_users[0]["explanation_lines"]))
                self.assertTrue(z_users[0].get("z_analysis"))
            # No illegal items in standard formats
            for mon in mons:
                if bi.mega_stone_info(mon.get("item") or ""):
                    self.assertEqual(bi.mega_stone_info(mon["item"])["base"], bi.base_species_name(mon["species"]))
        self.assertTrue(saw_mega, "National Dex generation should be able to select a legal Mega Evolution")
        self.assertTrue(saw_z, "National Dex generation should be able to select a compatible Z-Move")

    def test_generator_api_endpoint_and_ui_surface(self):
        import app as app_module

        client = app_module.app.test_client()
        page = client.get("/generator")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        for marker in (
            "14-Criterion Scoring Breakdown",
            "Team Quality Checker",
            "let isGenerating = false;",
            "if (isGenerating) return;",
            "weather_plan",
            "terrain_plan",
            "mega_plan",
            "z_move_plan",
        ):
            self.assertIn(marker, html, f"generator.html missing {marker}")

        resp = client.post(
            "/api/generator/generate",
            json={"format": "gen9nationaldex", "seeds": ["Charizard"], "count": 1, "attempts": 6, "validate": True},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data.get("teams"))
        team = data["teams"][0]
        self.assertTrue(team["legality"]["valid"])
        self.assertEqual(len(team["scores"]["criteria"]), 14)
        self.assertIn("quality_warnings", team)
        self.assertTrue(team["strategy"].get("mega_plan"))
        self.assertTrue(any(m.get("is_mega") for m in team["pokemon"]))


if __name__ == "__main__":
    unittest.main()
