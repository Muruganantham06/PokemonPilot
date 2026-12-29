import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import engine.history_store as history_store
from app import app
from engine.replay_analyzer import analyze_replay_log
from engine.team_compare import compare_teams

SAMPLE_REPLAY = """
|tier|[Gen 9] OU
|player|p1|Alice|100|1450
|player|p2|Bob|200|1520
|poke|p1|Great Tusk|
|poke|p2|Gholdengo|
|turn|1
|switch|p1a: Tusk|Great Tusk|100/100
|switch|p2a: Ghold|Gholdengo|100/100
|move|p1a: Tusk|Close Combat|p2a: Ghold
|-immune|p2a: Ghold
|turn|2
|move|p1a: Tusk|Headlong Rush|p2a: Ghold
|-damage|p2a: Ghold|0 fnt
|faint|p2a: Ghold
|win|Alice
"""


class TestPhase9ReplayAndCompare(unittest.TestCase):
    def test_replay_analyzer_detects_immunity_and_saves(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(history_store, "DB_PATH", Path(tmp) / "rep.db"):
                res = analyze_replay_log(SAMPLE_REPLAY, player_name="Alice", save_to_history=True)
                self.assertEqual(res["format"], "gen9ou")
                self.assertEqual(res["result"], "win")
                self.assertEqual(res["player_elo"], 1450)
                self.assertEqual(res["opponent_elo"], 1520)
                self.assertEqual(res["coaching"]["counts"]["mistake"], 1)
                self.assertIn("Attacked into immunity", res["coaching"]["recurring_tags"])
                self.assertIsNotNone(res["battle_id"])

    def test_team_compare_with_head_to_head_sim(self):
        ranked_path = Path(__file__).resolve().parent.parent / "data/competitive/generated/gen9ou_ranked_candidates.json"
        rankings = json.loads(ranked_path.read_text(encoding="utf-8"))["rankings"]
        comp = compare_teams(
            rankings[0]["pokemon"],
            rankings[1]["pokemon"],
            format_id="gen9ou",
            label_a="Ranked #1",
            label_b="Ranked #2",
            run_sim=True,
            sim_battles=10,
        )
        self.assertIn(comp["winner"], ("A", "B", "Tie"))
        self.assertEqual(comp["head_to_head"]["total"], 10)
        self.assertEqual(
            comp["head_to_head"]["wins"] + comp["head_to_head"]["losses"] + comp["head_to_head"]["ties"],
            10,
        )

    def test_phase9_routes(self):
        client = app.test_client()
        self.assertEqual(client.get("/compare").status_code, 200)

        bad_rep = client.post("/api/replay/analyze", json={"log": ""})
        self.assertEqual(bad_rep.status_code, 400)

        ok_rep = client.post("/api/replay/analyze", json={"log": SAMPLE_REPLAY, "player_name": "Alice"})
        self.assertEqual(ok_rep.status_code, 200)
        self.assertEqual(ok_rep.get_json()["result"], "win")

        bad_cmp = client.post("/api/team/compare", json={"team_a": [], "team_b": []})
        self.assertEqual(bad_cmp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
