"""Centralized Competitive Intelligence Engine for PokémonPilot.

Provides one format-isolated, provenance-tracked facade over Pokémon Showdown
data, format rules, Smogon usage statistics, historical snapshots, and dynamic
item/move recommendations. Never fabricates unavailable statistics or trends.
"""

import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from engine.battle_assistant import _get_moves_index
from engine.data_engine import get_learnset, normalize_key as _de_norm
from engine.data_updater import get_update_status
from engine.format_registry import get_format, get_format_rules, normalize_format_id
from engine.fuzzy_search import score_match as fuzzy_score_match
from engine.generator_service import _get_dex_index, _normalize_key, _sprite_slug
from engine.team_analyzer import (
    HAZARD_MOVES,
    PIVOT_MOVES,
    PRIORITY_MOVES,
    RECOVERY_MOVES,
    REMOVAL_MOVES,
    SETUP_MOVES,
    SPEED_CONTROL_MOVES,
    STATUS_MOVES,
)
from engine.team_evaluator import get_multiplier

ROOT = Path(__file__).resolve().parent.parent
STATS_DIR = ROOT / "data" / "competitive" / "stats"
SNAPSHOT_DIR = ROOT / "data" / "competitive" / "snapshots"
ITEM_SPRITES_FILE = ROOT / "data" / "item-sprites.json"
ITEM_FLAGS_FILE = ROOT / "data" / "item-flags.json"
CHART_FILE = ROOT / "data" / "type-chart-gen9.json"

ALL_TYPES = [
    "Normal", "Fire", "Water", "Electric", "Grass", "Ice",
    "Fighting", "Poison", "Ground", "Flying", "Psychic", "Bug",
    "Rock", "Ghost", "Dragon", "Dark", "Steel", "Fairy",
]

_CACHE = {
    "stats": {},
    "item_sprites": None,
    "item_flags": None,
    "chart": None,
}

ITEM_PROFILES = {
    "leftovers": {
        "role": "Defensive Longevity",
        "purpose": "Restores 1/16 max HP at the end of every turn.",
        "pros": ["Free passive recovery over long games", "Helps offset chip damage and Sandstorm"],
        "cons": ["No immediate damage or speed boost", "Vulnerable to Knock Off"],
    },
    "heavy-duty boots": {
        "role": "Hazard Mitigation",
        "purpose": "Prevents all entry hazard damage and effects on switch-in.",
        "pros": ["Crucial for Stealth Rock-weak Pokémon and pivots", "Eliminates passive chip on repeated entries"],
        "cons": ["Lower damage/recovery than Life Orb or Leftovers", "Loses effect if Knocked Off"],
    },
    "choice band": {
        "role": "Physical Wallbreaker",
        "purpose": "Boosts Physical Attack by 1.5× at the cost of locking into one move.",
        "pros": ["Huge immediate breaking power without needing setup", "Forces switches and punishes passive cores"],
        "cons": ["Move-lock invites setup sweepers or immunities", "Requires sharper prediction"],
    },
    "choice specs": {
        "role": "Special Wallbreaker",
        "purpose": "Boosts Special Attack by 1.5× at the cost of locking into one move.",
        "pros": ["Massive immediate special pressure", "Breaks bulky cores with strong STAB moves"],
        "cons": ["Move-lock risks giving free turns to checks", "Prediction-dependent against immunities"],
    },
    "choice scarf": {
        "role": "Speed Control / Revenge Killer",
        "purpose": "Boosts Speed by 1.5× at the cost of locking into one move.",
        "pros": ["Outspeeds faster threats and +1 sweepers", "Provides late-game cleaning and emergency checks"],
        "cons": ["No extra power boost", "Locking into weak/resisted moves loses momentum"],
    },
    "life orb": {
        "role": "Flexible Wallbreaker / Sweeper",
        "purpose": "Boosts attack damage by 1.3× with 10% max HP recoil per attack.",
        "pros": ["Strong power boost with full move-switching freedom", "Pairs well with Magic Guard or recovery"],
        "cons": ["Recoil shortens longevity", "Compounds with hazard chip"],
    },
    "rocky helmet": {
        "role": "Physical Punisher",
        "purpose": "Deals 1/6 max HP damage to attackers making contact.",
        "pros": ["Punishes U-turn, Flip Turn, and multi-hit contact moves", "Generates passive chip without clicking attacks"],
        "cons": ["Does nothing against special or non-contact hits", "No recovery on its own"],
    },
    "assault vest": {
        "role": "Special Tank",
        "purpose": "Boosts Special Defense by 1.5× while disabling status moves.",
        "pros": ["Turns bulky attackers into reliable special checks", "No move-lock penalty"],
        "cons": ["Cannot use recovery, setup, or utility status moves", "Still exposed to physical hits"],
    },
    "focus sash": {
        "role": "Guaranteed Survival / Lead",
        "purpose": "Survives one KO hit from full HP with 1 HP remaining (single-use).",
        "pros": ["Guarantees a hazard lead turn or counter-hit", "Stops fast OHKO sweeps"],
        "cons": ["Broken immediately by Stealth Rock, Spikes, or weather chip", "Single-use only"],
    },
    "eviolite": {
        "role": "Bulky NFE / Little Cup Anchor",
        "purpose": "Boosts Defense and Special Defense by 1.5× for unevolved Pokémon.",
        "pros": ["Dramatically increases bulk on both sides", "Staple defensive item in Little Cup and NFE"],
        "cons": ["No effect on fully evolved Pokémon", "Heavily punished by Knock Off"],
    },
    "black sludge": {
        "role": "Poison-type Longevity",
        "purpose": "Restores 1/16 max HP per turn for Poison types; damages others.",
        "pros": ["Same healing as Leftovers", "Punishes Trick/Switcheroo users without Poison typing"],
        "cons": ["Becomes a liability if Terastallizing out of Poison type", "Vulnerable to Knock Off"],
    },
    "booster energy": {
        "role": "One-Time Sweeper / Cleaner",
        "purpose": "Triggers Protosynthesis or Quark Drive immediately upon switch-in.",
        "pros": ["Instant +30% offensive stat or +50% Speed boost", "No move-lock and cannot be Knocked Off once consumed"],
        "cons": ["Consumed permanently if forced out", "Encourages careful mid-game preservation"],
    },
    "sitrus berry": {
        "role": "Emergency Recovery",
        "purpose": "Restores 25% max HP once when HP falls to 50% or below.",
        "pros": ["Immediate burst healing after Belly Drum or big hits", "Great in Doubles/VGC burst trades"],
        "cons": ["Single-use", "Weakened by Unnerve/Knock Off/Incinerate"],
    },
    "berry juice": {
        "role": "Little Cup Recovery",
        "purpose": "Restores 20 HP once when HP falls to 50% or below.",
        "pros": ["Virtually a full heal at Level 5", "Crucial tempo item in Little Cup"],
        "cons": ["Single-use", "Often restricted or banned depending on the specific LC Cup"],
    },
}

