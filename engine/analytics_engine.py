from datetime import datetime, timezone

from engine.data_updater import get_update_status
from engine.generator_service import (
    SUPPORTED_FORMATS,
    _get_dex_index,
    _get_format_bundle,
    _normalize_key,
    _sprite_slug,
    _validate_format_id,
)
from engine.speed_evaluator import calculate_speed, get_item_speed, get_nature_data
from engine.generator_service import load_json, DEX_FILE

_NATURE_DATA = None


def _get_natures():
    global _NATURE_DATA
    if _NATURE_DATA is None:
        dex = load_json(DEX_FILE)
        _NATURE_DATA = get_nature_data(dex)
    return _NATURE_DATA


def _freshness_info(updated_iso):
    if not updated_iso:
        return {"label": "Unknown update date", "stale": True, "days_old": None}
    try:
        dt = datetime.fromisoformat(str(updated_iso).replace("Z", "+00:00"))
        days = max(0, (datetime.now(timezone.utc) - dt).days)
        return {
            "label": dt.strftime("%Y-%m-%d"),
            "stale": days > 30,
            "days_old": days,
        }
    except Exception:
        return {"label": str(updated_iso)[:10], "stale": False, "days_old": None}


def get_format_analytics(format_id="gen9ou", limit=40):
    """Return traceable, format-isolated competitive analytics (never mixes formats)."""
    fmt = _validate_format_id(format_id)
    limit = max(10, min(100, int(limit or 40)))
    bundle = _get_format_bundle(fmt)
    dex_index = _get_dex_index()
    natures = _get_natures()
    stats = bundle["stats"]
    pokemon_stats = stats.get("pokemon", {})
    update_meta = get_update_status().get("formats", {}).get(fmt, {})
    updated_at = update_meta.get("completed_at") or update_meta.get("updated_at")
    freshness = _freshness_info(updated_at)

    ranked = sorted(
        pokemon_stats.items(),
        key=lambda kv: float(kv[1].get("usage", {}).get("weighted", kv[1].get("usage", {}).get("real", 0)) or 0),
        reverse=True,
    )

    usage_rows = []
    speed_tiers = []
    allow_tera = fmt != "gen9nationaldex"

    for rank, (name, rec) in enumerate(ranked[:limit], start=1):
        u = rec.get("usage", {})
        info = dex_index.get(_normalize_key(name), {})
        top_item = max(rec.get("items", {}).items(), key=lambda x: x[1])[0] if rec.get("items") else ""
        top_ab = max(rec.get("abilities", {}).items(), key=lambda x: x[1])[0] if rec.get("abilities") else ""
        top_mv = max(rec.get("moves", {}).items(), key=lambda x: x[1])[0] if rec.get("moves") else ""
        top_tera = ""
        if allow_tera and rec.get("teraTypes"):
            top_tera = max(rec["teraTypes"].items(), key=lambda x: x[1])[0]
            if top_tera == "Nothing":
                top_tera = ""

        usage_rows.append({
            "rank": rank,
            "name": name,
            "sprite": _sprite_slug(name),
            "types": info.get("types", []),
            "usage_weighted": round(float(u.get("weighted", 0) or 0) * 100, 2),
            "usage_real": round(float(u.get("real", 0) or 0) * 100, 2),
            "viability": rec.get("viability", [0])[0] if isinstance(rec.get("viability"), list) and rec.get("viability") else 0,
            "top_item": top_item,
            "top_ability": top_ab,
            "top_move": top_mv,
            "top_tera": top_tera,
        })

        # Compute real top speed benchmark
        base_spe = info.get("baseStats", {}).get("spe")
        if base_spe and rec.get("spreads"):
            best_spread = max(rec["spreads"].items(), key=lambda x: x[1])[0]
            try:
                nat, ev_s = best_spread.split(":", 1)
                vals = [int(v) for v in ev_s.split("/")]
                if len(vals) == 6:
                    evs = dict(zip(["hp", "atk", "def", "spa", "spd", "spe"], vals))
                    raw_spe = calculate_speed(base_spe, evs=evs, nature=nat, level=100, nature_data=natures)
                    eff_spe = get_item_speed(top_item, raw_spe)
                    speed_tiers.append({
                        "name": name,
                        "sprite": _sprite_slug(name),
                        "base_spe": base_spe,
                        "nature": nat,
                        "spe_ev": evs["spe"],
                        "item": top_item,
                        "raw_speed": raw_spe,
                        "effective_speed": eff_spe,
                        "scarf": top_item.lower() == "choice scarf",
                    })
            except Exception:
                pass

    speed_tiers.sort(key=lambda r: (-r["effective_speed"], -r["base_spe"], r["name"]))

    metagame_tags = stats.get("metagame", {}).get("tags", {})
    trends = [
        {"tag": k, "pct": round(float(v) * 100, 1)}
        for k, v in sorted(metagame_tags.items(), key=lambda x: -x[1])[:14]
    ]

    return {
        "format": fmt,
        "label": SUPPORTED_FORMATS[fmt],
        "source": "data.pkmn.cc (Smogon Ladder Usage Stats)",
        "updated_at": updated_at,
        "freshness": freshness,
        "battles": int(stats.get("battles", 0) or 0),
        "species_tracked": len(pokemon_stats),
        "pool_size": len(bundle["pool"]),
        "usage_rankings": usage_rows,
        "speed_tiers": speed_tiers[:35],
        "metagame_trends": trends,
    }
