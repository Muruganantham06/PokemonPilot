import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "pokemonpilot_history.db"

_DB_LOCK = threading.Lock()


def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS battles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            source TEXT NOT NULL,
            format TEXT NOT NULL,
            bot_level TEXT,
            opponent_label TEXT,
            result TEXT NOT NULL,
            turns INTEGER NOT NULL DEFAULT 0,
            performance_score INTEGER NOT NULL DEFAULT 0,
            player_team_json TEXT,
            opponent_team_json TEXT,
            coaching_json TEXT
        )
    """)
    conn.commit()
    return conn


def save_battle_record(
    source,
    format_id,
    result,
    turns,
    performance_score,
    bot_level="",
    opponent_label="",
    player_team=None,
    opponent_team=None,
    coaching=None,
):
    with _DB_LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                """
                INSERT INTO battles (
                    created_at, source, format, bot_level, opponent_label,
                    result, turns, performance_score, player_team_json,
                    opponent_team_json, coaching_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now(timezone.utc).isoformat(),
                    str(source or "arena"),
                    str(format_id or "gen9ou"),
                    str(bot_level or ""),
                    str(opponent_label or ""),
                    str(result or "tie"),
                    int(turns or 0),
                    int(performance_score or 0),
                    json.dumps(player_team or []),
                    json.dumps(opponent_team or []),
                    json.dumps(coaching or {}),
                ),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_battles(limit=50):
    limit = max(1, min(200, int(limit or 50)))
    with _DB_LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                """
                SELECT id, created_at, source, format, bot_level, opponent_label,
                       result, turns, performance_score, coaching_json
                FROM battles
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            out = []
            for r in rows:
                coaching = {}
                try:
                    coaching = json.loads(r["coaching_json"] or "{}")
                except json.JSONDecodeError:
                    pass
                out.append({
                    "id": r["id"],
                    "created_at": r["created_at"],
                    "source": r["source"],
                    "format": r["format"],
                    "bot_level": r["bot_level"],
                    "opponent_label": r["opponent_label"],
                    "result": r["result"],
                    "turns": r["turns"],
                    "performance_score": r["performance_score"],
                    "mistakes": coaching.get("counts", {}).get("mistake", 0),
                    "suboptimal": coaching.get("counts", {}).get("suboptimal", 0),
                    "excellent": coaching.get("counts", {}).get("excellent", 0),
                })
            return out
        finally:
            conn.close()


def get_battle_detail(battle_id):
    with _DB_LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM battles WHERE id = ?", (int(battle_id),)).fetchone()
            if not row:
                return None
            return {
                "id": row["id"],
                "created_at": row["created_at"],
                "source": row["source"],
                "format": row["format"],
                "bot_level": row["bot_level"],
                "opponent_label": row["opponent_label"],
                "result": row["result"],
                "turns": row["turns"],
                "performance_score": row["performance_score"],
                "player_team": json.loads(row["player_team_json"] or "[]"),
                "opponent_team": json.loads(row["opponent_team_json"] or "[]"),
                "coaching": json.loads(row["coaching_json"] or "{}"),
            }
        finally:
            conn.close()


def get_training_stats():
    with _DB_LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT result, bot_level, performance_score, coaching_json FROM battles").fetchall()
            total = len(rows)
            wins = sum(1 for r in rows if r["result"] == "win")
            losses = sum(1 for r in rows if r["result"] in ("loss", "forfeit"))
            ties = total - wins - losses
            avg_score = round(sum(r["performance_score"] for r in rows) / total) if total else 0

            by_level = {}
            mistake_tags = {}
            for r in rows:
                lvl = r["bot_level"] or "balanced"
                if lvl not in by_level:
                    by_level[lvl] = {"level": lvl, "wins": 0, "losses": 0, "total": 0, "score_sum": 0}
                by_level[lvl]["total"] += 1
                by_level[lvl]["score_sum"] += r["performance_score"]
                if r["result"] == "win":
                    by_level[lvl]["wins"] += 1
                elif r["result"] in ("loss", "forfeit"):
                    by_level[lvl]["losses"] += 1

                try:
                    c = json.loads(r["coaching_json"] or "{}")
                    for tag in c.get("recurring_tags", []):
                        mistake_tags[tag] = mistake_tags.get(tag, 0) + 1
                except json.JSONDecodeError:
                    pass

            level_stats = []
            for lvl in ("low", "balanced", "high", "expert"):
                d = by_level.get(lvl)
                if d:
                    level_stats.append({
                        "level": lvl,
                        "total": d["total"],
                        "wins": d["wins"],
                        "losses": d["losses"],
                        "win_rate": round((d["wins"] / max(d["total"], 1)) * 100, 1),
                        "avg_score": round(d["score_sum"] / max(d["total"], 1)),
                    })

            top_mistakes = sorted(mistake_tags.items(), key=lambda x: -x[1])[:5]
            return {
                "total_battles": total,
                "wins": wins,
                "losses": losses,
                "ties": ties,
                "win_rate": round((wins / total) * 100, 1) if total else 0.0,
                "avg_performance_score": avg_score,
                "by_difficulty": level_stats,
                "common_mistakes": [{"tag": k, "count": v} for k, v in top_mistakes],
            }
        finally:
            conn.close()
