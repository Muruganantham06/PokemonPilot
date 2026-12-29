import unittest

from app import app


class TestAnimatedSpritesAndRandomSample(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_random_sample_endpoint_gen9ou_and_natdex(self):
        for fmt in ("gen9ou", "gen9nationaldex"):
            res = self.client.get(f"/api/team/random-sample?format={fmt}")
            self.assertEqual(res.status_code, 200, f"Failed for {fmt}")
            data = res.get_json()
            self.assertEqual(data["format"], fmt)
            self.assertEqual(data["count"], 6)
            self.assertEqual(len(data["team"]), 6)
            self.assertTrue(data["showdown_paste"])
            for mon in data["team"]:
                self.assertTrue(mon.get("name"))
                self.assertTrue(mon.get("sprite"))
                self.assertGreaterEqual(mon.get("level"), 1)
                self.assertLessEqual(mon.get("level"), 100)
                if fmt == "gen9nationaldex":
                    self.assertFalse(mon.get("tera"), f"NatDex should not have Tera on {mon.get('name')}")

    def test_animated_sprites_and_idle_animation_present(self):
        js = self.client.get("/static/battle-fx.js").get_data(as_text=True)
        for tok in ("animatedSpriteURL", "handleSpriteError", "ani-back", "/sprites/", "gen5"):
            self.assertIn(tok, js)

        css = self.client.get("/static/battle-fx.css").get_data(as_text=True)
        self.assertIn("@keyframes bfxIdle", css)
        self.assertIn("bfxIdle", css)

    def test_pages_wire_random_sample_and_animated_sprites(self):
        arena = self.client.get("/arena").get_data(as_text=True)
        self.assertIn("animatedSpriteURL", arena)
        self.assertIn("handleSpriteError", arena)
        self.assertIn("useRandomSampleForArena", arena)

        team = self.client.get("/team").get_data(as_text=True)
        self.assertIn("loadRandomSampleTeam", team)
        self.assertIn("/api/team/random-sample", team)

        evo = self.client.get("/evolution").get_data(as_text=True)
        self.assertIn("loadRandomSampleForEvo", evo)
        self.assertIn("/api/team/random-sample", evo)


if __name__ == "__main__":
    unittest.main()
