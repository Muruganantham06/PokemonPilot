"""Competitive Performance Tracker for PokémonPilot.

Aggregates ONLY verified battle records stored in SQLite (`battles` and
`pvp_matches`). Never fabricates matches, win rates, or progression curves.
Private by default.
"""

import json
import sqlite3
from collections import Counter, defaultdict

import engine.history_store as history_store
from engine.generator_service import _sprite_slug


def _connect():
    history_store.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(history_store.DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def get_performance_summary(format_filter="", account_username=""):
    """Return verified W/L/WR, format/team stats, Pokémon usage, lead success & timeline."""
    fmt_f = str(format_filter or "").strip().lower()
    user_f = str(account_username or "").strip().lower()

    conn = _connect()
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        battles = []
        if "battles" in tables:
            battles = [dict(r) for r in conn.execute("SELECT * FROM battles ORDER BY id ASC").fetchall()]
        pvp_rows = []
        if "pvp_matches" in tables:
            pvp_rows = [dict(r) for r in conn.execute("SELECT * FROM pvp_matches ORDER BY created_at ASC").fetchall()]
    finally:
        conn.close()

    total_games = 0
    wins = 0
    losses = 0
    ties = 0
    by_format = defaultdict(lambda: {"wins": 0, "losses": 0, "ties": 0, "total": 0})
    mon_usage = Counter()
    mon_wins = Counter()
    lead_games = Counter()
    lead_wins = Counter()
    timeline = []
    sources_used = set()

    for b in battles:
        fmt = str(b.get("format") or "unknown").lower()
        if fmt_f and fmt != fmt_f:
            continue
        res = str(b.get("result") or "").lower()
        if res not in ("win", "loss", "tie", "draw"):
            continue
        sources_used.add(str(b.get("source") or "local"))
        total_games += 1
        by_format[fmt]["total"] += 1
        won = res == "win"
        if won:
            wins += 1
            by_format[fmt]["wins"] += 1
        elif res == "loss":
            losses += 1
            by_format[fmt]["losses"] += 1
        else:
            ties += 1
            by_format[fmt]["ties"] += 1

        # Track real player team & lead if present
        try:
            pteam = json.loads(b.get("player_team_json") or "[]")
            if isinstance(pteam, list) and pteam:
                for i, m in enumerate(pteam):
                    sp = (m.get("species") or m.get("name") or "") if isinstance(m, dict) else str(m)
                    sp = sp.strip()
                    if not sp:
                        continue
                    mon_usage[sp] += 1
                    if won:
                        mon_wins[sp] += 1
                    if i == 0:
                        lead_games[sp] += 1
                        if won:
                            lead_wins[sp] += 1
        except Exception:
            pass

        timeline.append({
            "date": str(b.get("created_at") or "")[:10],
            "format": fmt,
            "result": "win" if won else ("loss" if res == "loss" else "tie"),
            "cumulative_wr": round((wins / total_games) * 100.0, 1),
            "source": str(b.get("source") or "local"),
        })

    # Include verified online PvP matches (filtered by username if supplied)
    for m in pvp_rows:
        fmt = str(m.get("format") or "unknown").lower()
        if fmt_f and fmt != fmt_f:
            continue
        p1u = str(m.get("p1_username") or "")
        p2u = str(m.get("p2_username") or "")
        if user_f and user_f not in (p1u.lower(), p2u.lower()):
            continue
        if not user_f:
            # Avoid double counting PvP unless scoped to a specific player account
            continue
        sources_used.add("online_pvp")
        total_games += 1
        by_format[fmt]["total"] += 1
        win_u = str(m.get("winner_username") or "").lower()
        if win_u == user_f:
            wins += 1
            by_format[fmt]["wins"] += 1
            r_tag = "win"
        elif win_u and win_u != user_f:
            losses += 1
            by_format[fmt]["losses"] += 1
            r_tag = "loss"
        else:
            ties += 1
            by_format[fmt]["ties"] += 1
            r_tag = "tie"
        timeline.append({
            "date": str(m.get("created_at") or "")[:10],
            "format": fmt,
            "result": r_tag,
            "cumulative_wr": round((wins / total_games) * 100.0, 1),
            "source": "online_pvp",
        })

    format_rows = [
        {
            "format": fmt,
            "total": d["total"],
            "wins": d["wins"],
            "losses": d["losses"],
            "ties": d["ties"],
            "win_rate": round((d["wins"] / d["total"]) * 100.0, 1) if d["total"] else None,
        }
        for fmt, d in sorted(by_format.items(), key=lambda kv: -kv[1]["total"])
    ]

    pokemon_rows = [
        {
            "species": sp,
            "sprite": _sprite_slug(sp),
            "games": cnt,
            "wins": mon_wins[sp],
            "win_rate": round((mon_wins[sp] / cnt) * 100.0, 1),
        }
        for sp, cnt in mon_usage.most_common(12)
    ]

    lead_rows = [
        {
            "species": sp,
            "sprite": _sprite_slug(sp),
            "games": cnt,
            "wins": lead_wins[sp],
            "win_rate": round((lead_wins[sp] / cnt) * 100.0, 1),
        }
        for sp, cnt in lead_games.most_common(8)
    ]

    return {
        "privacy": "Private local record — derived only from verified database battles.",
        "sources_used": sorted(sources_used),
        "format_filter": fmt_f or "all",
        "total_battles": total_games,
        "wins": wins,
        "losses": losses,
        "ties": ties,
        "win_rate": round((wins / total_games) * 100.0, 1) if total_games else None,
        "by_format": format_rows,
        "pokemon_usage": pokemon_rows,
        "lead_success": lead_rows,
        "timeline": timeline[-40:],
        "empty_note": (
            "No verified battle records logged yet. Play in Arena / Online PvP or save Replay Analyzer reports to populate real statistics."
            if total_games == 0 else None
        ),
    }
