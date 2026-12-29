import json
import subprocess
import unittest
from pathlib import Path

from app import app
from engine.arena_engine import start_arena_battle, submit_arena_action

ROOT = Path(__file__).resolve().parent.parent


class TestBattleExperienceUpgrade(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()

    def _run_node(self, code):
        proc = subprocess.run(
            ["node", "-e", code],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        return json.loads(proc.stdout.strip())

    def test_1_to_3_and_15_tera_isolation_and_switch_integrity(self):
        res = self._run_node("""
const { Dex } = require('pokemon-showdown');
const { ArenaSession } = require('./arena-session');
const s = new ArenaSession();
s.dex = Dex.forFormat('gen9ou');
s.state.status = 'active';
const lines = [
  '|poke|p1|Dragapult, M|',
  '|poke|p1|Great Tusk|',
  '|poke|p2|Kingambit, M|',
  '|switch|p1a: Dragapult|Dragapult, M|280/317',
  '|switch|p2a: Kingambit|Kingambit, M|404/404',
  '|-terastallize|p1a: Dragapult|Ghost',
  '|switch|p1a: Great Tusk|Great Tusk|371/371',
  '|switch|p1a: Dragapult|Dragapult, M|280/317',
];
const snapshots = [];
for (const ln of lines) {
  s.applyProtocolLine(ln);
  if (ln.startsWith('|-terastallize|') || ln.startsWith('|switch|p1a:')) {
    snapshots.push({ line: ln, active: s.state.p1Active, tera: s.state.p1Tera, p1Mons: JSON.parse(JSON.stringify(s.p1Mons)) });
  }
}
console.log(JSON.stringify({ snapshots }));
""")
        snaps = res["snapshots"]
        # After Tera Ghost on Dragapult
        tera_snap = next(x for x in snaps if "terastallize" in x["line"])
        self.assertEqual(tera_snap["active"], "Dragapult")
        self.assertEqual(tera_snap["tera"], "Ghost")
        self.assertTrue(tera_snap["p1Mons"]["Dragapult"]["terastallized"])
        self.assertFalse(tera_snap["p1Mons"]["Great Tusk"]["terastallized"])

        # After switching to Great Tusk: MUST NOT inherit Tera Ghost; Dragapult retains it!
        tusk_snap = next(x for x in snaps if x["line"].endswith("Great Tusk|371/371"))
        self.assertEqual(tusk_snap["active"], "Great Tusk")
        self.assertEqual(tusk_snap["tera"], "")
        self.assertFalse(tusk_snap["p1Mons"]["Great Tusk"]["terastallized"])
        self.assertTrue(tusk_snap["p1Mons"]["Dragapult"]["terastallized"])
        self.assertEqual(tusk_snap["p1Mons"]["Dragapult"]["teraType"], "Ghost")
        self.assertEqual(tusk_snap["p1Mons"]["Dragapult"]["cur"], 280)

        # After switching Dragapult back in: Tera Ghost & HP preserved!
        back_snap = snaps[-1]
        self.assertEqual(back_snap["active"], "Dragapult")
        self.assertEqual(back_snap["tera"], "Ghost")
        self.assertEqual(back_snap["p1Mons"]["Dragapult"]["cur"], 280)

    def test_4_zero_hp_fainted_cannot_move_and_no_negative_hp(self):
        res = self._run_node("""
const { Dex } = require('pokemon-showdown');
const { ArenaSession, parseHp } = require('./arena-session');
const s = new ArenaSession();
s.dex = Dex.forFormat('gen9ou');
s.state.status = 'active';
s.applyProtocolLine('|switch|p1a: Dragapult|Dragapult, M|317/317');
s.applyProtocolLine('|-damage|p1a: Dragapult|0 fnt');
s.applyProtocolLine('|faint|p1a: Dragapult');
s.state.p1Side = [
  { slot: 1, species: 'Dragapult', active: true, cur: 0, max: 317, pct: 0, status: 'fnt', fainted: true },
  { slot: 2, species: 'Great Tusk', active: false, cur: 371, max: 371, pct: 100, status: '', fainted: false },
];
s.state.p1Request = { active: [{ moves: [{ move: 'Shadow Ball', id: 'shadowball', pp: 15, disabled: false }] }] };
const moveCheck = s.validateAction('move 1');
const switchToFainted = s.validateAction('switch 1');
const switchToAlive = s.validateAction('switch 2');
const negHp = parseHp('-40/300');
console.log(JSON.stringify({ moveCheck, switchToFainted, switchToAlive, negHp, p1Mon: s.p1Mons['Dragapult'] }));
""")
        self.assertFalse(res["moveCheck"]["ok"])
        self.assertIn("fainted", res["moveCheck"]["error"].lower())
        self.assertFalse(res["switchToFainted"]["ok"])
        self.assertTrue(res["switchToAlive"]["ok"])
        self.assertEqual(res["negHp"]["cur"], 0)
        self.assertEqual(res["negHp"]["pct"], 0)
        self.assertTrue(res["negHp"]["fainted"])
        self.assertTrue(res["p1Mon"]["fainted"])

    def test_5_6_12_13_booster_energy_iron_moth_ability_and_provenance(self):
        res = self._run_node("""
const { Dex } = require('pokemon-showdown');
const { ArenaSession } = require('./arena-session');
const s = new ArenaSession();
s.dex = Dex.forFormat('gen9ou');
s.state.status = 'active';
s.applyProtocolLine('|switch|p2a: Iron Moth|Iron Moth|301/301');
const beforeConf = {
  item: s.p2Mons['Iron Moth'].itemConfidence,
  ability: s.p2Mons['Iron Moth'].abilityConfidence,
};
s.applyProtocolLine('|-enditem|p2a: Iron Moth|Booster Energy');
s.applyProtocolLine('|-activate|p2a: Iron Moth|ability: Quark Drive');
s.applyProtocolLine('|-start|p2a: Iron Moth|quarkdrivespe|[from] item: Booster Energy');
s.applyProtocolLine('|switch|p2b: Landorus-Therian|Landorus-Therian, M|319/319');
s.applyProtocolLine('|-ability|p2b: Landorus-Therian|Intimidate|boost');
console.log(JSON.stringify({
  beforeConf,
  moth: s.p2Mons['Iron Moth'],
  lando: s.p2Mons['Landorus-Therian'],
  events: s.state.events,
  log: s.state.log,
}));
""")
        # Unrevealed opponent info starts strictly UNKNOWN
        self.assertEqual(res["beforeConf"]["item"], "unknown")
        self.assertEqual(res["beforeConf"]["ability"], "unknown")

        # After Booster Energy + Quark Drive Speed activation
        moth = res["moth"]
        self.assertEqual(moth["item"], "Booster Energy")
        self.assertEqual(moth["itemConfidence"], "confirmed")
        self.assertEqual(moth["ability"], "Quark Drive")
        self.assertEqual(moth["abilityConfidence"], "confirmed")
        self.assertIn("Quark Drive: Speed", moth["volatiles"])

        booster_evs = [e for e in res["events"] if e["kind"] == "booster"]
        self.assertEqual(len(booster_evs), 1)
        self.assertEqual(booster_evs[0]["stat"], "spe")
        self.assertEqual(booster_evs[0]["statLabel"], "Speed")
        self.assertTrue(booster_evs[0]["fromBooster"])
        self.assertTrue(any("Iron Moth" in ln and "Booster Energy" in ln and "Speed" in ln for ln in res["log"]))

        # Intimidate confirmed & logged
        self.assertEqual(res["lando"]["ability"], "Intimidate")
        self.assertEqual(res["lando"]["abilityConfidence"], "confirmed")
        self.assertTrue(any(e["kind"] == "ability" and e["ability"] == "Intimidate" for e in res["events"]))

    def test_7_team_preview_live_battle(self):
        start = start_arena_battle({
            "format": "gen9ou",
            "bot_level": "low",
            "team_preview": True,
            "player_source": "sample",
            "player_sample_index": 0,
            "bot_source": "sample",
            "bot_sample_index": 0,
        })
        try:
            self.assertEqual(start["status"], "preview")
            self.assertIsNotNone(start["team_preview"])
            self.assertEqual(len(start["team_preview"]["p1"]), 6)
            self.assertEqual(len(start["team_preview"]["p2"]), 6)
            lead2_name = start["team_preview"]["p1"][1]["species"]

            started = submit_arena_action(start["session_id"], "team 213456")
            self.assertEqual(started["status"], "active")
            self.assertEqual(started["p1_active"], lead2_name)
        finally:
            if start.get("session_id"):
                submit_arena_action(start["session_id"], "forfeit")

    def test_8_to_11_move_animations_backgrounds_and_status_safety(self):
        js = self.client.get("/static/battle-fx.js").get_data(as_text=True)
        css = self.client.get("/static/battle-fx.css").get_data(as_text=True)
        html = self.client.get("/arena").get_data(as_text=True)

        # 10 custom backgrounds
        for bg in ("stadium", "grass", "rocky", "desert", "snow", "water", "night", "forest", "dark", "classic"):
            self.assertIn(f".bfx-stage.bg-{bg}", css)
            self.assertIn(f'id: "{bg}"', js)

        # Distinct move animation styles + status safety
        res = self._run_node("""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync('static/battle-fx.js', 'utf8');
const sandbox = { window: {}, localStorage: { getItem: () => null, setItem: () => {} }, setTimeout, clearTimeout, console };
vm.runInNewContext(code, sandbox);
const fx = sandbox.window.PokemonPilotFX;
const ids = [
  { id: 'flamethrower', type: 'Fire', category: 'Special' },
  { id: 'fireblast', type: 'Fire', category: 'Special' },
  { id: 'hydropump', type: 'Water', category: 'Special' },
  { id: 'surf', type: 'Water', category: 'Special' },
  { id: 'thunderbolt', type: 'Electric', category: 'Special' },
  { id: 'thunder', type: 'Electric', category: 'Special' },
  { id: 'shadowball', type: 'Ghost', category: 'Special' },
  { id: 'dracometeor', type: 'Dragon', category: 'Special' },
  { id: 'earthquake', type: 'Ground', category: 'Physical' },
  { id: 'willowisp', type: 'Fire', category: 'Status' },
  { id: 'recover', type: 'Normal', category: 'Status' },
  { id: 'stealthrock', type: 'Rock', category: 'Status' },
  { id: 'swordsdance', type: 'Normal', category: 'Status' },
  { id: 'unknownstatusmove', type: 'Psychic', category: 'Status' },
];
const out = {};
for (const m of ids) out[m.id] = fx.resolveMoveAnimProfile(m).style;
console.log(JSON.stringify(out));
""")
        self.assertNotEqual(res["flamethrower"], res["fireblast"])
        self.assertNotEqual(res["hydropump"], res["surf"])
        self.assertNotEqual(res["thunderbolt"], res["thunder"])
        self.assertEqual(res["dracometeor"], "meteor_shower")
        self.assertEqual(res["earthquake"], "quake")
        self.assertEqual(res["willowisp"], "wisp_flame")
        self.assertEqual(res["recover"], "heal_pulse")
        self.assertEqual(res["stealthrock"], "hazard_toss")
        self.assertEqual(res["swordsdance"], "boost_aura")
        self.assertEqual(res["unknownstatusmove"], "status_generic")

        # UI controls wired
        for tok in ("teamPreviewPanel", "useTeamPreview", "applyBattleSetting", "restoreDefaultBattleSettings", "bg-", "p1Fainted", "p2Fainted"):
            self.assertIn(tok, html)


if __name__ == "__main__":
    unittest.main()
