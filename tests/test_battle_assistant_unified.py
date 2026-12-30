import glob
import re
import tempfile
import unittest
from pathlib import Path

import app
from engine import data_sync_service as dss
from engine import history_store
from engine import unified_battle_assistant as uba

LEGAL_OU_PASTE = """Great Tusk @ Heavy-Duty Boots
Ability: Protosynthesis
Tera Type: Steel
EVs: 252 Atk / 4 Def / 252 Spe
Jolly Nature
- Headlong Rush
- Close Combat
- Rapid Spin
- Ice Spinner

Gholdengo @ Air Balloon
Ability: Good as Gold
Tera Type: Fairy
EVs: 252 SpA / 4 SpD / 252 Spe
Timid Nature
- Make It Rain
- Shadow Ball
- Nasty Plot
- Recover

Kingambit @ Black Glasses
Ability: Supreme Overlord
Tera Type: Dark
EVs: 252 Atk / 4 Def / 252 Spe
Adamant Nature
- Kowtow Cleave
- Sucker Punch
- Iron Head
- Swords Dance

Dragapult @ Choice Specs
Ability: Infiltrator
Tera Type: Ghost
EVs: 252 SpA / 4 SpD / 252 Spe
Timid Nature
- Draco Meteor
- Shadow Ball
- Flamethrower
- U-turn

Corviknight @ Rocky Helmet
Ability: Pressure
Tera Type: Dragon
EVs: 248 HP / 252 Def / 8 SpD
Impish Nature
- Brave Bird
- Roost
- Defog
- U-turn

Slowking-Galar @ Heavy-Duty Boots
Ability: Regenerator
Tera Type: Water
EVs: 252 HP / 16 Def / 240 SpD
Sassy Nature
IVs: 0 Spe
- Future Sight
- Sludge Bomb
- Chilly Reception
- Thunder Wave"""

TURN_1_LOG = """|player|p1|PilotUser|100|1450
|player|p2|OppUser|200|1480
|tier|[Gen 9] OU
|gen|9
|start
|switch|p1a: Great Tusk|Great Tusk|100/100
|switch|p2a: Kingambit|Kingambit|100/100
|turn|1
|move|p2a: Kingambit|Swords Dance|p2a: Kingambit
|-boost|p2a: Kingambit|atk|2"""

TURN_2_LOG = """|turn|2
|move|p1a: Great Tusk|Headlong Rush|p2a: Kingambit
|-supereffective|p2a: Kingambit
|-damage|p2a: Kingambit|0 fnt
|faint|p2a: Kingambit
|switch|p2a: Dragapult|Dragapult|100/100"""


class TestUnifiedBattleAssistant(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_db = history_store.DB_PATH
        history_store.DB_PATH = Path(self._tmp.name) / "test_ba.db"
        self.client = app.app.test_client()

    def tearDown(self):
        history_store.DB_PATH = self._orig_db
        self._tmp.cleanup()

    def test_navigation_unified_across_all_templates(self):
        for p in sorted(glob.glob("templates/*.html")):
            html = Path(p).read_text(encoding="utf-8")
            m = re.search(r"<nav>[\s\S]*?</nav>", html)
            if m:
                nav = m.group(0)
                self.assertNotIn('href="/evolution"', nav, f"{p} still has /evolution in nav")
                self.assertNotIn('href="/battle"', nav, f"{p} still has /battle in nav")
                self.assertNotIn('href="/live-coach"', nav, f"{p} still has /live-coach in nav")
                self.assertIn('href="/battle-assistant"', nav, f"{p} missing /battle-assistant in nav")
        index_html = Path("templates/index.html").read_text(encoding="utf-8")
        self.assertIn("Battle Assistant", index_html)
        self.assertNotIn('href="/evolution"', index_html)
        self.assertNotIn('href="/live-coach"', index_html)

    def test_session_setup_validation_and_default_balanced(self):
        # Missing username -> 400
        self.assertEqual(self.client.post("/api/battle-assistant/sessions", json={"elo": 1400, "format": "gen9ou", "team_paste": LEGAL_OU_PASTE}).status_code, 400)
        # Bad ELO -> 400
        self.assertEqual(self.client.post("/api/battle-assistant/sessions", json={"username": "Ash", "elo": 5, "format": "gen9ou", "team_paste": LEGAL_OU_PASTE}).status_code, 400)
        # Valid setup defaults to balanced
        ok = self.client.post("/api/battle-assistant/sessions", json={"username": "PilotUser", "elo": 1450, "format": "gen9ou", "team_paste": LEGAL_OU_PASTE})
        self.assertEqual(ok.status_code, 201)
        sess = ok.get_json()
        self.assertEqual(sess["intelligence_level"], "balanced")
        self.assertEqual(len(sess["team"]), 6)

    def test_incremental_dedup_persistence_and_4_intelligence_levels(self):
        sess = uba.create_session("PilotUser", 1450, "gen9ou", LEGAL_OU_PASTE, level="balanced")
        sid = sess["id"]

        # Submit Turn 1
        u1 = uba.submit_log_update(sid, TURN_1_LOG)
        self.assertEqual(u1["turn"], 1)
        self.assertIsNotNone(u1["last_recommendation"]["best_move"])
        self.assertEqual(u1["last_recommendation"]["effective_level"], "balanced")

        # Duplicate Turn 1 submission must NOT double-count turn
        u1_dup = uba.submit_log_update(sid, TURN_1_LOG)
        self.assertEqual(u1_dup["turn"], 1)

        # Switch to ADAPTIVE on boosted Kingambit (+2 Atk) -> escalates to EXPERT!
        uba.update_session_level(sid, "adaptive")
        u1_adapt = uba.submit_log_update(sid, TURN_1_LOG)
        self.assertEqual(u1_adapt["last_recommendation"]["effective_level"], "expert")
        self.assertIn("boost", u1_adapt["last_recommendation"]["adaptive_reason"].lower())

        # Incremental Turn 2 update preserves Turn 1 and tracks new Dragapult active
        u2 = uba.submit_log_update(sid, TURN_2_LOG)
        self.assertEqual(u2["turn"], 2)
        self.assertEqual(u2["last_state"]["opp_active"][0]["species"], "Dragapult")

        # Reload from SQLite (simulating server restart / page refresh)
        reloaded = uba.get_session(sid)
        self.assertEqual(reloaded["turn"], 2)
        self.assertEqual(reloaded["intelligence_level"], "adaptive")

    def test_data_sync_rollback_retains_previous_on_invalid_payload(self):
        # Mock invalid payload -> must fail gracefully without crashing & log retained status
        res = dss.sync_single_dataset("gen9ou", "stats", fetcher=lambda _url: {"broken": True})
        self.assertEqual(res["status"], "failed_retained_previous")
        self.assertTrue(res["retained_previous"])
        status = dss.get_sync_status()
        self.assertEqual(status["history"][0]["status"], "failed_retained_previous")

    def test_battle_assistant_page_200(self):
        r = self.client.get("/battle-assistant")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        for sec in ("1. Session Setup", "2. My Team", "3. Battle Log", "4. Current Battle", "5. Recommended Moves", "6. Damage Analysis", "7. Opponent Intelligence", "8. Manual Paste Guide", "9. Session History"):
            self.assertIn(sec, html)


if __name__ == "__main__":
    unittest.main()