LEARNING_CONCEPTS = [
    {
        "id": "archetypes",
        "title": "Team Archetypes",
        "summary": "Your team's overall tempo and win condition (Hyper Offense, Offense, Balance, Bulky Offense, Stall, Weather, Trick Room).",
        "tip": "Make sure all six slots advance the same plan—mixing passive walls into Hyper Offense wastes momentum.",
    },
    {
        "id": "offensive_synergy",
        "title": "Offensive Synergy",
        "summary": "Teammates weakening each other's shared defensive checks so one can break through and another can sweep.",
        "tip": "Pair a wallbreaker (Choice Band/Specs/Life Orb) with a fast cleaner or setup sweeper that shares similar checks.",
    },
    {
        "id": "defensive_synergy",
        "title": "Defensive Synergy",
        "summary": "Covering teammates' type weaknesses and balancing Physical vs. Special bulk so opponents cannot spam one move.",
        "tip": "Avoid stacking 3+ weaknesses to key offensive types like Ground, Ghost, Fairy, or Ice without reliable checks/immunities.",
    },
    {
        "id": "speed_control",
        "title": "Speed Control",
        "summary": "Tools that manage turn order: naturally fast threats, Choice Scarf, priority moves, Sticky Web, Tailwind, Thunder Wave, or Trick Room.",
        "tip": "Even bulky Balance teams need at least one answer to boosted sweepers (priority or Scarf).",
    },
    {
        "id": "hazards",
        "title": "Entry Hazards & Removal",
        "summary": "Stealth Rock, Spikes, and Toxic Spikes punish every switch; Rapid Spin, Defog, Mortal Spin, and Tidy Up clear them.",
        "tip": "If your team lacks removal, compensate with Heavy-Duty Boots on Stealth Rock-weak pivots.",
    },
    {
        "id": "pivoting",
        "title": "Pivoting & Momentum",
        "summary": "U-turn, Volt Switch, Flip Turn, Parting Shot, and Chilly Reception bring fragile attackers in safely while forcing chip.",
        "tip": "Slow pivots protect frail wallbreakers by absorbing the hit before switching them in.",
    },
    {
        "id": "setup",
        "title": "Setup & Counter-Setup",
        "summary": "Moves like Swords Dance, Nasty Plot, Dragon Dance, and Calm Mind convert free turns into game-ending threats.",
        "tip": "Always carry ways to stop opposing setup (fast revenge killer, Haze/Phazing, Encore, or Unaware).",
    },
    {
        "id": "prediction",
        "title": "Risk-Reward Prediction",
        "summary": "Choosing the move that covers the most plausible opponent responses rather than gambling on a single hard read.",
        "tip": "Click the safe high-value middle ground when ahead; take calculated risks only when falling behind.",
    },
    {
        "id": "win_conditions",
        "title": "Win Conditions",
        "summary": "The concrete end-state that wins the game (e.g., removing their Steel-type so your Scarf/Setup sweeper cleans).",
        "tip": "Identify your win condition at Team Preview and protect the exact HP/item of that Pokémon.",
    },
    {
        "id": "matchup_management",
        "title": "Matchup Management",
        "summary": "Recognizing bad matchups early and trading expendable slots for chip damage that opens up your best counterplay.",
        "tip": "Never claim a team has zero bad matchups—know which threats are handled reliably vs. conditionally.",
    },
]


