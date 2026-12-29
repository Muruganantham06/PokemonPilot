import re

from engine.analytics_engine import get_format_analytics
from engine.generator_service import (
    SUPPORTED_FORMATS,
    _get_dex_index,
    _get_format_bundle,
    _normalize_key,
    _validate_format_id,
    get_pokemon_suggestions,
)
from engine.history_store import get_training_stats
from engine.speed_evaluator import calculate_speed, get_item_speed, get_nature_data
from engine.team_analyzer import detect_team_roles
from engine.team_evaluator import TeamEvaluator, calculate_defensive_score


def _find_mentioned_species(question, bundle, dex_index):
    q_low = question.lower()
    # Match longest species names first so "Iron Valiant" beats "Iron"
    candidates = sorted(
        list(bundle["stats"].get("pokemon", {}).keys()),
        key=lambda n: -len(n),
    )
    found = []
    for name in candidates:
        if len(name) >= 3 and re.search(r"\b" + re.escape(name.lower()) + r"\b", q_low):
            found.append(name)
            if len(found) >= 2:
                break
    return found


def answer_coach_question(question, format_id="gen9ou", team=None):
    """
    Grounded AI Competitive Coach — answers strictly from real datasets,
    damage/type mechanics, and SQLite training history (zero fabricated stats!).
    """
    fmt = _validate_format_id(format_id)
    q = str(question or "").strip()
    if not q:
        raise ValueError("Please enter a question.")
    q_low = q.lower()

    bundle = _get_format_bundle(fmt)
    dex_index = _get_dex_index()
    fmt_label = SUPPORTED_FORMATS[fmt]
    battles = int(bundle["stats"].get("battles", 0) or 0)
    source_tag = f"[{fmt_label} · {battles:,} ladder battles]"

    mentioned = _find_mentioned_species(q, bundle, dex_index)

    # 1. Training Performance / History
    if any(k in q_low for k in ("win rate", "training", "history", "progress", "mistake", "my stats")):
        st = get_training_stats()
        if st["total_battles"] == 0:
            return {
                "intent": "training_stats",
                "source": "Local SQLite Battle History",
                "answer": "You haven't completed any PvP Training Arena battles yet. Play a match at /arena to unlock win rates, difficulty splits, and mistake coaching!",
                "highlights": [],
            }
        common = ", ".join(f"{m['tag']} ({m['count']}x)" for m in st["common_mistakes"][:3]) or "No recurring leaks detected yet"
        return {
            "intent": "training_stats",
            "source": "Local SQLite Battle History",
            "answer": (
                f"Across {st['total_battles']} Arena battles, your record is {st['wins']}W–{st['losses']}L "
                f"({st['win_rate']}% win rate) with an average Coach Score of {st['avg_performance_score']}/100. "
                f"Top recurring areas to tighten up: {common}."
            ),
            "highlights": [f"{d['level'].title()} IQ: {d['win_rate']}% ({d['wins']}W–{d['losses']}L)" for d in st["by_difficulty"]],
        }

    # 2. Team Weakness Analysis
    if ("my team" in q_low or "weakness" in q_low) and isinstance(team, list) and len(team) == 6:
        ev = TeamEvaluator()
        clean_team = [{"species": p.get("species") or p.get("name"), "moves": p.get("moves", []), "ability": p.get("ability", ""), "item": p.get("item", "")} for p in team]
        def_rep = ev.evaluate(clean_team)
        def_score = calculate_defensive_score(def_rep)
        roles = detect_team_roles(clean_team)
        uncov = [t for t, d in def_score["threats"].items() if (d["weak_2x"] or d["weak_4x"]) and d["defensive_support"] == 0]
        shared = [t for t, d in def_score["threats"].items() if len(d["weak_2x"]) + len(d["weak_4x"]) >= 3]
        return {
            "intent": "team_analysis",
            "source": f"TeamEvaluator + Role Engine · {fmt_label}",
            "answer": (
                f"Your team scores {def_score['score']}/100 defensively with {len(roles['roles'])} covered roles "
                f"({', '.join(roles['roles']) or 'none'}). "
                f"Uncovered weaknesses: {', '.join(uncov) or 'None!'} "
                f"Shared weaknesses (3+ weak): {', '.join(shared) or 'None'}."
            ),
            "highlights": [
                f"2x Weaknesses: {def_score['total_2x_weaknesses']}",
                f"4x Weaknesses: {def_score['total_4x_weaknesses']}",
                f"Missing hazards? {'No' if roles['has_hazards'] else 'Yes — consider Stealth Rock/Spikes'}",
                f"Missing removal? {'No' if roles['has_hazard_removal'] else 'Yes — consider Rapid Spin/Defog'}",
            ],
        }

    # 3. Speed Comparison between two mentioned Pokémon
    if len(mentioned) >= 2 and any(k in q_low for k in ("outspeed", "faster", "speed", "slower")):
        a, b = mentioned[0], mentioned[1]
        sa = get_pokemon_suggestions(fmt, a)
        sb = get_pokemon_suggestions(fmt, b)
        sp_a = sa["baseStats"].get("spe", 0)
        sp_b = sb["baseStats"].get("spe", 0)
        faster = a if sp_a > sp_b else (b if sp_b > sp_a else "Tie")
        return {
            "intent": "speed_compare",
            "source": f"Dex Base Stats + Smogon Spreads {source_tag}",
            "answer": (
                f"{a} has {sp_a} base Speed vs {b}'s {sp_b} base Speed. "
                + (f"At equal investment, {faster} moves first." if faster != "Tie" else "They speed-tie at equal investment.")
                + " Note: Choice Scarf (1.5×), Booster Energy, or speed natures change exact turn order."
            ),
            "highlights": [
                f"{a} top spread: {sa['spreads'][0]['label'] if sa['spreads'] else 'N/A'}",
                f"{b} top spread: {sb['spreads'][0]['label'] if sb['spreads'] else 'N/A'}",
            ],
        }

    # 4. Counters / Checks for a Pokémon
    if mentioned and any(k in q_low for k in ("counter", "check", "beat", "stop", "answer")):
        sp = mentioned[0]
        rec = bundle["stats"].get("pokemon", {}).get(sp, {})
        counters = rec.get("counters", {})
        if isinstance(counters, dict) and counters:
            top = sorted(counters.items(), key=lambda kv: -(kv[1][1] if isinstance(kv[1], list) and len(kv[1]) > 1 else 0))[:6]
            lines = [f"{name} ({round(vals[1]*100)}% score)" for name, vals in top]
            return {
                "intent": "counters",
                "source": f"Smogon Ladder Counters {source_tag}",
                "answer": (
                    f"Based on real {fmt_label} ladder matchups, the strongest checks/counters to {sp} are: "
                    f"{', '.join(lines)}. Always verify their exact move rolls in /calculator before hard-switching."
                ),
                "highlights": lines[:5],
            }

    # 5. Best Set / Moveset / Build for a Pokémon
    if mentioned:
        sp = mentioned[0]
        sug = get_pokemon_suggestions(fmt, sp)
        if not sug["has_stats"]:
            return {
                "intent": "species_info",
                "source": f"Gen 9 Dex · {fmt_label}",
                "answer": f"{sp} is not heavily ranked in the current {fmt_label} ladder stats, so I won't fabricate usage percentages. Types: {'/'.join(sug['types'])}, Base Speed: {sug['baseStats'].get('spe', '?')}.",
                "highlights": [],
            }
        top_moves = ", ".join(f"{m['name']} ({m['pct']}%)" for m in sug["moves"][:4])
        top_item = sug["items"][0]["name"] if sug["items"] else "None"
        top_ab = sug["abilities"][0]["name"] if sug["abilities"] else "—"
        top_spread = sug["spreads"][0]["label"] if sug["spreads"] else "—"
        tera_txt = f" Top Tera: {sug['tera_types'][0]['name']} ({sug['tera_types'][0]['pct']}%)." if (fmt != "gen9nationaldex" and sug["tera_types"]) else ""
        return {
            "intent": "moveset",
            "source": f"Smogon Usage Stats {source_tag}",
            "answer": (
                f"In {fmt_label}, {sp}'s most common competitive setup runs {top_item} with {top_ab} "
                f"({top_spread}). Core moves: {top_moves}.{tera_txt}"
            ),
            "highlights": [
                f"Item: {top_item}",
                f"Ability: {top_ab}",
                f"Spread: {top_spread}",
                f"Types: {'/'.join(sug['types'])}",
            ],
        }

    # 6. General Metagame / Top Threats
    analytics = get_format_analytics(fmt, limit=10)
    top5 = ", ".join(f"{r['name']} ({r['usage_weighted']}%)" for r in analytics["usage_rankings"][:5])
    trend_top = ", ".join(f"{t['tag']} ({t['pct']}%)" for t in analytics["metagame_trends"][:4])
    return {
        "intent": "meta_overview",
        "source": f"Smogon Ladder Stats {source_tag}",
        "answer": (
            f"The top 5 Pokémon in {fmt_label} by weighted usage are: {top5}. "
            f"Common metagame styles: {trend_top}. "
            "Ask me about any Pokémon's counters (e.g. 'How do I counter Kingambit?'), best set ('Best set for Gholdengo?'), speed comparisons, your team's weaknesses, or your Arena win rate!"
        ),
        "highlights": [f"#{r['rank']} {r['name']} — {r['usage_weighted']}%" for r in analytics["usage_rankings"][:6]],
    }
