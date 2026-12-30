import json
import queue
import random
from engine.node_runner import popen_node_script
import threading
import time
import uuid
from pathlib import Path

from engine.data_engine import parse_showdown_team_paste
from engine.format_registry import get_format as reg_get_format, normalize_format_id as reg_norm_fmt
from engine.generator_service import (
    SUPPORTED_FORMATS,
    _sanitize_pokemon_for_showdown,
    _sprite_slug,
    _validate_format_id,
    generate_live_teams,
)
from engine.history_store import save_battle_record
from engine.post_battle_coach import generate_coaching_report

ROOT = Path(__file__).resolve().parent.parent
ARENA_SCRIPT = ROOT / "arena-session.js"
TEAMS_DIR = ROOT / "data" / "competitive" / "teams"
GENERATED_DIR = ROOT / "data" / "competitive" / "generated"

BOT_LEVELS = [
    {"id": "low", "label": "Low IQ", "description": "Basic type matchups & base power moves; limited switching."},
    {"id": "balanced", "label": "Balanced IQ", "description": "Accurate damage/STAB, hazards, recovery & basic switching."},
    {"id": "high", "label": "High IQ", "description": "Speed awareness, setup reads, hazard control, smart switches & Tera."},
    {"id": "expert", "label": "Expert IQ", "description": "Multi-factor EV, priority revenge-killing, momentum pivots & Tera."},
]
BOT_LEVEL_IDS = {b["id"] for b in BOT_LEVELS}

_SESSIONS = {}
_SESSIONS_LOCK = threading.Lock()


def get_arena_options():
    samples = {}
    for fmt in SUPPORTED_FORMATS:
        path = TEAMS_DIR / f"{fmt}.json"
        if path.exists():
            with path.open("r", encoding="utf-8") as f:
                raw = json.load(f)
            samples[fmt] = [
                {"index": i, "name": t.get("name", f"Sample Team {i + 1}"), "author": t.get("author", "")}
                for i, t in enumerate(raw[:20])
                if isinstance(t.get("data"), list) and len(t["data"]) == 6
            ]
        else:
            samples[fmt] = []
    return {
        "formats": [{"id": k, "label": v} for k, v in SUPPORTED_FORMATS.items()],
        "bot_levels": BOT_LEVELS,
        "team_sources": [
            {"id": "saved", "label": "My Saved Team"},
            {"id": "random", "label": "Random Legal Team"},
            {"id": "sample", "label": "Sample Team"},
            {"id": "import", "label": "Import Showdown Paste"},
        ],
        "samples": samples,
    }


def _resolve_team(format_id, source, custom_team=None, paste="", sample_index=0):
    fmt = _validate_format_id(format_id)
    src = str(source or "random").lower().strip()

    if src in ("saved", "custom"):
        if not isinstance(custom_team, list) or len(custom_team) != 6:
            raise ValueError("Selected custom/saved team must have exactly 6 Pokémon.")
        return [_sanitize_pokemon_for_showdown(p) for p in custom_team], "Custom Team"

    if src == "import":
        parsed = parse_showdown_team_paste(paste, format_id=fmt)
        if len(parsed) != 6:
            raise ValueError(f"Imported team must have 6 Pokémon (found {len(parsed)}).")
        return [_sanitize_pokemon_for_showdown(p) for p in parsed], "Imported Team"

    if src == "sample":
        path = TEAMS_DIR / f"{fmt}.json"
        if path.exists():
            with path.open("r", encoding="utf-8") as f:
                raw = json.load(f)
            valid = [t for t in raw if isinstance(t.get("data"), list) and len(t["data"]) == 6]
            if valid:
                idx = max(0, min(len(valid) - 1, int(sample_index or 0)))
                chosen = valid[idx]
                return [_sanitize_pokemon_for_showdown(p) for p in chosen["data"]], chosen.get("name", "Sample Team")

    # Fast path for instant Arena startup: pick from pre-ranked or sample teams first!
    ranked_path = GENERATED_DIR / f"{fmt}_ranked_candidates.json"
    if ranked_path.exists():
        try:
            with ranked_path.open("r", encoding="utf-8") as f:
                ranks = [t for t in json.load(f).get("rankings", []) if isinstance(t.get("pokemon"), list) and len(t["pokemon"]) == 6]
            if ranks:
                chosen = random.choice(ranks[:25])
                return [_sanitize_pokemon_for_showdown(p) for p in chosen["pokemon"]], chosen.get("name", "Meta Team")
        except Exception:
            pass

    sample_path = TEAMS_DIR / f"{fmt}.json"
    if sample_path.exists():
        try:
            with sample_path.open("r", encoding="utf-8") as f:
                raw = json.load(f)
            valid = [t for t in raw if isinstance(t.get("data"), list) and len(t["data"]) == 6]
            if valid:
                chosen = random.choice(valid[:30])
                return [_sanitize_pokemon_for_showdown(p) for p in chosen["data"]], chosen.get("name", "Sample Team")
        except Exception:
            pass

    gen = generate_live_teams(fmt, count=1, attempts=4, validate=False)
    if gen["teams"]:
        return [_sanitize_pokemon_for_showdown(p) for p in gen["teams"][0]["pokemon"]], gen["teams"][0]["name"]
    raise ValueError(f"No legal teams available for '{fmt}'.")


