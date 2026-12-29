import copy
import json
import math
import random
from engine.node_runner import run_node_script
import threading
import time
import uuid
from pathlib import Path

from engine.generator_service import (
    SUPPORTED_FORMATS,
    _format_showdown_paste,
    _get_dex_index,
    _get_format_bundle,
    _normalize_key,
    _sanitize_pokemon_for_showdown,
    _to_builder_pokemon,
    _validate_format_id,
    _validate_playstyle,
    generate_live_teams,
    get_pokemon_suggestions,
)
from engine.team_normalizer import normalize_team
from engine.team_validator import validate_team

ROOT = Path(__file__).resolve().parent.parent
SIM_SCRIPT = ROOT / "simulate-battles.js"
GENERATED_DIR = ROOT / "data" / "competitive" / "generated"

ALLOWED_BATTLE_COUNTS = (25, 100, 250, 500)

_JOBS = {}
_JOBS_LOCK = threading.Lock()


def get_evolution_options():
    return {
        "formats": [{"id": k, "label": v} for k, v in SUPPORTED_FORMATS.items()],
        "battle_counts": list(ALLOWED_BATTLE_COUNTS),
        "default_battles": 25,
        "modes": [
            {"id": "scratch", "label": "Create from Scratch"},
            {"id": "improve", "label": "Improve Existing Team"},
        ],
    }