def _get_chart():
    if _CACHE["chart"] is None:
        with CHART_FILE.open("r", encoding="utf-8") as f:
            _CACHE["chart"] = json.load(f)
    return _CACHE["chart"]


def _get_item_sprites():
    if _CACHE["item_sprites"] is None:
        if ITEM_SPRITES_FILE.exists():
            with ITEM_SPRITES_FILE.open("r", encoding="utf-8") as f:
                _CACHE["item_sprites"] = json.load(f)
        else:
            _CACHE["item_sprites"] = {}
    return _CACHE["item_sprites"]


def _get_item_flags():
    if _CACHE["item_flags"] is None:
        if ITEM_FLAGS_FILE.exists():
            with ITEM_FLAGS_FILE.open("r", encoding="utf-8") as f:
                _CACHE["item_flags"] = json.load(f)
        else:
            _CACHE["item_flags"] = {}
    return _CACHE["item_flags"]


def get_item_icon_num(item_name):
    """Return official Pokémon Showdown item sprite index, or None if unavailable."""
    if not item_name:
        return None
    sprites = _get_item_sprites()
    k = str(item_name).lower().strip()
    if k in sprites:
        return sprites[k]
    nk = _normalize_key(item_name)
    return sprites.get(nk)


def _is_item_legal(item_name, rule_flags):
    if not item_name:
        return True
    if rule_flags.get("allowItems", True) is False:
        return False
    flags = _get_item_flags().get(str(item_name).lower().strip()) or _get_item_flags().get(_normalize_key(item_name)) or {}
    if flags.get("megaStone") and not rule_flags.get("allowMega", False):
        return False
    if flags.get("zMove") and not rule_flags.get("allowZMoves", False):
        return False
    if flags.get("nonstandard") == "Past" and not rule_flags.get("allowPast", False):
        # Allow Past items only in NatDex / past gens where rules permit
        if not rule_flags.get("isNatDex", False):
            return False
    return True


def _load_raw_stats(format_id):
    fmt = normalize_format_id(format_id)
    if fmt in _CACHE["stats"]:
        return _CACHE["stats"][fmt]
    path = STATS_DIR / f"{fmt}.json"
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()
    entry = {"data": data, "file_mtime": mtime, "path": str(path)}
    _CACHE["stats"][fmt] = entry
    return entry


def _list_stats_snapshots(format_id):
    fmt = normalize_format_id(format_id)
    snap_dir = SNAPSHOT_DIR / fmt
    if not snap_dir.exists():
        return []
    files = sorted(snap_dir.glob("stats_*.json"))
    out = []
    for fp in files:
        m = re.search(r"stats_(\d{8})_(\d{6})\.json$", fp.name)
        ts = None
        if m:
            try:
                ts = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).isoformat()
            except Exception:
                ts = None
        out.append({"path": fp, "name": fp.name, "timestamp": ts})
    return out


def _usage_val(rec):
    u = (rec or {}).get("usage")
    if isinstance(u, dict):
        return float(u.get("weighted", u.get("real", u.get("raw", 0))) or 0)
    return float(u or 0)


def _format_provenance(fmt):
    fmt_info = get_format(fmt) or {"id": fmt, "name": fmt, "gen": 9, "gameType": "singles"}
    raw_entry = _load_raw_stats(fmt)
    upd = get_update_status().get("formats", {}).get(fmt, {})
    updated_at = upd.get("completed_at") or upd.get("updated_at") or (raw_entry["file_mtime"] if raw_entry else None)
    collection_date = updated_at[:10] if updated_at else None
    snaps = _list_stats_snapshots(fmt)
    sample_size = int((raw_entry["data"].get("battles") or 0)) if raw_entry else 0
    return {
        "source": "data.pkmn.cc (Smogon Ladder Usage Statistics) + Pokémon Showdown Data",
        "format": fmt,
        "format_label": fmt_info.get("name", fmt),
        "generation": int(fmt_info.get("gen") or 9),
        "game_type": fmt_info.get("gameType") or "singles",
        "collection_date": collection_date,
        "updated_at": updated_at,
        "sample_size": sample_size,
        "stats_available": raw_entry is not None,
        "snapshot_count": len(snaps),
        "has_history": len(snaps) >= 2,
        "isolation_notice": f"Strictly isolated to {fmt_info.get('name', fmt)} (Gen {fmt_info.get('gen', 9)}). Never mixed with other formats.",
    }