class _ArenaWorker:
    def __init__(self, session_id, format_id, bot_level, player_team, bot_team, bot_label, is_random=False, team_preview=False):
        self.session_id = session_id
        self.format_id = format_id
        self.bot_level = bot_level
        self.player_team = player_team
        self.bot_team = bot_team
        self.bot_label = bot_label
        self.is_random = bool(is_random)
        self.team_preview = bool(team_preview)
        self.saved = False
        self.coaching = None
        self.battle_id = None
        self.events = queue.Queue()
        self.state = None
        self.created_at = time.time()

        self.proc = popen_node_script(ARENA_SCRIPT, cwd=ROOT)
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

        self._send({
            "cmd": "start",
            "format": format_id,
            "botLevel": bot_level,
            "isRandom": self.is_random,
            "teamPreview": self.team_preview,
            "playerName": "Player",
            "botName": f"Bot ({bot_level.title()})",
            "playerTeam": player_team,
            "botTeam": bot_team,
        })

    def _send(self, obj):
        if self.proc.poll() is None and self.proc.stdin:
            self.proc.stdin.write(json.dumps(obj) + "\n")
            self.proc.stdin.flush()

    def _read_loop(self):
        try:
            for line in self.proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                    self.events.put(msg)
                except json.JSONDecodeError:
                    continue
        except Exception:
            pass

    def wait_state(self, timeout=8.0):
        deadline = time.time() + timeout
        last_err = None
        while time.time() < deadline:
            remaining = max(0.05, deadline - time.time())
            try:
                msg = self.events.get(timeout=remaining)
            except queue.Empty:
                break
            if msg.get("type") == "state":
                self.state = msg["state"]
                break
            elif msg.get("type") == "error":
                last_err = msg.get("message")
        # Drain any queued newer state updates quickly
        while True:
            try:
                msg = self.events.get_nowait()
                if msg.get("type") == "state":
                    self.state = msg["state"]
            except queue.Empty:
                break

        if self.state and self.state.get("status") == "finished" and not self.saved:
            self._finalize()

        return self._format_response(last_err)

    def _finalize(self):
        self.saved = True
        winner = self.state.get("winner", "")
        if winner == "Player":
            result = "win"
        elif winner == "tie":
            result = "tie"
        else:
            result = "loss"

        self.coaching = generate_coaching_report(
            self.state.get("turnHistory", []),
            result=result,
            bot_level=self.bot_level,
        )
        self.battle_id = save_battle_record(
            source="arena",
            format_id=self.format_id,
            result=result,
            turns=self.state.get("turn", 0),
            performance_score=self.coaching["performance_score"],
            bot_level=self.bot_level,
            opponent_label=self.bot_label,
            player_team=self.player_team,
            opponent_team=self.bot_team,
            coaching=self.coaching,
        )
        try:
            self._send({"cmd": "quit"})
        except Exception:
            pass

    def _format_response(self, last_err=None):
        st = self.state or {}
        p1_side = []
        for pk in st.get("p1Side", []):
            p1_side.append({**pk, "sprite": _sprite_slug(pk.get("species", ""))})
        p2_active = st.get("p2Active", "")
        p2_side_map = st.get("p2Side", {})
        p2_info = p2_side_map.get(p2_active, {"pct": 100, "status": ""})
        p2_party = [
            {"species": sp, "sprite": _sprite_slug(sp), **p2_side_map.get(sp, {"pct": 100, "status": ""})}
            for sp in st.get("p2TeamSeen", [])
        ]
        tp = st.get("teamPreview")
        team_preview_out = None
        if tp:
            team_preview_out = {
                "maxTeamSize": tp.get("maxTeamSize", 6),
                "p1": [{**pk, "sprite": _sprite_slug(pk.get("species", ""))} for pk in tp.get("p1", [])],
                "p2": [{**pk, "sprite": _sprite_slug(pk.get("species", ""))} for pk in tp.get("p2", [])],
            }
        return {
            "session_id": self.session_id,
            "format": self.format_id,
            "bot_level": self.bot_level,
            "bot_label": self.bot_label,
            "status": st.get("status", "active"),
            "turn": st.get("turn", 0),
            "winner": st.get("winner"),
            "weather": st.get("weather", ""),
            "terrain": st.get("terrain", ""),
            "trick_room": bool(st.get("trickRoom", False)),
            "p1_hazards": st.get("p1Hazards", []),
            "p2_hazards": st.get("p2Hazards", []),
            "p1_boosts": st.get("p1Boosts", {}),
            "p2_boosts": st.get("p2Boosts", {}),
            "p1_tera": st.get("p1Tera", ""),
            "p2_tera": st.get("p2Tera", ""),
            "p1_used_tera": bool(st.get("p1UsedTera", False)),
            "p2_used_tera": bool(st.get("p2UsedTera", False)),
            "p1_active_meta": st.get("p1ActiveMeta"),
            "p2_active_meta": st.get("p2ActiveMeta"),
            "team_preview": team_preview_out,
            "events": st.get("events", [])[-40:],
            "p1_active": st.get("p1Active", ""),
            "p1_sprite": _sprite_slug(st.get("p1Active", "")),
            "p2_active": p2_active,
            "p2_sprite": _sprite_slug(p2_active),
            "p2_hp": p2_info.get("pct", 100),
            "p2_status": p2_info.get("status", ""),
            "p2_party": p2_party,
            "p2_team_seen": st.get("p2TeamSeen", []),
            "p1_side": p1_side,
            "request": st.get("p1Request"),
            "recommendation": st.get("recommendation"),
            "log": st.get("log", [])[-60:],
            "error": last_err,
            "coaching": self.coaching,
            "battle_id": self.battle_id,
        }

    def act(self, action):
        self._send({"cmd": "act", "action": action})
        return self.wait_state(timeout=8.0)

    def close(self):
        try:
            self._send({"cmd": "quit"})
        except Exception:
            pass
        try:
            self.proc.terminate()
        except Exception:
            pass


