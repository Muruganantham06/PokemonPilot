import re

import requests

from engine.battle_assistant import _clean_species_name, _get_moves_index, _parse_hp_pct
from engine.generator_service import _get_dex_index, _normalize_key
from engine.history_store import save_battle_record
from engine.post_battle_coach import generate_coaching_report
from engine.team_analyzer import (
    HAZARD_MOVES,
    RECOVERY_MOVES,
    REMOVAL_MOVES,
    SETUP_MOVES,
    STATUS_MOVES,
)
from engine.team_evaluator import get_multiplier


def _load_type_chart():
    import json
    from pathlib import Path
    with (Path(__file__).resolve().parent.parent / "data" / "type-chart-gen9.json").open("r", encoding="utf-8") as f:
        return json.load(f)


_CHART = None


def _get_chart():
    global _CHART
    if _CHART is None:
        _CHART = _load_type_chart()
    return _CHART


def fetch_replay_log(replay_url):
    """Fetch raw log text from a Pokémon Showdown replay URL."""
    url = str(replay_url or "").strip()
    m = re.search(r"replay\.pokemonshowdown\.com/([A-Za-z0-9\-]+)", url)
    if not m:
        raise ValueError("Invalid Pokémon Showdown replay URL.")
    replay_id = m.group(1)
    log_url = f"https://replay.pokemonshowdown.com/{replay_id}.log"
    resp = requests.get(log_url, headers={"User-Agent": "PokemonPilot/1.0"}, timeout=15)
    resp.raise_for_status()
    return resp.text, replay_id


def _score_move_heuristic(move_name, attacker_types, opp_types, hp_pct, my_hazards, opp_hazards, moves_index, chart):
    mv = moves_index.get(_normalize_key(move_name))
    if not mv:
        return 35, "Move action", False
    cat = mv.get("category", "Status")
    m_type = mv.get("type", "Normal")
    bp = int(mv.get("basePower", 0) or 0)
    if cat in ("Physical", "Special"):
        mult = get_multiplier(chart, m_type, opp_types) if opp_types else 1.0
        if mult == 0:
            return -20, f"Target is immune to {m_type}!", True
        stab = 1.5 if m_type in attacker_types else 1.0
        eff_bp = bp if bp > 0 else 65
        score = min(100, eff_bp * mult * stab * 0.55)
        reason = f"{mult}× effectiveness" + (" + STAB" if stab > 1 else "")
        return round(score), reason, False
    # Status/utility
    if move_name in HAZARD_MOVES:
        already = move_name in opp_hazards
        return (8, "Hazard already up", False) if already else (60 if hp_pct > 50 else 25, "Sets entry hazards", False)
    if move_name in REMOVAL_MOVES:
        return (66 if my_hazards else 12, "Clears hazards" if my_hazards else "No hazards to clear", False)
    if move_name in RECOVERY_MOVES:
        return (76 if hp_pct <= 55 else 14, "Recovery timing" if hp_pct <= 55 else "Already healthy", False)
    if move_name in SETUP_MOVES:
        return (60 if hp_pct >= 65 else 18, "Setup window" if hp_pct >= 65 else "Low HP for setup", False)
    if move_name in STATUS_MOVES:
        return 48, "Status disruption", False
    return 28, "Utility move", False


