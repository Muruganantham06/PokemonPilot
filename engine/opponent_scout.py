"""Public Opponent Scouting System for PokémonPilot.

Accepts a public Pokémon Showdown username, public replay links, or pasted
battle logs. STRICTLY separates CONFIRMED battle observations from ESTIMATED
statistical tendencies. Never accesses private battles or bypasses Showdown privacy.
"""

import re
from collections import Counter

import requests

from engine.battle_assistant import _clean_species_name
from engine.generator_service import _sprite_slug
from engine.replay_analyzer import fetch_replay_log

USERNAME_SAFE_RE = re.compile(r"^[A-Za-z0-9 _.\-]{1,25}$")
REPLAY_ID_RE = re.compile(r"replay\.pokemonshowdown\.com/([A-Za-z0-9\-]+)")
HEADERS = {"User-Agent": "PokemonPilot/1.0 (public replay scouting)"}


def _parse_single_log(raw_log, target_user=""):
    """Extract confirmed public observations for target_user (or both sides if blank)."""
    lines = [ln.strip() for ln in str(raw_log or "").splitlines() if ln.strip()]
    players = {}
    fmt = ""
    sides = {"p1": {"species": set(), "lead": "", "moves": Counter(), "items": set(), "abilities": set(), "switches": 0},
             "p2": {"species": set(), "lead": "", "moves": Counter(), "items": set(), "abilities": set(), "switches": 0}}
    active_by_slot = {}
    winner = ""
    t_low = str(target_user or "").strip().lower()

    for ln in lines:
        if not ln.startswith("|"):
            continue
        parts = ln.split("|")
        cmd = parts[1] if len(parts) > 1 else ""

        if cmd == "player" and len(parts) >= 4 and parts[2] in ("p1", "p2"):
            players[parts[2]] = parts[3].strip()
        elif cmd == "tier" and len(parts) >= 3:
            fmt = parts[2].strip()
        elif cmd == "poke" and len(parts) >= 4 and parts[2] in ("p1", "p2"):
            sp = _clean_species_name(parts[3])
            if sp:
                sides[parts[2]]["species"].add(sp)
        elif cmd in ("switch", "drag") and len(parts) >= 4:
            slot = parts[2].split(":")[0][:2]
            if slot in ("p1", "p2"):
                sp = _clean_species_name(parts[3])
                if sp:
                    sides[slot]["species"].add(sp)
                    if not sides[slot]["lead"]:
                        sides[slot]["lead"] = sp
                    if active_by_slot.get(slot) and active_by_slot[slot] != sp:
                        sides[slot]["switches"] += 1
                    active_by_slot[slot] = sp
        elif cmd == "move" and len(parts) >= 4:
            slot = parts[2].split(":")[0][:2]
            if slot in ("p1", "p2"):
                mv = parts[3].strip()
                sp = active_by_slot.get(slot, "Unknown")
                if mv:
                    sides[slot]["moves"][(sp, mv)] += 1
        elif cmd == "-item" and len(parts) >= 4:
            slot = parts[2].split(":")[0][:2]
            if slot in ("p1", "p2"):
                sides[slot]["items"].add((active_by_slot.get(slot, "Unknown"), parts[3].strip()))
        elif cmd == "-ability" and len(parts) >= 4:
            slot = parts[2].split(":")[0][:2]
            if slot in ("p1", "p2"):
                sides[slot]["abilities"].add((active_by_slot.get(slot, "Unknown"), parts[3].strip()))
        elif cmd == "win" and len(parts) >= 3:
            winner = parts[2].strip()

    chosen_side = None
    if t_low:
        for side_k, pname in players.items():
            if pname.lower() == t_low or t_low in pname.lower():
                chosen_side = side_k
                break
    if not chosen_side:
        chosen_side = "p1" if sides["p1"]["species"] else "p2"

    s = sides[chosen_side]
    return {
        "format": fmt,
        "player": players.get(chosen_side, target_user or chosen_side),
        "won": bool(winner and players.get(chosen_side, "").lower() == winner.lower()),
        "species": sorted(s["species"]),
        "lead": s["lead"],
        "moves": list(s["moves"].items()),
        "items": list(s["items"]),
        "abilities": list(s["abilities"]),
        "switches": s["switches"],
    }


def fetch_public_replays_for_user(username, limit=5):
    """Query ONLY public Pokémon Showdown replays via official search.json endpoint."""
    clean = str(username or "").strip()
    if not USERNAME_SAFE_RE.match(clean):
        raise ValueError("Invalid Pokémon Showdown username.")
    limit = max(1, min(10, int(limit or 5)))
    resp = requests.get(
        "https://replay.pokemonshowdown.com/search.json",
        params={"user": clean},
        headers=HEADERS,
        timeout=12,
    )
    resp.raise_for_status()
    rows = resp.json() if isinstance(resp.json(), list) else []
    logs = []
    for row in rows[:limit]:
        rid = str(row.get("id") or "").strip()
        if not re.match(r"^[A-Za-z0-9\-]+$", rid):
            continue
        url = f"https://replay.pokemonshowdown.com/{rid}"
        try:
            raw_log, _ = fetch_replay_log(url)
            logs.append({"id": rid, "url": url, "log": raw_log})
        except Exception:
            continue
    return logs