def start_arena_battle(payload):
    raw_fmt = reg_norm_fmt(payload.get("format", "gen9ou"))
    fmt_info = reg_get_format(raw_fmt)
    if fmt_info and fmt_info.get("gameType") == "singles":
        fmt = fmt_info["id"]
        is_random = bool(fmt_info.get("isRandom"))
    else:
        fmt = _validate_format_id(raw_fmt)
        is_random = False

    bot_level = str(payload.get("bot_level", "balanced")).lower().strip()
    if bot_level not in BOT_LEVEL_IDS:
        bot_level = "balanced"

    if is_random:
        p_team, b_team, b_label = [], [], f"Random ({fmt_info['shortName']})"
    else:
        p_team, _ = _resolve_team(
            fmt if fmt in SUPPORTED_FORMATS else "gen9ou",
            payload.get("player_source", "random"),
            custom_team=payload.get("player_team"),
            paste=payload.get("player_paste", ""),
            sample_index=payload.get("player_sample_index", 0),
        )
        b_team, b_label = _resolve_team(
            fmt if fmt in SUPPORTED_FORMATS else "gen9ou",
            payload.get("bot_source", "random"),
            custom_team=payload.get("bot_team"),
            paste=payload.get("bot_paste", ""),
            sample_index=payload.get("bot_sample_index", 0),
        )

    session_id = str(uuid.uuid4())[:10]
    want_preview = bool(payload.get("team_preview", False)) and not is_random
    worker = _ArenaWorker(session_id, fmt, bot_level, p_team, b_team, b_label, is_random=is_random, team_preview=want_preview)
    with _SESSIONS_LOCK:
        # Clean up finished old sessions (keep memory low)
        stale = [sid for sid, w in _SESSIONS.items() if time.time() - w.created_at > 3600]
        for sid in stale:
            _SESSIONS.pop(sid).close()
        _SESSIONS[session_id] = worker

    return worker.wait_state(timeout=10.0)


def submit_arena_action(session_id, action):
    with _SESSIONS_LOCK:
        worker = _SESSIONS.get(session_id)
    if not worker:
        raise ValueError("Arena session not found or expired.")
    return worker.act(action)