def get_format_snapshot(format_id="gen9ou"):
    """Return centralized provenance metadata and summary metrics for a single format."""
    fmt = normalize_format_id(format_id)
    prov = _format_provenance(fmt)
    raw_entry = _load_raw_stats(fmt)
    if not raw_entry:
        return {
            **prov,
            "species_tracked": 0,
            "top_pokemon": [],
            "metagame_tags": [],
            "missing_data_notes": ["No downloaded Smogon usage statistics file exists for this format yet."],
        }
    raw = raw_entry["data"]
    pokes = raw.get("pokemon") or {}
    ranked = sorted(pokes.items(), key=lambda kv: -_usage_val(kv[1]))
    top = [
        {
            "name": name,
            "sprite": _sprite_slug(name),
            "usage_pct": round(_usage_val(rec) * 100.0, 2),
        }
        for name, rec in ranked[:20]
    ]
    tags = [
        {"tag": k, "pct": round(float(v) * 100.0, 1)}
        for k, v in sorted((raw.get("metagame") or {}).get("tags", {}).items(), key=lambda kv: -float(kv[1]))[:12]
    ]
    missing = []
    if len(pokes) == 0:
        missing.append("No species usage entries in stats file.")
    if not tags:
        missing.append("Metagame archetype tags not reported for this format.")
    if prov["snapshot_count"] < 2:
        missing.append("Fewer than 2 historical snapshots — rising/declining trend comparison is unavailable.")
    return {
        **prov,
        "species_tracked": len(pokes),
        "top_pokemon": top,
        "metagame_tags": tags,
        "missing_data_notes": missing,
    }


def _top_pct_list(mapping, top_n=8, scale_total=False):
    if not isinstance(mapping, dict) or not mapping:
        return []
    cleaned = [(k, max(0.0, float(v or 0))) for k, v in mapping.items() if k and str(k).lower() != "nothing"]
    if not cleaned:
        return []
    cleaned.sort(key=lambda kv: -kv[1])
    total = sum(v for _, v in cleaned) if scale_total else 1.0
    if total <= 0:
        total = 1.0
    return [{"name": k, "pct": round((v / total) * 100.0, 2)} for k, v in cleaned[:top_n]]


def _fuzzy_sim(query, candidate):
    """Return normalized similarity in [0.0, 1.0] where higher is better (tier 0 exact > tier 3 typo)."""
    res = fuzzy_score_match(query, candidate)
    if isinstance(res, tuple) and len(res) >= 2:
        tier = int(res[0])
        sim = float(res[1])
        # Higher combined score is better: exact (tier 0) beats typo (tier 3)
        return max(0.0, min(1.0, sim - tier * 0.08))
    return 0.0


def resolve_species_name(species_query, format_id="gen9ou"):
    """Resolve species name with typo-tolerant fuzzy matching. Returns (canonical, corrected_from)."""
    raw = str(species_query or "").strip()
    if not raw:
        return "", None
    dex = _get_dex_index()
    k = _normalize_key(raw)
    if k in dex:
        return dex[k].get("name") or raw, None
    # Try fuzzy match over dex species
    best = (0.0, "")
    for dk, info in dex.items():
        nm = info.get("name") or dk
        sc = _fuzzy_sim(raw, nm)
        if sc > best[0]:
            best = (sc, nm)
    if best[0] >= 0.45 and best[1]:
        return best[1], raw
    return raw, None


