import time
import unittest

from app import app
from engine.evolution_engine import (
    _diagnose_weaknesses,
    _load_benchmark_opponents,
    _wilson_ci,
    run_battle_simulation,
    run_evolution_sync,
)


class TestPhase3Evolution(unittest.TestCase):
    def test_battle_stream_simulator_25_battles(self):
        opps = _load_benchmark_opponents("gen9ou", max_opps=5)
        self.assertGreaterEqual(len(opps), 3)
        stats = run_battle_simulation("gen9ou", opps[0]["team"], opps[1:], battles=25, seed=77)
        self.assertTrue(stats["success"])
        self.assertEqual(stats["total"], 25)
        self.assertEqual(stats["wins"] + stats["losses"] + stats["ties"], 25)
        self.assertGreater(stats["avg_turns"], 1)
        self.assertGreater(len(stats["matchups"]), 0)

    def test_mode_a_scratch_evolution(self):
        res = run_evolution_sync({
            "format": "gen9ou",
            "mode": "scratch",
            "playstyle": "balanced",
            "battles_per_candidate": 25,
            "candidates": 2,
            "generations": 1,
            "seed": 101,
        })
        self.assertEqual(len(res["optimized_team"]), 6)
        self.assertEqual(res["baseline_stats"]["total"], 25)
        self.assertEqual(res["optimized_stats"]["total"], 25)
        self.assertGreaterEqual(res["optimized_stats"]["win_rate"], res["baseline_stats"]["win_rate"])
        self.assertEqual(len(res["history"]), 2)
        self.assertIn("simulation", res["disclaimer"].lower())
        self.assertTrue(res["showdown_paste"])
        self.assertEqual(len(res["baseline_ci_95"]), 2)
        self.assertEqual(len(res["optimized_ci_95"]), 2)
        self.assertIn("confidence_note", res)
        self.assertIsInstance(res["trial_log"], list)
        self.assertIsInstance(res["remaining_weaknesses"], list)

    def test_wilson_ci_and_loss_diagnosis(self):
        lo, hi = _wilson_ci(15, 25)
        self.assertGreater(lo, 35)
        self.assertLess(hi, 82)
        self.assertEqual(_wilson_ci(0, 0), (0.0, 0.0))

        weak, focus = _diagnose_weaknesses({
            "matchups": [
                {"archetype": "Balance", "wins": 6, "losses": 2, "ties": 0, "win_rate": 75.0},
                {"archetype": "Stall", "wins": 1, "losses": 5, "ties": 0, "win_rate": 16.7},
            ]
        })
        self.assertEqual(focus, "stall_breaker")
        self.assertEqual(weak[0]["archetype"], "Stall")

    def test_mode_b_improve_preserves_locked_pokemon(self):
        opps = _load_benchmark_opponents("gen9ou", max_opps=3)
        base_team = opps[0]["team"]
        locked_names = [base_team[0]["species"], base_team[1]["species"]]
        res = run_evolution_sync({
            "format": "gen9ou",
            "mode": "improve",
            "battles_per_candidate": 25,
            "candidates": 2,
            "generations": 1,
            "required": locked_names,
            "base_team": base_team,
            "seed": 202,
        })
        opt_names = {p["name"] for p in res["optimized_team"]}
        for locked in locked_names:
            self.assertIn(locked, opt_names)

    def test_evolution_routes_and_background_job(self):
        client = app.test_client()
        self.assertEqual(client.get("/evolution").status_code, 200)
        opts = client.get("/api/evolution/options")
        self.assertEqual(opts.status_code, 200)
        self.assertEqual(opts.get_json()["battle_counts"], [25, 100, 250, 500])

        # Invalid Mode B team size returns 400 cleanly via sync call
        bad = client.post("/api/evolution/start", json={"mode": "improve", "base_team": [], "sync": True})
        self.assertEqual(bad.status_code, 400)

        # Start async job & poll to completion
        start = client.post("/api/evolution/start", json={
            "format": "gen9ou",
            "mode": "scratch",
            "battles_per_candidate": 25,
            "candidates": 2,
            "generations": 1,
            "seed": 303,
        })
        self.assertEqual(start.status_code, 200)
        job_id = start.get_json()["job_id"]

        for _ in range(60):
            job = client.get(f"/api/evolution/job/{job_id}").get_json()
            if job["status"] in ("completed", "failed"):
                break
            time.sleep(0.25)

        self.assertEqual(job["status"], "completed", job)
        self.assertEqual(job["progress"], 100)
        self.assertEqual(len(job["result"]["optimized_team"]), 6)


if __name__ == "__main__":
    unittest.main()
