import io
import tempfile
import unittest
import zipfile
from pathlib import Path

import app as flask_app
import engine.history_store as history_store
from engine.live_coach_service import (
    clear_sessions_for_test,
    control_session,
    get_config,
    list_sessions,
    observe_battle,
    register_session,
    save_config,
)

SAMPLE_TEAM_PASTE = """Great Tusk @ Heavy-Duty Boots
Ability: Protosynthesis
EVs: 252 Atk / 4 Def / 252 Spe
Jolly Nature
- Headlong Rush
- Rapid Spin
- Ice Spinner
- Stealth Rock

Gholdengo @ Leftovers
Ability: Good as Gold
EVs: 252 HP / 196 Def / 60 Spe
Bold Nature
- Make It Rain
- Shadow Ball
- Recover
- Nasty Plot"""


class TestPrivateShowdownLiveCoach(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_db = history_store.DB_PATH
        history_store.DB_PATH = Path(self._tmpdir.name) / "coach_test.db"
        clear_sessions_for_test()
        self.client = flask_app.app.test_client()

    def tearDown(self):
        clear_sessions_for_test()
        history_store.DB_PATH = self._orig_db
        self._tmpdir.cleanup()

    def test_privacy_rejects_password_and_requires_checklist(self):
        # Password must be rejected
        with self.assertRaises(ValueError):
            save_config({"username": "Alice", "password": "secret"})
        r_pwd = self.client.post("/api/live-coach/config", json={"username": "Alice", "password": "secret"})
        self.assertEqual(r_pwd.status_code, 400)

        # Registering without privacy checklist ack must fail
        save_config({
            "username": "Alice",
            "format_id": "gen9ou",
            "own_team_paste": SAMPLE_TEAM_PASTE,
            "spectators_off_ack": False,
            "authorized_tab_ack": False,
        })
        with self.assertRaises(ValueError):
            register_session({"tab_id": "t1", "battle_id": "battle-gen9ou-100"})

    def test_username_matching_team_matching_and_unrevealed_info(self):
        save_config({
            "username": "AlicePlayer",
            "format_id": "gen9ou",
            "own_team_paste": SAMPLE_TEAM_PASTE,
            "spectators_off_ack": True,
            "authorized_tab_ack": True,
        })
        cfg = get_config()
        self.assertEqual(len(cfg["own_team"]), 2)

        sess = register_session({"tab_id": "tab-a", "battle_id": "battle-gen9ou-200"})
        self.assertTrue(sess["read_only"])

        log_t1 = "\n".join([
            "|player|p1|RivalBob|",
            "|player|p2|aliceplayer|",  # case-insensitive side p2 match!
            "|tier|[Gen 9] OU",
            "|poke|p1|Gholdengo|",
            "|poke|p2|Great Tusk, M|",
            "|turn|1",
            "|switch|p1a: Gholdengo|Gholdengo|100/100",
            "|switch|p2a: Great Tusk|Great Tusk|100/100",
            "|-item|p1a: Gholdengo|Leftovers",
            "|move|p1a: Gholdengo|Nasty Plot|p1a: Gholdengo",
            "|-boost|p1a: Gholdengo|spa|2",
            "|turn|2",
        ])

        obs = observe_battle("tab-a", {"battle_log": log_t1})
        self.assertTrue(obs["read_only"])
        self.assertTrue(obs["session"]["username_matched"])
        self.assertEqual(obs["session"]["player_side"], "p2")
        self.assertTrue(obs["session"]["team_match"]["matched"])
        self.assertEqual(obs["state"]["player_active"], "Great Tusk")
        self.assertEqual(obs["state"]["opp_active"], "Gholdengo")
        self.assertEqual(obs["state"]["opp_revealed_item"], "Leftovers")
        self.assertEqual(obs["state"]["opp_boosts"].get("spa"), 2)
        self.assertEqual(obs["state"]["opp_revealed_moves"], ["Nasty Plot"])
        # Unrevealed info must NOT be fabricated
        self.assertEqual(obs["recommendation"]["opponent_revealed_only"]["ability"], "Unrevealed")
        self.assertEqual(obs["recommendation"]["opponent_revealed_only"]["tera"], "Unrevealed")
        # Win probability exact sum 100
        wp = obs["win_probability"]
        self.assertEqual(wp["player_win_pct"] + wp["opponent_win_pct"], 100)
        # Damage calc enriched Headlong Rush / best action present
        self.assertIsNotNone(obs["recommendation"]["best_action"])
        self.assertTrue(len(obs["notifications"]) >= 1)

        # Duplicate observe must NOT re-emit identical notifications
        obs_dup = observe_battle("tab-a", {"battle_log": log_t1})
        self.assertEqual(obs_dup["notifications"], [])

    def test_multi_tab_dedup_controls_and_completion_report(self):
        save_config({
            "username": "CoachTester",
            "format_id": "gen9ou",
            "own_team_paste": SAMPLE_TEAM_PASTE,
            "spectators_off_ack": True,
            "authorized_tab_ack": True,
        })
        register_session({"tab_id": "tab-1", "battle_id": "battle-gen9ou-777"})
        # Same battle in another tab must be blocked
        with self.assertRaises(ValueError):
            register_session({"tab_id": "tab-2", "battle_id": "battle-gen9ou-777"})
        # Different battle in another tab is allowed
        register_session({"tab_id": "tab-2", "battle_id": "battle-gen9ou-888"})
        self.assertEqual(len(list_sessions()), 2)

        # Pause skips observation cleanly
        paused = control_session("tab-1", "pause")
        self.assertEqual(paused["status"], "paused")
        sk = observe_battle("tab-1", {"battle_log": "|turn|1"})
        self.assertTrue(sk.get("skipped"))

        # Resume & finish battle → generates completion report & saves history
        control_session("tab-1", "resume")
        end_log = "\n".join([
            "|player|p1|CoachTester|",
            "|player|p2|OppUser|",
            "|tier|[Gen 9] OU",
            "|turn|1",
            "|switch|p1a: Great Tusk|Great Tusk|100/100",
            "|switch|p2a: Gholdengo|Gholdengo|100/100",
            "|move|p1a: Great Tusk|Headlong Rush|p2a: Gholdengo",
            "|faint|p2a: Gholdengo",
            "|win|CoachTester",
        ])
        done = observe_battle("tab-1", {"battle_log": end_log})
        self.assertTrue(done["session"]["ended"])
        self.assertIsNotNone(done["report"])
        self.assertEqual(done["report"]["result"], "win")
        self.assertEqual(len(history_store.list_battles()), 1)

        # Stop tab-2
        stopped = control_session("tab-2", "stop")
        self.assertEqual(stopped["status"], "stopped")

    def test_read_only_static_security_audit(self):
        root = Path(flask_app.app.root_path)
        files = [
            root / "live_coach_extension" / "content.js",
            root / "live_coach_extension" / "background.js",
            root / "live_coach_extension" / "popup.js",
            root / "pokemonpilot-showdown-reader.user.js",
        ]
        forbidden = [".click(", ".dispatchEvent(", ".submit(", "sendChoice("]
        for fp in files:
            content = fp.read_text(encoding="utf-8")
            for bad in forbidden:
                self.assertNotIn(bad, content, f"Read-only violation '{bad}' found in {fp.name}")

    def test_routes_and_extension_zip(self):
        page = self.client.get("/live-coach")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("Showdown Live Coach", html)
        self.assertIn("Allow spectators", html)
        self.assertIn("START MONITORING", html)

        zres = self.client.get("/live-coach/extension")
        self.assertEqual(zres.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(zres.data), "r") as zf:
            names = set(zf.namelist())
            for req in ("manifest.json", "background.js", "content.js", "popup.html", "popup.js"):
                self.assertIn(req, names)


if __name__ == "__main__":
    unittest.main()
