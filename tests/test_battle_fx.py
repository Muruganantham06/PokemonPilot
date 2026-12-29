import unittest

from app import app
from engine.arena_engine import start_arena_battle, submit_arena_action


class TestBattleFXAndAnimations(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_static_battle_fx_assets_and_tokens(self):
        css_res = self.client.get("/static/battle-fx.css")
        self.assertEqual(css_res.status_code, 200)
        css = css_res.get_data(as_text=True)
        for tok in (
            ".terrain-electric",
            ".terrain-grassy",
            ".terrain-psychic",
            ".terrain-misty",
            ".weather-rain",
            ".weather-sun",
            ".weather-sand",
            ".weather-snow",
            ".bfx-screen.reflect",
            ".bfx-screen.lightscreen",
            ".bfx-screen.auroraveil",
            ".bfx-tailwind",
            ".bfx-rock",
            ".bfx-spike",
            ".bfx-tspike",
            ".bfx-web",
            ".bfx-trickroom",
            "bfxProjectileFly",
            "bfxSlashBurst",
            "bfxTeraFlash",
            "@keyframes shake",
            "bfxScreenShake",
            "bfxSparkFly",
            "bfxBallPop",
            "bfxDmgRise",
            ".moves-deck",
            ".party-strip",
        ):
            self.assertIn(tok, css, f"Missing CSS FX token {tok}")

        js_res = self.client.get("/static/battle-fx.js")
        self.assertEqual(js_res.status_code, 200)
        js = js_res.get_data(as_text=True)
        for tok in ("window.PokemonPilotFX", "playMoveEffect", "playEvents", "playEventQueue", "clearPendingFX", "buildScreensHTML", "buildHazardsHTML", "buildPartyBallsHTML"):
            self.assertIn(tok, js, f"Missing JS FX token {tok}")

    def test_arena_template_wires_battle_fx(self):
        res = self.client.get("/arena")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        for tok in ("/static/battle-fx.css", "/static/battle-fx.js", "bfx-stage", "fxDrawer", "queueBanner", "moves-deck", "party-strip", "toggleFXDrawer", "cancelPendingAction", "previewWeather", "previewTerrain", "previewScreens", "previewHazards"):
            self.assertIn(tok, html, f"/arena missing {tok}")

    def test_arena_engine_emits_structured_fx_state(self):
        start = start_arena_battle({
            "format": "gen9ou",
            "bot_level": "low",
            "player_source": "random",
            "bot_source": "random",
        })
        for key in ("events", "trick_room", "p1_boosts", "p2_boosts", "p1_tera", "p2_tera"):
            self.assertIn(key, start, f"Arena state missing {key}")
        self.assertIsInstance(start["events"], list)
        # Cleanly forfeit so no orphan Node worker remains
        if start["status"] == "active":
            submit_arena_action(start["session_id"], "forfeit")


if __name__ == "__main__":
    unittest.main()