def get_species_intel(format_id, species):
    """Return full, honest competitive intelligence for one Pokémon in one isolated format."""
    fmt = normalize_format_id(format_id)
    prov = _format_provenance(fmt)
    canon, corrected_from = resolve_species_name(species, fmt)
    dex = _get_dex_index()
    d_info = dex.get(_normalize_key(canon), {})
    raw_entry = _load_raw_stats(fmt)
    pokes = (raw_entry["data"].get("pokemon") or {}) if raw_entry else {}
    rec = pokes.get(canon)
    if not rec:
        nk = _normalize_key(canon)
        for sp_k, sp_v in pokes.items():
            if _normalize_key(sp_k) == nk:
                rec = sp_v
                canon = sp_k
                break

    if not rec:
        return {
            **prov,
            "species": canon,
            "corrected_from": corrected_from,
            "sprite": _sprite_slug(canon),
            "types": d_info.get("types") or [],
            "baseStats": d_info.get("baseStats") or {},
            "in_usage_stats": False,
            "notice": f"No Smogon ladder usage record found for {canon} in {prov['format_label']}. Base Pokémon data shown honestly.",
            "usage_pct": None,
            "lead_pct": None,
            "abilities": [],
            "items": [],
            "moves": [],
            "spreads": [],
            "natures": [],
            "tera_types": [],
            "teammates": [],
            "counters": [],
        }

    spreads_raw = _top_pct_list(rec.get("spreads"), top_n=8, scale_total=True)
    nature_totals = Counter()
    for sp_str, wt in (rec.get("spreads") or {}).items():
        if ":" in str(sp_str):
            nat = str(sp_str).split(":", 1)[0]
            nature_totals[nat] += max(0.0, float(wt or 0))
    nat_sum = sum(nature_totals.values()) or 1.0
    natures = [{"name": n, "pct": round((w / nat_sum) * 100.0, 2)} for n, w in nature_totals.most_common(6)]

    items_out = []
    for it in _top_pct_list(rec.get("items"), top_n=10, scale_total=True):
        it["icon_num"] = get_item_icon_num(it["name"])
        items_out.append(it)

    allow_tera = bool(((get_format_rules(fmt) or {}).get("rules") or {}).get("allowTera", False))
    lead_raw = rec.get("lead")
    lead_pct = None
    if isinstance(lead_raw, dict):
        lead_pct = round(float(lead_raw.get("usage", lead_raw.get("weighted", 0)) or 0) * 100.0, 2)
    elif isinstance(lead_raw, (int, float)):
        lead_pct = round(float(lead_raw) * 100.0, 2)

    counters_raw = rec.get("counters") or {}
    counters = []
    if isinstance(counters_raw, dict):
        for cname, cvals in sorted(
            counters_raw.items(),
            key=lambda kv: -(kv[1][1] if isinstance(kv[1], list) and len(kv[1]) > 1 else 0),
        )[:8]:
            if isinstance(cvals, list) and len(cvals) >= 2:
                counters.append({
                    "name": cname,
                    "sprite": _sprite_slug(cname),
                    "score": round(float(cvals[1]) * 100.0, 1),
                })

    return {
        **prov,
        "species": canon,
        "corrected_from": corrected_from,
        "sprite": _sprite_slug(canon),
        "types": d_info.get("types") or [],
        "baseStats": d_info.get("baseStats") or {},
        "in_usage_stats": True,
        "usage_pct": round(_usage_val(rec) * 100.0, 2),
        "lead_pct": lead_pct,
        "viability": rec.get("viability", [None])[0] if isinstance(rec.get("viability"), list) and rec.get("viability") else None,
        "abilities": _top_pct_list(rec.get("abilities"), top_n=5, scale_total=True),
        "items": items_out,
        "moves": _top_pct_list(rec.get("moves"), top_n=12, scale_total=True),
        "spreads": spreads_raw,
        "natures": natures,
        "tera_types": _top_pct_list(rec.get("teraTypes"), top_n=6, scale_total=True) if allow_tera else [],
        "teammates": [
            {**t, "sprite": _sprite_slug(t["name"])}
            for t in _top_pct_list(rec.get("teammates"), top_n=10, scale_total=False)
        ],
        "counters": counters,
    }


def get_historical_trends(format_id="gen9ou", limit=10):
    """Compare earliest vs latest real stats snapshots for a format. Never fabricates trends."""
    fmt = normalize_format_id(format_id)
    prov = _format_provenance(fmt)
    snaps = _list_stats_snapshots(fmt)
    if len(snaps) < 2:
        return {
            **prov,
            "available": False,
            "reason": f"Only {len(snaps)} historical snapshot(s) exist for {prov['format_label']}. At least 2 snapshots from different collection runs are required to report rising/declining Pokémon.",
            "from_date": None,
            "to_date": None,
            "rising": [],
            "declining": [],
        }

    earliest, latest = snaps[0], snaps[-1]
    try:
        with earliest["path"].open("r", encoding="utf-8") as f:
            old_data = json.load(f)
        with latest["path"].open("r", encoding="utf-8") as f:
            new_data = json.load(f)
    except Exception as exc:
        return {
            **prov,
            "available": False,
            "reason": f"Could not compare snapshots: {exc}",
            "rising": [],
            "declining": [],
        }

    old_p = old_data.get("pokemon") or {}
    new_p = new_data.get("pokemon") or {}
    all_keys = set(old_p.keys()) | set(new_p.keys())
    deltas = []
    for sp in all_keys:
        ou = _usage_val(old_p.get(sp)) * 100.0
        nu = _usage_val(new_p.get(sp)) * 100.0
        if max(ou, nu) < 0.5:
            continue
        delta = round(nu - ou, 2)
        if abs(delta) >= 0.05:
            deltas.append({
                "name": sp,
                "sprite": _sprite_slug(sp),
                "from_pct": round(ou, 2),
                "to_pct": round(nu, 2),
                "delta_pct": delta,
            })

    if not deltas:
        return {
            **prov,
            "available": False,
            "from_date": earliest["timestamp"],
            "to_date": latest["timestamp"],
            "from_battles": int(old_data.get("battles") or 0),
            "to_battles": int(new_data.get("battles") or 0),
            "reason": "Historical snapshots match the same underlying Smogon monthly dataset (no measurable usage change between snapshots yet).",
            "rising": [],
            "declining": [],
        }

    rising = sorted([d for d in deltas if d["delta_pct"] > 0], key=lambda x: -x["delta_pct"])[:limit]
    declining = sorted([d for d in deltas if d["delta_pct"] < 0], key=lambda x: x["delta_pct"])[:limit]
    return {
        **prov,
        "available": True,
        "from_date": earliest["timestamp"],
        "to_date": latest["timestamp"],
        "from_battles": int(old_data.get("battles") or 0),
        "to_battles": int(new_data.get("battles") or 0),
        "rising": rising,
        "declining": declining,
    }


