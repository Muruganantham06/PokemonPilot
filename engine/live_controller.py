import copy
import threading
import time
import uuid

from engine.arena_engine import start_arena_battle, submit_arena_action
from engine.win_probability import estimate_win_probability

ALLOWED_MODES = ("suggestion", "semi_auto", "full_auto")
ALLOWED_BATTLE_LIMITS = (1, 2, 3, 4, 5)

_RUNS = {}
_RUNS_LOCK = threading.Lock()


def _choose_recommended_action(arena_state):
    """Use the real @smogon/calc Expert AI recommendation from arena-session.js."""
    req = arena_state.get("request") or {}
    if req.get("wait"):
        return None, "Waiting for opponent", 0.0

    rec = arena_state.get("recommendation")
    if isinstance(rec, dict) and rec.get("action"):
        score = float(rec.get("score", 60) or 60)
        conf = max(0.76, min(0.98, 0.72 + (score / 400.0)))
        reason = f"{rec.get('label', rec['action'])}: {rec.get('reason', 'Top @smogon/calc line')}"
        return rec["action"], reason, round(conf, 2)

    side = arena_state.get("p1_side") or []
    alive = [p for p in side if not p.get("active") and p.get("pct", 0) > 0]

    if req.get("forceSwitch") and req["forceSwitch"][0]:
        if not alive:
            return "pass", "No teammates left", 0.9
        best = max(alive, key=lambda p: p.get("pct", 0))
        return f"switch {best['slot']}", f"Send in healthiest teammate ({best['species']}, {best['pct']}% HP)", 0.9

    active = (req.get("active") or [{}])[0]
    moves = active.get("moves") or []
    usable = [
        (i + 1, mv) for i, mv in enumerate(moves)
        if not mv.get("disabled") and (mv.get("pp") is None or mv.get("pp", 1) > 0)
    ]
    if not usable:
        if alive:
            return f"switch {alive[0]['slot']}", f"Forced pivot to {alive[0]['species']}", 0.85
        return "move 1", "Struggle / fallback", 0.5

    # Prefer usable attacking slot (simple reliable baseline; full EV engine lives in arena-session.js)
    idx, mv = usable[0]
    return f"move {idx}", f"Recommended move: {mv.get('move') or mv.get('id')}", 0.88


def _compute_run_win_prob(arena_state):
    p1_side = arena_state.get("p1_side") or []
    p1_alive = sum(1 for p in p1_side if p.get("pct", 0) > 0) or 6
    p1_hp_avg = (sum(p.get("pct", 0) for p in p1_side) / max(len(p1_side), 1)) if p1_side else 100.0
    p1_active_obj = next((p for p in p1_side if p.get("active")), {"pct": 100, "status": ""})
    p2_seen = arena_state.get("p2_team_seen") or []
    p2_hp = arena_state.get("p2_hp", 100)
    opp_alive = max(1, 6 - sum(1 for p in [] if p))  # Conservative estimate until faint count parsed
    if arena_state.get("status") == "finished":
        if arena_state.get("winner") == "Player":
            return {"player_win_pct": 100, "opponent_win_pct": 0, "model_confidence_pct": 100, "model_confidence_label": "High", "data_uncertainty": [], "key_factors": ["Battle finished — Player won!"]}
        elif arena_state.get("winner") not in ("tie", None):
            return {"player_win_pct": 0, "opponent_win_pct": 100, "model_confidence_pct": 100, "model_confidence_label": "High", "data_uncertainty": [], "key_factors": ["Battle finished — Opponent won."]}

    return estimate_win_probability(
        player_alive=p1_alive,
        opp_alive=opp_alive,
        player_hp_avg=p1_hp_avg,
        opp_hp_avg=max(10.0, float(p2_hp)),
        player_active=arena_state.get("p1_active", ""),
        opp_active=arena_state.get("p2_active", ""),
        player_active_hp=p1_active_obj.get("pct", 100),
        opp_active_hp=p2_hp,
        player_hazards=arena_state.get("p1_hazards", []),
        opp_hazards=arena_state.get("p2_hazards", []),
        player_status=p1_active_obj.get("status", ""),
        opp_status=arena_state.get("p2_status", ""),
        opp_revealed_count=max(1, len(p2_seen)),
        turn=arena_state.get("turn", 1),
    )


