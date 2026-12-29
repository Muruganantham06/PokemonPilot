import time
import unittest
from pathlib import Path

from app import app
from engine.data_engine import search_moves, search_species

ROOT = Path(__file__).resolve().parent.parent


class TestPhase7SecurityAndRegression(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_security_headers_and_limits(self):
        self.assertEqual(app.config["MAX_CONTENT_LENGTH"], 2 * 1024 * 1024)
        for url in ["/", "/team", "/health", "/api/tiers"]:
            res = self.client.get(url)
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(res.headers.get("X-Frame-Options"), "SAMEORIGIN")
            self.assertEqual(res.headers.get("Referrer-Policy"), "strict-origin-when-cross-origin")

    def test_hidden_css_guard_present(self):
        for tpl in ["team.html", "generator.html", "battle.html", "analytics.html"]:
            content = (ROOT / "templates" / tpl).read_text(encoding="utf-8")
            self.assertIn("[hidden]{display:none !important}", content, f"Missing [hidden] guard in {tpl}")

    def test_docs_and_requirements_exist(self):
        for fname in ["README.md", "requirements.txt", "package.json"]:
            p = ROOT / fname
            self.assertTrue(p.exists(), f"Missing {fname}")
            self.assertGreater(p.stat().st_size, 10)

    def test_search_performance(self):
        # Warm cache
        search_species("gr")
        search_moves(query="earth", sort_by="pow", sort_order="desc")

        t0 = time.perf_counter()
        for _ in range(20):
            search_species("pi")
            search_moves(query="beam", sort_by="pow", sort_order="desc", limit=50)
        avg_ms = ((time.perf_counter() - t0) / 20) * 1000
        self.assertLess(avg_ms, 50.0, f"Search too slow: {avg_ms:.2f}ms/pair")


if __name__ == "__main__":
    unittest.main()