def scout_opponent(username="", replay_urls=None, raw_logs=None, fetch_limit=5):
    """Build an honest public-data scouting report distinguishing CONFIRMED vs ESTIMATED info."""
    target = str(username or "").strip()
    collected = []
    errors = []

    for txt in (raw_logs or []):
        if str(txt or "").strip():
            collected.append({"id": "pasted", "url": None, "log": str(txt)})

    for url in (replay_urls or []):
        u = str(url or "").strip()
        if not u:
            continue
        try:
            raw_log, rid = fetch_replay_log(u)
            collected.append({"id": rid, "url": f"https://replay.pokemonshowdown.com/{rid}", "log": raw_log})
        except Exception as exc:
            errors.append(f"Could not fetch {u}: {exc}")

    if target and not collected:
        try:
            collected.extend(fetch_public_replays_for_user(target, limit=fetch_limit))
        except Exception as exc:
            errors.append(f"Public replay lookup failed for '{target}': {exc}")

    if not collected:
        return {
            "target": target or "Unknown",
            "replays_analyzed": 0,
            "privacy_notice": "Uses public Showdown replays and user-pasted logs only. Private battles are never accessed.",
            "errors": errors or ["No public replays or battle logs provided."],
            "confirmed_observations": None,
            "estimated_tendencies": None,
        }

    mon_freq = Counter()
    lead_freq = Counter()
    move_freq = Counter()
    item_freq = Counter()
    ab_freq = Counter()
    fmt_freq = Counter()
    total_switches = 0
    wins = 0

    for rec in collected:
        parsed = _parse_single_log(rec["log"], target_user=target)
        if parsed["format"]:
            fmt_freq[parsed["format"]] += 1
        if parsed["won"]:
            wins += 1
        total_switches += parsed["switches"]
        if parsed["lead"]:
            lead_freq[parsed["lead"]] += 1
        for sp in parsed["species"]:
            mon_freq[sp] += 1
        for (sp, mv), cnt in parsed["moves"]:
            move_freq[(sp, mv)] += cnt
        for sp, it in parsed["items"]:
            item_freq[(sp, it)] += 1
        for sp, ab in parsed["abilities"]:
            ab_freq[(sp, ab)] += 1

    n = len(collected)
    avg_sw = round(total_switches / max(1, n), 1)
    # Honest switching style estimate
    if n < 2:
        switch_style = "Insufficient sample (fewer than 2 replays)"
    elif avg_sw >= 12:
        switch_style = "High switching / pivot-heavy tendency (estimated)"
    elif avg_sw >= 6:
        switch_style = "Balanced switching tendency (estimated)"
    else:
        switch_style = "Aggressive / low-switch tendency (estimated)"

    return {
        "target": target or "Opponent",
        "replays_analyzed": n,
        "source_urls": [c["url"] for c in collected if c.get("url")],
        "formats_seen": [{"format": f, "count": c} for f, c in fmt_freq.most_common(5)],
        "win_record_in_sample": {"wins": wins, "losses": n - wins, "sample_size": n},
        "privacy_notice": "Uses public Showdown replays and user-pasted logs only. Hidden teams/unrevealed moves are NEVER claimed.",
        "errors": errors,
        "confirmed_observations": {
            "label": "CONFIRMED FROM PUBLIC LOGS",
            "frequently_used_pokemon": [
                {"species": sp, "sprite": _sprite_slug(sp), "appearances": cnt, "pct": round((cnt / n) * 100, 1)}
                for sp, cnt in mon_freq.most_common(12)
            ],
            "common_leads": [
                {"species": sp, "sprite": _sprite_slug(sp), "count": cnt, "pct": round((cnt / n) * 100, 1)}
                for sp, cnt in lead_freq.most_common(6)
            ],
            "repeated_moves": [
                {"species": sp, "move": mv, "uses": cnt}
                for (sp, mv), cnt in move_freq.most_common(14)
            ],
            "revealed_items": [
                {"species": sp, "item": it, "count": cnt}
                for (sp, it), cnt in item_freq.most_common(10)
            ],
            "revealed_abilities": [
                {"species": sp, "ability": ab, "count": cnt}
                for (sp, ab), cnt in ab_freq.most_common(10)
            ],
        },
        "estimated_tendencies": {
            "label": "STATISTICAL ESTIMATE (NOT GUARANTEED)",
            "avg_switches_per_game": avg_sw,
            "switching_pattern": switch_style,
            "archetype_hint": (
                "Small sample — do not assume future teams match past replays."
                if n < 3 else
                f"Observed across {n} public replay(s); treat recurring leads & cores as likely tendencies, not certainties."
            ),
        },
    }
