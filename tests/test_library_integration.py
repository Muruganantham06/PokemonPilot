import unittest

import app as flask_app


class TestLibraryCrossPageIntegration(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.app.test_client()

    def test_static_library_js_served(self):
        res = self.client.get("/static/library.js")
        self.assertEqual(res.status_code, 200)
        body = res.get_data(as_text=True)
        self.assertIn("window.PokemonPilotLib", body)
        self.assertIn("toShowdownPaste", body)
        self.assertIn("populateSelect", body)
        self.assertIn("gen9nationaldex", body)

    def test_all_ecosystem_pages_wire_library_helper(self):
        expectations = {
            "/arena": ["pLibSelect", "bLibSelect", "pickLibraryForArena"],
            "/compare": ["libSelectA", "libSelectB", "loadLibraryInto"],
            "/evolution": ["evoLibSelect", "loadLibraryForEvo", "saveOptimizedToLibrary"],
            "/calculator": ["calcLibSelect", "loadLibraryForCalc"],
            "/battle": ["battleLibSelect", "loadLibraryForBattle"],
        }
        for route, tokens in expectations.items():
            res = self.client.get(route)
            self.assertEqual(res.status_code, 200, f"{route} did not return 200")
            html = res.get_data(as_text=True)
            self.assertIn('/static/library.js', html, f"{route} missing /static/library.js")
            for tok in tokens:
                self.assertIn(tok, html, f"{route} missing hook {tok}")


if __name__ == "__main__":
    unittest.main()