def analyze_replay_log(log_text, player_side="p1", player_name="", save_to_history=False):
    """Parse a full Showdown replay log and generate a turn-by-turn AI Coach Report."""
    raw = str(log_text or "").strip()
    if not raw:
        raise ValueError("Replay log is empty.")

    dex = _get_dex_index()
    moves_index = _get_moves_index()
    chart = _get_chart()

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    p_side = "p2" if str(player_side).lower() == "p2" else "p1"
    p_names = {"p1": "", "p2": ""}
    p_elos = {"p1": None, "p2": None}
    fmt = "gen9ou"
    winner_name = ""

    # Pre-scan player names, format, and winner
    for ln in lines:
        if ln.startswith("|tier|"):
            if "national dex" in ln.lower():
                fmt = "gen9nationaldex"
        elif ln.startswith("|player|"):
            parts = ln.split("|")
            if len(parts) >= 4 and parts[2] in ("p1", "p2"):
                if parts[3].strip():
                    p_names[parts[2]] = parts[3].strip()
                if len(parts) >= 6 and parts[5].strip().isdigit():
                    p_elos[parts[2]] = int(parts[5].strip())
        elif ln.startswith("|win|"):
            winner_name = ln.split("|")[2].strip()

    if player_name:
        for side, nm in p_names.items():
            if nm and nm.lower() == player_name.strip().lower():
                p_side = side
                break

    o_side = "p1" if p_side == "p2" else "p2"

    # Walk turns
    turn = 0
    active_sp = {"p1": "", "p2": ""}
    active_hp = {"p1": 100, "p2": 100}
    hazards = {"p1": [], "p2": []}
    nick_to_sp = {}
    team_seen = {"p1": [], "p2": []}
    turn_history = []
    seen_player_move_turn = set()

    def get_types(sp_name):
        info = dex.get(_normalize_key(sp_name), {})
        return info.get("types", [])

    for ln in lines:
        if not ln.startswith("|"):
            continue
        parts = ln.split("|")
        tag = parts[1] if len(parts) > 1 else ""

        if tag == "turn" and len(parts) >= 3 and parts[2].isdigit():
            turn = int(parts[2])
        elif tag == "poke" and len(parts) >= 4 and parts[2] in ("p1", "p2"):
            sp = _clean_species_name(parts[3])
            if sp and sp not in team_seen[parts[2]]:
                team_seen[parts[2]].append(sp)
        elif tag in ("switch", "drag") and len(parts) >= 5:
            side = parts[2][:2]
            if side in ("p1", "p2"):
                sp = _clean_species_name(parts[3])
                hp = _parse_hp_pct(parts[4])
                nick = parts[2].split(":", 1)[1].strip() if ":" in parts[2] else sp
                nick_to_sp[f"{side}:{nick}"] = sp
                prev_sp = active_sp[side]
                active_sp[side] = sp
                active_hp[side] = hp
                if sp and sp not in team_seen[side]:
                    team_seen[side].append(sp)
                if tag == "switch" and side == p_side and prev_sp and turn > 0 and turn not in seen_player_move_turn:
                    seen_player_move_turn.add(turn)
                    turn_history.append({
                        "turn": turn,
                        "player_active": sp,
                        "opp_active": active_sp[o_side],
                        "chosen_choice": f"switch {sp}",
                        "chosen_label": f"Switch → {sp}",
                        "chosen_score": 60,
                        "chosen_is_immune": False,
                        "best_choice": f"switch {sp}",
                        "best_label": f"Switch → {sp}",
                        "best_score": 60,
                        "best_reason": "Proactive positioning switch",
                    })
        elif tag in ("-damage", "-heal") and len(parts) >= 4:
            side = parts[2][:2]
            if side in ("p1", "p2"):
                active_hp[side] = _parse_hp_pct(parts[3])
        elif tag == "-sidestart" and len(parts) >= 4:
            side = parts[2][:2]
            haz = parts[3].replace("move: ", "").strip()
            if side in ("p1", "p2") and haz not in hazards[side]:
                hazards[side].append(haz)
        elif tag == "-sideend" and len(parts) >= 4:
            side = parts[2][:2]
            haz = parts[3].replace("move: ", "").strip()
            if side in ("p1", "p2") and haz in hazards[side]:
                hazards[side].remove(haz)
        elif tag == "move" and len(parts) >= 4:
            side = parts[2][:2]
            mv_name = parts[3].strip()
            if side == p_side and turn > 0 and turn not in seen_player_move_turn:
                seen_player_move_turn.add(turn)
                nick = parts[2].split(":", 1)[1].strip() if ":" in parts[2] else ""
                p_sp = nick_to_sp.get(f"{p_side}:{nick}", active_sp[p_side])
                o_sp = active_sp[o_side]
                score, reason, is_imm = _score_move_heuristic(
                    mv_name,
                    get_types(p_sp),
                    get_types(o_sp),
                    active_hp[p_side],
                    hazards[p_side],
                    hazards[o_side],
                    moves_index,
                    chart,
                )
                best_score = max(score, 68 if is_imm else score)
                best_label = mv_name if not is_imm else "Switch / Coverage move"
                best_reason = reason if not is_imm else f"Avoid attacking into immunity on {o_sp}"
                turn_history.append({
                    "turn": turn,
                    "player_active": p_sp,
                    "opp_active": o_sp,
                    "chosen_choice": mv_name,
                    "chosen_label": mv_name,
                    "chosen_score": score,
                    "chosen_is_immune": is_imm,
                    "best_choice": best_label,
                    "best_label": best_label,
                    "best_score": best_score,
                    "best_reason": best_reason,
                })

    if not winner_name:
        result = "tie"
    elif p_names[p_side] and winner_name.lower() == p_names[p_side].lower():
        result = "win"
    else:
        result = "loss"

    coaching = generate_coaching_report(turn_history, result=result, bot_level="replay")

    battle_id = None
    if save_to_history:
        battle_id = save_battle_record(
            source="replay",
            format_id=fmt,
            result=result,
            turns=turn,
            performance_score=coaching["performance_score"],
            bot_level="replay",
            opponent_label=p_names[o_side] or "Replay Opponent",
            player_team=[{"species": sp} for sp in team_seen[p_side]],
            opponent_team=[{"species": sp} for sp in team_seen[o_side]],
            coaching=coaching,
        )

    return {
        "format": fmt,
        "player_side": p_side,
        "player_name": p_names[p_side] or p_side,
        "opponent_name": p_names[o_side] or o_side,
        "player_elo": p_elos[p_side],
        "opponent_elo": p_elos[o_side],
        "winner": winner_name or "Unknown",
        "result": result,
        "turns": turn,
        "player_team": team_seen[p_side],
        "opponent_team": team_seen[o_side],
        "coaching": coaching,
        "battle_id": battle_id,
    }