def _load_benchmark_opponents(format_id, max_opps=6):
    """Build a diverse archetype opponent pool from real legal ranked & sample teams."""
    fmt = _validate_format_id(format_id)
    ranked_path = GENERATED_DIR / f"{fmt}_ranked_candidates.json"
    opps = []
    archetypes = ["Hyper Offense", "Balance", "Bulky Offense", "Stall", "Hazard Stack", "Weather"]

    if ranked_path.exists():
        with ranked_path.open("r", encoding="utf-8") as f:
            rankings = json.load(f).get("rankings", [])
        # Pick spread across the rankings for diversity
        step = max(1, len(rankings) // max_opps)
        for i, idx in enumerate(range(0, len(rankings), step)):
            if len(opps) >= max_opps:
                break
            entry = rankings[idx]
            opps.append({
                "name": entry.get("name", f"Benchmark {i + 1}"),
                "archetype": archetypes[i % len(archetypes)],
                "team": [_sanitize_pokemon_for_showdown(p) for p in entry.get("pokemon", [])],
            })

    if not opps:
        fallback = generate_live_teams(fmt, count=3, attempts=12, validate=True)["teams"]
        for i, t in enumerate(fallback):
            opps.append({
                "name": t.get("name", f"Benchmark {i + 1}"),
                "archetype": archetypes[i % len(archetypes)],
                "team": [_sanitize_pokemon_for_showdown(p) for p in t.get("pokemon", [])],
            })

    return opps


def run_battle_simulation(format_id, candidate_team, opponents, battles=25, seed=1337, bot_level="balanced"):
    """Run local pokemon-showdown BattleStream simulations."""
    fmt = _validate_format_id(format_id)
    payload = {
        "format": fmt,
        "candidateTeam": [_sanitize_pokemon_for_showdown(p) for p in candidate_team],
        "opponents": opponents,
        "battles": int(battles),
        "seed": int(seed),
        "maxTurns": 90,
        "botLevel": bot_level,
    }
    timeout = max(45, int(battles) // 2 + 30)
    proc = run_node_script(SIM_SCRIPT, json.dumps(payload), timeout=timeout, cwd=ROOT)
    if not proc.stdout.strip():
        raise RuntimeError(proc.stderr.strip() or "Simulator returned no output.")
    data = json.loads(proc.stdout)
    if not data.get("success"):
        raise RuntimeError(data.get("error") or "Battle simulation failed.")
    return data


def _wilson_ci(wins, total, z=1.96):
    """Return 95% Wilson score confidence interval (low_pct, high_pct) for win rate."""
    n = int(total or 0)
    if n <= 0:
        return (0.0, 0.0)
    p = max(0.0, min(1.0, float(wins) / n))
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return (round(max(0.0, (center - half) * 100.0), 1), round(min(100.0, (center + half) * 100.0), 1))


def _diagnose_weaknesses(sim_stats):
    """Identify losing archetype matchups (<50% WR) and suggest targeted mutation focus."""
    matchups = sim_stats.get("matchups") or []
    weak = []
    for m in matchups:
        tot = int(m.get("wins", 0)) + int(m.get("losses", 0)) + int(m.get("ties", 0))
        wr = float(m.get("win_rate", 50.0))
        if tot > 0 and wr < 50.0:
            weak.append({
                "archetype": m.get("archetype", "Unknown"),
                "win_rate": round(wr, 1),
                "wins": int(m.get("wins", 0)),
                "losses": int(m.get("losses", 0)),
            })
    weak.sort(key=lambda x: x["win_rate"])

    focus = "balanced"
    if weak:
        worst = weak[0]["archetype"].lower()
        if "stall" in worst:
            focus = "stall_breaker"
        elif "hazard" in worst:
            focus = "hazard_control"
        elif "hyper offense" in worst or "weather" in worst:
            focus = "speed_bulk"
        elif "balance" in worst or "bulky" in worst:
            focus = "coverage"
    return weak, focus


def _mutate_team(base_team, format_id, locked_keys, excluded_keys, bundle, rng, focus="balanced"):
    """Apply one targeted, competitive mutation guided by loss-cause diagnosis."""
    team = copy.deepcopy(base_team)
    team_keys = {_normalize_key(p.get("species") or p.get("name")) for p in team}
    allow_tera = format_id != "gen9nationaldex"

    mutable_indices = [
        i for i, p in enumerate(team)
        if _normalize_key(p.get("species") or p.get("name")) not in locked_keys
    ]
    all_indices = list(range(len(team)))
    mutation_types = ["item", "move", "spread"]
    if focus in ("stall_breaker", "coverage"):
        mutation_types.extend(["move", "item"])
    elif focus == "hazard_control":
        mutation_types.extend(["item", "move"])
    elif focus == "speed_bulk":
        mutation_types.extend(["spread", "item"])
    if allow_tera:
        mutation_types.append("tera")
    if mutable_indices:
        mutation_types.extend(["species", "species"])

    kind = rng.choice(mutation_types)
    reason = ""
    summary = ""

    if kind == "species" and mutable_indices:
        idx = rng.choice(mutable_indices)
        old_sp = team[idx].get("species") or team[idx].get("name")
        candidates = [
            sp for sp in bundle["pool"].keys()
            if _normalize_key(sp) not in team_keys and _normalize_key(sp) not in excluded_keys
        ]
        if candidates:
            new_sp = rng.choice(candidates)
            new_set = _sanitize_pokemon_for_showdown(rng.choice(bundle["pool"][new_sp]))
            if not allow_tera:
                new_set["teraType"] = ""
            team[idx] = new_set
            summary = f"Replaced {old_sp} → {new_sp}"
            reason = f"Diagnosis ({focus.replace('_', ' ')}): tested {new_sp} ({new_set.get('role', 'competitive set')}) to improve weak matchups."
    else:
        idx = rng.choice(all_indices)
        mon = team[idx]
        sp = mon.get("species") or mon.get("name")
        sug = get_pokemon_suggestions(format_id, sp)

        if kind == "item" and sug.get("items"):
            choices = [it["name"] for it in sug["items"][:6] if it["name"] != mon.get("item")]
            if focus == "hazard_control" and "Heavy-Duty Boots" in choices:
                choices = ["Heavy-Duty Boots"]
            elif focus == "stall_breaker":
                pref = [c for c in choices if c in ("Choice Band", "Choice Specs", "Life Orb", "Booster Energy")]
                if pref:
                    choices = pref
            if choices:
                old_it = mon.get("item") or "None"
                new_it = rng.choice(choices)
                mon["item"] = new_it
                summary = f"{sp} item: {old_it} → {new_it}"
                reason = f"Diagnosis ({focus.replace('_', ' ')}): tested {new_it} to shore up key matchup losses."
        elif kind == "tera" and allow_tera and sug.get("tera_types"):
            choices = [t["name"] for t in sug["tera_types"][:5] if t["name"] != mon.get("teraType")]
            if choices:
                old_t = mon.get("teraType") or "Default"
                new_t = rng.choice(choices)
                mon["teraType"] = new_t
                mon["tera"] = new_t
                summary = f"{sp} Tera: {old_t} → {new_t}"
                reason = "Adjusted Tera Type to flip key defensive or offensive matchups."
        elif kind == "spread" and sug.get("spreads"):
            choices = [s for s in sug["spreads"][:5] if s["evs"] != mon.get("evs")]
            if choices:
                pick = rng.choice(choices)
                mon["nature"] = pick["nature"]
                mon["evs"] = dict(pick["evs"])
                summary = f"{sp} spread → {pick['label']}"
                reason = f"Diagnosis ({focus.replace('_', ' ')}): tuned EV/nature spread for bulk or speed tier."
        elif kind == "move" and sug.get("moves"):
            cur_moves = list(mon.get("moves", []))
            cur_low = {m.lower() for m in cur_moves}
            choices = [m["name"] for m in sug["moves"][:12] if m["name"].lower() not in cur_low]
            if focus == "stall_breaker":
                pref = [c for c in choices if c in ("Knock Off", "Taunt", "Encore", "Swords Dance", "Nasty Plot", "Calm Mind")]
                if pref:
                    choices = pref
            elif focus == "hazard_control":
                pref = [c for c in choices if c in ("Rapid Spin", "Defog", "Court Change", "Stealth Rock", "Spikes")]
                if pref:
                    choices = pref
            if choices and cur_moves:
                slot = rng.randrange(len(cur_moves))
                old_mv = cur_moves[slot]
                new_mv = rng.choice(choices)
                cur_moves[slot] = new_mv
                mon["moves"] = cur_moves
                summary = f"{sp} move: {old_mv} → {new_mv}"
                reason = f"Diagnosis ({focus.replace('_', ' ')}): tested {new_mv} against weakest archetype."

    return team, summary, reason


def _diff_teams(orig_team, opt_team):
    changes = []
    orig_map = {_normalize_key(p.get("species") or p.get("name")): p for p in orig_team}
    opt_map = {_normalize_key(p.get("species") or p.get("name")): p for p in opt_team}

    removed = [p.get("species") or p.get("name") for k, p in orig_map.items() if k not in opt_map]
    added = [p.get("species") or p.get("name") for k, p in opt_map.items() if k not in orig_map]
    for old_sp, new_sp in zip(removed, added):
        changes.append({
            "type": "swap_pokemon",
            "summary": f"Replaced {old_sp} → {new_sp}",
            "reason": "Performed better across benchmark archetypes in local simulation.",
        })

    for k in orig_map:
        if k not in opt_map:
            continue
        a, b = orig_map[k], opt_map[k]
        sp = a.get("species") or a.get("name")
        if (a.get("item") or "") != (b.get("item") or ""):
            changes.append({"type": "item", "summary": f"{sp} item: {a.get('item') or 'None'} → {b.get('item') or 'None'}", "reason": "Improved simulated win rate."})
        if (a.get("teraType") or a.get("tera") or "") != (b.get("teraType") or b.get("tera") or ""):
            changes.append({"type": "tera", "summary": f"{sp} Tera: {a.get('teraType') or a.get('tera') or 'Default'} → {b.get('teraType') or b.get('tera') or 'Default'}", "reason": "Improved defensive/offensive matchup profile."})
        if a.get("evs") != b.get("evs") or a.get("nature") != b.get("nature"):
            changes.append({"type": "spread", "summary": f"{sp} nature/EVs: {a.get('nature')} → {b.get('nature')}", "reason": "Tuned speed/bulk benchmark."})
        old_m = set(m for m in a.get("moves", []) if m)
        new_m = set(m for m in b.get("moves", []) if m)
        if old_m != new_m:
            lost = sorted(old_m - new_m)
            gained = sorted(new_m - old_m)
            changes.append({"type": "moves", "summary": f"{sp} moves: {', '.join(lost) or '—'} → {', '.join(gained) or '—'}", "reason": "Improved coverage/utility against benchmark losses."})
    return changes


def run_evolution_sync(config, progress_cb=None):
    """Run full Team Evolution (Mode A scratch or Mode B improve) synchronously."""
    fmt = _validate_format_id(config.get("format", "gen9ou"))
    mode = "improve" if str(config.get("mode", "scratch")).lower() == "improve" else "scratch"
    playstyle = _validate_playstyle(config.get("playstyle", "any"))

    battles = int(config.get("battles_per_candidate", 25) or 25)
    if battles not in ALLOWED_BATTLE_COUNTS:
        battles = 25

    num_candidates = max(2, min(6, int(config.get("candidates", 3) or 3)))
    generations = max(1, min(4, int(config.get("generations", 2) or 2)))
    seed = int(config.get("seed", random.randint(1, 999999)) or 1337)
    rng = random.Random(seed)

    required = [str(x).strip() for x in (config.get("required") or []) if str(x).strip()]
    excluded = [str(x).strip() for x in (config.get("excluded") or []) if str(x).strip()]
    locked_keys = {_normalize_key(x) for x in required}
    excluded_keys = {_normalize_key(x) for x in excluded}

    bundle = _get_format_bundle(fmt)
    dex_index = _get_dex_index()

    def report(pct, msg):
        if progress_cb:
            progress_cb(pct, msg)

    report(5, "Preparing diverse archetype benchmark opponents...")
    opponents = _load_benchmark_opponents(fmt, max_opps=6)

    # Initial team / baseline
    if mode == "improve":
        raw_base = config.get("base_team") or []
        if len(raw_base) != 6:
            raise ValueError("Improve mode requires exactly 6 Pokémon on your team.")
        baseline_team = [_sanitize_pokemon_for_showdown(p) for p in raw_base]
        for p in baseline_team:
            p["species"] = p.get("species") or p.get("name")
            if fmt == "gen9nationaldex":
                p["teraType"] = ""
    else:
        report(12, f"Generating initial {num_candidates} legal candidates...")
        gen_res = generate_live_teams(
            format_id=fmt,
            seed_species=required,
            exclude_species=excluded,
            playstyle=playstyle,
            count=num_candidates,
            attempts=max(16, num_candidates * 5),
            validate=True,
        )
        if not gen_res["teams"]:
            raise ValueError("Could not generate initial candidate teams.")
        baseline_team = [_sanitize_pokemon_for_showdown(p) for p in gen_res["teams"][0]["pokemon"]]

    report(20, f"Running {battles} baseline battles...")
    baseline_stats = run_battle_simulation(fmt, baseline_team, opponents, battles=battles, seed=seed)
    base_ci = _wilson_ci(baseline_stats["wins"], baseline_stats["total"])
    baseline_stats["ci_95"] = list(base_ci)

    best_team = copy.deepcopy(baseline_team)
    best_stats = baseline_stats
    history = [{
        "generation": 0,
        "label": "Baseline",
        "win_rate": baseline_stats["win_rate"],
        "ci_low": base_ci[0],
        "ci_high": base_ci[1],
        "wins": baseline_stats["wins"],
        "losses": baseline_stats["losses"],
        "avg_turns": baseline_stats["avg_turns"],
        "change": "Original team" if mode == "improve" else f"Initial {playstyle} candidate",
        "accepted": True,
    }]

    trial_log = []
    rejected_illegal = 0
    total_evals = generations * (num_candidates - 1 if mode == "scratch" else num_candidates)
    done_evals = 0

    for gen_idx in range(1, generations + 1):
        gen_best_team = best_team
        gen_best_stats = best_stats
        gen_best_change = "No better mutation found (kept current best)"
        improved_this_gen = False
        _, focus = _diagnose_weaknesses(best_stats)

        # Candidate 1 in gen 1 of scratch mode tests other generated seeds
        trials = max(1, num_candidates - 1) if (gen_idx == 1 and mode == "scratch") else num_candidates
        for c_idx in range(trials):
            mut_team, change_summary, change_reason = _mutate_team(
                best_team, fmt, locked_keys, excluded_keys, bundle, rng, focus=focus
            )
            if not change_summary:
                continue

            # Legality check before wasting battle sims
            legality = validate_team(normalize_team(mut_team), fmt)
            if not legality.get("valid"):
                rejected_illegal += 1
                trial_log.append({
                    "generation": gen_idx,
                    "change": change_summary,
                    "status": "illegal",
                    "win_rate": None,
                    "delta": None,
                    "reason": "Skipped by Showdown format validator.",
                })
                continue

            done_evals += 1
            pct = 25 + int((done_evals / max(total_evals, 1)) * 68)
            report(pct, f"Gen {gen_idx}/{generations} · Testing: {change_summary} ({battles} battles)...")

            sim_stats = run_battle_simulation(fmt, mut_team, opponents, battles=battles, seed=seed + gen_idx * 17)
            ci = _wilson_ci(sim_stats["wins"], sim_stats["total"])
            sim_stats["ci_95"] = list(ci)
            delta = round(sim_stats["win_rate"] - gen_best_stats["win_rate"], 1)

            accepted = sim_stats["win_rate"] > gen_best_stats["win_rate"] or (
                sim_stats["win_rate"] == gen_best_stats["win_rate"]
                and sim_stats["wins"] > gen_best_stats["wins"]
            )
            trial_log.append({
                "generation": gen_idx,
                "change": change_summary,
                "status": "accepted" if accepted else "rejected",
                "win_rate": sim_stats["win_rate"],
                "ci_95": list(ci),
                "delta": delta,
                "focus": focus,
                "reason": change_reason,
            })

            if accepted:
                gen_best_team = mut_team
                gen_best_stats = sim_stats
                gen_best_change = change_summary
                improved_this_gen = True

        if improved_this_gen:
            best_team = gen_best_team
            best_stats = gen_best_stats

        opt_ci = best_stats.get("ci_95") or list(_wilson_ci(best_stats["wins"], best_stats["total"]))
        history.append({
            "generation": gen_idx,
            "label": f"Gen {gen_idx}",
            "win_rate": best_stats["win_rate"],
            "ci_low": opt_ci[0],
            "ci_high": opt_ci[1],
            "wins": best_stats["wins"],
            "losses": best_stats["losses"],
            "avg_turns": best_stats["avg_turns"],
            "change": gen_best_change,
            "accepted": improved_this_gen,
        })

    changes = _diff_teams(baseline_team, best_team)
    win_delta = round(best_stats["win_rate"] - baseline_stats["win_rate"], 1)
    remaining_weaknesses, final_focus = _diagnose_weaknesses(best_stats)
    opt_ci_final = _wilson_ci(best_stats["wins"], best_stats["total"])
    if win_delta >= 12 and battles >= 100:
        confidence_note = "Statistically strong improvement across benchmark pool."
    elif win_delta > 0 and battles < 100:
        confidence_note = f"Promising +{win_delta}% gain — confirm with 100+ battles to rule out {battles}-game variance."
    elif win_delta > 0:
        confidence_note = f"Modest +{win_delta}% gain across {battles} battles."
    else:
        confidence_note = "No mutation beat baseline — original team retained (noise avoided)."

    report(100, "Evolution complete!")
    return {
        "format": fmt,
        "format_label": SUPPORTED_FORMATS[fmt],
        "mode": mode,
        "playstyle": playstyle,
        "battles_per_candidate": battles,
        "generations": generations,
        "seed": seed,
        "original_team": [_to_builder_pokemon(p, dex_index, fmt) for p in baseline_team],
        "optimized_team": [_to_builder_pokemon(p, dex_index, fmt) for p in best_team],
        "baseline_stats": baseline_stats,
        "optimized_stats": best_stats,
        "win_rate_delta": win_delta,
        "baseline_ci_95": list(base_ci),
        "optimized_ci_95": list(opt_ci_final),
        "confidence_note": confidence_note,
        "remaining_weaknesses": remaining_weaknesses,
        "diagnosis_focus": final_focus,
        "trials_tested": done_evals,
        "rejected_illegal": rejected_illegal,
        "trial_log": trial_log,
        "changes": changes,
        "history": history,
        "showdown_paste": _format_showdown_paste(best_team, fmt),
        "disclaimer": (
            "Win rates are measured in controlled local Pokémon Showdown BattleStream simulations "
            "using heuristic bots against benchmark teams. They guide team tuning and do not guarantee "
            "identical online ladder results."
        ),
    }


def start_evolution_job(config):
    """Launch team evolution in a background thread so Flask never freezes."""
    job_id = str(uuid.uuid4())[:8]
    with _JOBS_LOCK:
        _JOBS[job_id] = {
            "id": job_id,
            "status": "running",
            "progress": 0,
            "message": "Queued...",
            "result": None,
            "error": None,
            "started_at": time.time(),
        }

    def worker():
        def update(pct, msg):
            with _JOBS_LOCK:
                if job_id in _JOBS:
                    _JOBS[job_id]["progress"] = pct
                    _JOBS[job_id]["message"] = msg

        try:
            res = run_evolution_sync(config, progress_cb=update)
            with _JOBS_LOCK:
                _JOBS[job_id]["status"] = "completed"
                _JOBS[job_id]["progress"] = 100
                _JOBS[job_id]["message"] = "Optimization complete!"
                _JOBS[job_id]["result"] = res
        except Exception as err:
            with _JOBS_LOCK:
                _JOBS[job_id]["status"] = "failed"
                _JOBS[job_id]["error"] = str(err)
                _JOBS[job_id]["message"] = f"Failed: {err}"

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    return job_id


def get_evolution_job(job_id):
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        return copy.deepcopy(job) if job else None