def _record_action(run, action, reason, approval_type, confidence):
    run["action_log"].append({
        "time": time.strftime("%H:%M:%S"),
        "mode": run["mode"],
        "battle": run["completed_battles"] + 1,
        "turn": (run.get("current_state") or {}).get("turn", 1),
        "action": action,
        "reason": reason,
        "approval": approval_type,
        "confidence": round(float(confidence or 0), 2),
    })
    if len(run["action_log"]) > 200:
        run["action_log"] = run["action_log"][-200:]


def start_live_run(payload):
    mode = str(payload.get("mode", "suggestion")).lower().strip()
    if mode not in ALLOWED_MODES:
        mode = "suggestion"

    try:
        battle_limit = int(payload.get("battle_limit", 1) or 1)
    except (TypeError, ValueError):
        battle_limit = 1
    battle_limit = max(1, min(5, battle_limit))

    min_conf = max(0.0, min(1.0, float(payload.get("min_confidence", 0.75))))
    fmt = payload.get("format", "gen9ou")
    bot_level = payload.get("bot_level", "balanced")

    run_id = str(uuid.uuid4())[:8]
    run = {
        "id": run_id,
        "mode": mode,
        "format": fmt,
        "bot_level": bot_level,
        "battle_limit": battle_limit,
        "completed_battles": 0,
        "wins": 0,
        "losses": 0,
        "ties": 0,
        "min_confidence": min_conf,
        "status": "running",
        "stop_requested": False,
        "current_state": None,
        "pending_action": None,
        "win_prob": None,
        "win_prob_history": [],
        "action_log": [],
        "last_executed_key": None,
        "error": None,
    }

    with _RUNS_LOCK:
        _RUNS[run_id] = run

    def _start_one_battle():
        st = start_arena_battle({
            "format": fmt,
            "bot_level": bot_level,
            "player_source": payload.get("player_source", "random"),
            "player_team": payload.get("player_team"),
            "bot_source": payload.get("bot_source", "random"),
        })
        return st

    def _run_loop():
        try:
            while not run["stop_requested"] and run["completed_battles"] < run["battle_limit"]:
                st = _start_one_battle()
                with _RUNS_LOCK:
                    run["current_state"] = st
                    wp = _compute_run_win_prob(st)
                    run["win_prob"] = wp
                    run["win_prob_history"].append({"turn": st.get("turn", 1), "player": wp["player_win_pct"], "opp": wp["opponent_win_pct"]})

                if mode == "full_auto":
                    guard_steps = 0
                    while not run["stop_requested"] and st.get("status") == "active" and guard_steps < 160:
                        guard_steps += 1
                        action, reason, conf = _choose_recommended_action(st)
                        if not action:
                            break
                        if conf < run["min_confidence"]:
                            with _RUNS_LOCK:
                                run["status"] = "paused_low_confidence"
                                run["error"] = f"Paused: recognition confidence {conf:.2f} below gate {run['min_confidence']:.2f}"
                            return

                        # No duplicate execution guard
                        exec_key = (st["session_id"], st.get("turn", 0), action)
                        if exec_key == run["last_executed_key"]:
                            break
                        run["last_executed_key"] = exec_key

                        st = submit_arena_action(st["session_id"], action)
                        with _RUNS_LOCK:
                            run["current_state"] = st
                            _record_action(run, action, reason, "auto", conf)
                            wp = _compute_run_win_prob(st)
                            run["win_prob"] = wp
                            run["win_prob_history"].append({"turn": st.get("turn", 1), "player": wp["player_win_pct"], "opp": wp["opponent_win_pct"]})

                    if run["stop_requested"]:
                        # Do NOT count interrupted/stopped battle as completed!
                        with _RUNS_LOCK:
                            run["status"] = "stopped"
                        return

                    if st.get("status") == "finished":
                        with _RUNS_LOCK:
                            run["completed_battles"] += 1
                            if st.get("winner") == "Player":
                                run["wins"] += 1
                            elif st.get("winner") == "tie":
                                run["ties"] += 1
                            else:
                                run["losses"] += 1
                        if run["completed_battles"] >= run["battle_limit"]:
                            with _RUNS_LOCK:
                                run["status"] = "completed"
                            return
                else:
                    # Suggestion / Semi-Auto: prepare recommendation and wait for user!
                    action, reason, conf = _choose_recommended_action(st)
                    with _RUNS_LOCK:
                        run["pending_action"] = {
                            "action": action,
                            "reason": reason,
                            "confidence": conf,
                            "requires_approval": (mode == "semi_auto"),
                        }
                        run["status"] = "awaiting_user"
                    return
        except Exception as err:
            with _RUNS_LOCK:
                run["status"] = "error"
                run["error"] = str(err)

    if mode == "full_auto":
        threading.Thread(target=_run_loop, daemon=True).start()
    else:
        _run_loop()

    return get_live_run(run_id)