def _classify_move_purpose(mv_name, mv_info):
    tags = []
    if mv_name in HAZARD_MOVES:
        tags.append("Entry Hazard")
    if mv_name in REMOVAL_MOVES:
        tags.append("Hazard Removal")
    if mv_name in RECOVERY_MOVES:
        tags.append("Recovery")
    if mv_name in SETUP_MOVES:
        tags.append("Setup Sweeper Tool")
    if mv_name in PIVOT_MOVES:
        tags.append("Momentum Pivot")
    if mv_name in PRIORITY_MOVES:
        tags.append("Priority Revenge")
    if mv_name in SPEED_CONTROL_MOVES:
        tags.append("Speed Control")
    if mv_name in STATUS_MOVES:
        tags.append("Status Disruption")
    if not tags:
        cat = mv_info.get("category") or "Status"
        bp = int(mv_info.get("basePower") or 0)
        if cat in ("Physical", "Special") and bp >= 90:
            tags.append("Primary Breaker Attack")
        elif cat in ("Physical", "Special"):
            tags.append("Coverage / Utility Attack")
        else:
            tags.append("Tactical Utility")
    return " · ".join(tags[:2])


def recommend_items_and_moves(
    format_id="gen9ou",
    species="",
    role="",
    ability="",
    teammates=None,
    current_moves=None,
    current_item="",
    query="",
):
    """Context-aware, format-legal held item & move recommendation engine."""
    fmt = normalize_format_id(format_id)
    prov = _format_provenance(fmt)
    rules = (get_format_rules(fmt) or {}).get("rules") or {}
    canon, corrected_from = resolve_species_name(species, fmt)
    if not canon:
        raise ValueError("Please provide a valid Pokémon species.")

    dex = _get_dex_index()
    chart = _get_chart()
    moves_index = _get_moves_index()
    d_info = dex.get(_normalize_key(canon), {})
    mon_types = d_info.get("types") or []
    bs = d_info.get("baseStats") or {}
    intel = get_species_intel(fmt, canon)

    teammates = [t for t in (teammates or []) if t]
    cur_moves = [m for m in (current_moves or []) if m]
    cur_moves_set = set(cur_moves)
    cur_item_l = str(current_item or "").lower().strip()

    # Detect shared team weaknesses for context-aware suggestions
    team_types_list = [mon_types]
    tm_moves_all = set()
    for tm in teammates:
        if isinstance(tm, dict):
            tsp = tm.get("species") or tm.get("name") or ""
            ti = dex.get(_normalize_key(tsp), {})
            team_types_list.append(tm.get("types") or ti.get("types") or [])
            tm_moves_all.update(tm.get("moves") or [])
        else:
            ti = dex.get(_normalize_key(tm), {})
            team_types_list.append(ti.get("types") or [])
    shared_weak = [
        t for t in ALL_TYPES
        if sum(1 for ts in team_types_list if ts and get_multiplier(chart, t, ts) >= 2.0) >= 2
    ]

    # Learnset legality guard
    learnset_keys = None
    try:
        ls = get_learnset(canon)
        if isinstance(ls, (list, set)) and ls:
            learnset_keys = {_de_norm(x) for x in ls}
    except Exception:
        learnset_keys = None

    # ---- ITEM RECOMMENDATIONS ----
    item_candidates = {}
    for rec_it in intel.get("items") or []:
        nm = rec_it["name"]
        if _is_item_legal(nm, rules):
            item_candidates[nm] = {"usage_pct": rec_it["pct"], "source": "usage"}

    # Add role/team-aware legal defaults if missing
    role_l = str(role or "").lower()
    sr_weak = get_multiplier(chart, "Rock", mon_types) >= 2.0 if mon_types else False
    has_removal = bool(tm_moves_all & REMOVAL_MOVES) or bool(cur_moves_set & REMOVAL_MOVES)
    has_setup = bool(cur_moves_set & SETUP_MOVES)
    has_recovery = bool(cur_moves_set & RECOVERY_MOVES)
    atk = int(bs.get("atk", 70) or 70)
    spa = int(bs.get("spa", 70) or 70)

    contextual_boosts = {}
    if sr_weak and not has_removal:
        contextual_boosts["Heavy-Duty Boots"] = "Stealth Rock weak and team lacks hazard removal."
    if has_setup and not has_recovery:
        contextual_boosts["Life Orb"] = "Pairs with your current setup move for maximum sweep pressure."
        contextual_boosts["Booster Energy"] = "Provides an immediate stat jump if Protosynthesis/Quark Drive applies."
    if has_recovery or "wall" in role_l or "tank" in role_l or "anchor" in role_l:
        contextual_boosts["Leftovers"] = "Supports long-term survivability alongside recovery/defensive role."
        contextual_boosts["Rocky Helmet"] = "Punishes contact attackers targeting your defensive pivot."
    if "scarf" in role_l or "revenge" in role_l:
        contextual_boosts["Choice Scarf"] = "Matches requested speed-control / revenge-killing role."
    if "breaker" in role_l:
        pref_choice = "Choice Band" if atk >= spa else "Choice Specs"
        contextual_boosts[pref_choice] = f"Matches your requested wallbreaker role using {max(atk, spa)} base offense."
    if int(rules.get("maxLevel") or 100) <= 5:
        contextual_boosts["Eviolite"] = "Staple defensive item in Little Cup."
        contextual_boosts["Berry Juice"] = "Strong one-time healing at Level 5 (verify format banlist)."

    for c_name, c_note in contextual_boosts.items():
        if _is_item_legal(c_name, rules) and c_name not in item_candidates:
            # Only inject Booster Energy when ability fits
            if c_name == "Booster Energy" and str(ability or "").lower() not in ("protosynthesis", "quark drive"):
                continue
            item_candidates[c_name] = {"usage_pct": None, "source": "contextual", "context_note": c_note}

    item_recs = []
    for nm, meta in item_candidates.items():
        prof = ITEM_PROFILES.get(nm.lower(), {})
        why = contextual_boosts.get(nm) or prof.get("purpose") or f"Commonly paired with {canon} in {prov['format_label']}."
        score = (meta.get("usage_pct") or 12.0) + (18.0 if nm in contextual_boosts else 0.0)
        if cur_item_l and nm.lower() == cur_item_l:
            score += 2.0
        item_recs.append({
            "name": nm,
            "icon_num": get_item_icon_num(nm),
            "usage_pct": meta.get("usage_pct"),
            "role": prof.get("role") or ("Format-Legal Item"),
            "why": why,
            "pros": prof.get("pros") or ["Format-legal competitive option"],
            "cons": prof.get("cons") or ["Trade-off depends on team composition and Knock Off risk"],
            "selected": bool(cur_item_l and nm.lower() == cur_item_l),
            "_score": score,
        })
    item_recs.sort(key=lambda x: -x["_score"])
    alt_names = [r["name"] for r in item_recs[3:8]]
    for i, r in enumerate(item_recs):
        r.pop("_score", None)
        r["alternatives"] = [n for n in alt_names if n != r["name"]][:3] if i < 3 else []
    item_recs = item_recs[:8]

    # ---- MOVE RECOMMENDATIONS ----
    move_recs = []
    seen_mv = set()
    q_norm = str(query or "").strip().lower()

    for rec_mv in intel.get("moves") or []:
        mv_name = rec_mv["name"]
        mk = _de_norm(mv_name)
        if learnset_keys and mk not in learnset_keys:
            continue
        mv_info = moves_index.get(_normalize_key(mv_name)) or {}
        if q_norm and q_norm not in mv_name.lower() and _fuzzy_sim(q_norm, mv_name) < 0.45:
            continue
        m_type = mv_info.get("type") or "Normal"
        is_stab = m_type in mon_types
        covers_weak = any(get_multiplier(chart, m_type, [wt]) >= 2.0 for wt in shared_weak)
        purpose = _classify_move_purpose(mv_name, mv_info)
        if is_stab and mv_info.get("category") in ("Physical", "Special"):
            purpose = f"STAB · {purpose}"
        if covers_weak:
            purpose += " · Covers team weakness"
        seen_mv.add(mk)
        move_recs.append({
            "name": mv_name,
            "type": m_type,
            "category": mv_info.get("category") or "Status",
            "power": int(mv_info.get("basePower") or 0) or None,
            "accuracy": mv_info.get("accuracy") if mv_info.get("accuracy") is not True else "—",
            "pp": int(mv_info.get("pp") or 0) or None,
            "priority": int(mv_info.get("priority") or 0),
            "usage_pct": rec_mv["pct"],
            "purpose": purpose,
            "selected": mv_name in cur_moves_set,
            "effects": mv_info.get("shortDesc") or mv_info.get("desc") or "",
        })

    # If user searched for a specific move (possibly misspelled), check learnset directly
    if q_norm and len(move_recs) < 5:
        scored = []
        for mk, mv_info in moves_index.items():
            nm = mv_info.get("name") or mk
            if mk in seen_mv or (learnset_keys and mk not in learnset_keys):
                continue
            sc = _fuzzy_sim(q_norm, nm)
            if sc >= 0.45:
                scored.append((sc, nm, mv_info))
        scored.sort(key=lambda x: -x[0])
        for _, nm, mv_info in scored[:6]:
            move_recs.append({
                "name": nm,
                "type": mv_info.get("type") or "Normal",
                "category": mv_info.get("category") or "Status",
                "power": int(mv_info.get("basePower") or 0) or None,
                "accuracy": mv_info.get("accuracy") if mv_info.get("accuracy") is not True else "—",
                "pp": int(mv_info.get("pp") or 0) or None,
                "priority": int(mv_info.get("priority") or 0),
                "usage_pct": None,
                "purpose": _classify_move_purpose(nm, mv_info),
                "selected": nm in cur_moves_set,
                "effects": mv_info.get("shortDesc") or mv_info.get("desc") or "",
            })

    return {
        **prov,
        "species": canon,
        "corrected_from": corrected_from,
        "sprite": _sprite_slug(canon),
        "types": mon_types,
        "shared_team_weaknesses": shared_weak,
        "item_recommendations": item_recs,
        "move_recommendations": move_recs[:14],
        "missing_notes": [] if intel.get("in_usage_stats") else [
            "No ladder usage statistics exist for this Pokémon in this format; contextual legality-safe recommendations shown instead."
        ],
    }