def approve_live_action(run_id, approved=True, override_action=None):
    with _RUNS_LOCK:
        run = _RUNS.get(run_id)
        if not run:
            raise ValueError("Live run not found.")
        if run["stop_requested"] or run["status"] == "stopped":
            raise ValueError("Run is stopped.")
        st = run["current_state"]
        pending = run["pending_action"] or {}

    if not st or st.get("status") != "active":
        return get_live_run(run_id)

    if approved:
        action = pending.get("action")
        reason = pending.get("reason", "Approved recommendation")
        approval_label = "user_approved"
        conf = pending.get("confidence", 0.9)
    else:
        if not override_action:
            raise ValueError("Provide a manual override action when rejecting.")
        action = str(override_action).strip()
        reason = "User manual override"
        approval_label = "manual_override"
        conf = 1.0

    # Duplicate-click protection
    exec_key = (st["session_id"], st.get("turn", 0), action)
    if exec_key == run.get("last_executed_key"):
        return get_live_run(run_id)
    run["last_executed_key"] = exec_key

    new_state = submit_arena_action(st["session_id"], action)
    with _RUNS_LOCK:
        run["current_state"] = new_state
        _record_action(run, action, reason, approval_label, conf)
        wp = _compute_run_win_prob(new_state)
        run["win_prob"] = wp
        run["win_prob_history"].append({"turn": new_state.get("turn", 1), "player": wp["player_win_pct"], "opp": wp["opponent_win_pct"]})

        if new_state.get("status") == "finished":
            run["completed_battles"] += 1
            if new_state.get("winner") == "Player":
                run["wins"] += 1
            elif new_state.get("winner") == "tie":
                run["ties"] += 1
            else:
                run["losses"] += 1
            run["pending_action"] = None
            run["status"] = "completed"
        else:
            next_act, next_reason, next_conf = _choose_recommended_action(new_state)
            run["pending_action"] = {
                "action": next_act,
                "reason": next_reason,
                "confidence": next_conf,
                "requires_approval": (run["mode"] == "semi_auto"),
            }
            run["status"] = "awaiting_user"

    return get_live_run(run_id)


def stop_live_run(run_id):
    with _RUNS_LOCK:
        run = _RUNS.get(run_id)
        if not run:
            raise ValueError("Live run not found.")
        run["stop_requested"] = True
        run["status"] = "stopped"
        run["pending_action"] = None
        _record_action(run, "STOP", "Emergency STOP triggered by user", "emergency_stop", 1.0)
    return get_live_run(run_id)


def get_live_run(run_id):
    with _RUNS_LOCK:
        run = _RUNS.get(run_id)
        if not run:
            return None
        out = copy.deepcopy(run)
        out["remaining_battles"] = max(0, out["battle_limit"] - out["completed_battles"])
        return out