def parse_team_instructions(text):
    """Parse optional free-form team-building instructions into structured preferences."""
    raw = str(text or "").strip()
    if not raw:
        return {"detected": False, "playstyle": None, "needs": [], "lean": None, "summary": []}
    low = raw.lower()
    playstyle = None
    ps_map = [
        ("trick room", "trick_room"),
        ("hyper offense", "hyper_offense"),
        ("bulky offense", "bulky_offense"),
        ("hazard stack", "hazard_stack"),
        ("voltturn", "voltturn"),
        ("volt-turn", "voltturn"),
        ("rain", "rain"),
        ("sun", "sun"),
        ("sand", "sand"),
        ("snow", "snow"),
        ("hail", "snow"),
        ("stall", "stall"),
        ("balance", "balance"),
        ("offense", "offense"),
    ]
    for phrase, code in ps_map:
        if phrase in low:
            playstyle = code
            break

    needs = []
    need_map = [
        ("hazards", ("stealth rock", "spikes", "hazard", "toxic spikes", "sticky web")),
        ("hazard_removal", ("rapid spin", "defog", "removal", "mortal spin", "tidy up", "spin")),
        ("pivot", ("pivot", "u-turn", "volt switch", "flip turn", "momentum")),
        ("priority", ("priority", "revenge", "sucker punch", "extreme speed", "mach punch")),
        ("setup", ("setup", "sweeper", "swords dance", "nasty plot", "dragon dance", "calm mind")),
        ("recovery", ("recovery", "bulky", "heal", "roost", "recover", "longevity")),
        ("speed_control", ("speed control", "thunder wave", "tailwind", "scarf", "icy wind")),
        ("status", ("burn", "toxic", "status", "will-o-wisp", "spore")),
    ]
    for code, kws in need_map:
        if any(k in low for k in kws):
            needs.append(code)

    lean = None
    if any(w in low for w in ("offensive", "aggressive", "fast", "wallbreak")):
        lean = "offensive"
    elif any(w in low for w in ("defensive", "stall", "bulky", "safe", "fat")):
        lean = "defensive"

    summary = []
    if playstyle:
        summary.append(f"Archetype: {playstyle.replace('_', ' ').title()}")
    if lean:
        summary.append(f"Lean: {lean.title()}")
    if needs:
        summary.append(f"Requested tools: {', '.join(n.replace('_', ' ').title() for n in needs)}")
    return {
        "detected": bool(summary),
        "raw": raw,
        "playstyle": playstyle,
        "needs": needs,
        "lean": lean,
        "summary": summary,
    }


def get_learning_concepts():
    """Return structured educational cards for Team Building Learning Mode."""
    return LEARNING_CONCEPTS
