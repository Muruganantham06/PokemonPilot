
import json
from pathlib import Path

from engine.team_evaluator import (
    TeamEvaluator,
    calculate_defensive_score,
)
from engine.offensive_evaluator import (
    OffensiveEvaluator,
    calculate_offensive_score,
)
from engine.speed_evaluator import SpeedEvaluator


ROOT = Path(__file__).resolve().parent.parent
GENERATED_DIR = ROOT / "data" / "competitive" / "generated"

FORMATS = {
    "gen9ou": {
        "input": GENERATED_DIR / "gen9ou_legal_candidates.json",
        "damage": GENERATED_DIR / "gen9ou_damage_analysis.json",
        "output": GENERATED_DIR / "gen9ou_ranked_candidates.json",
    },
    "gen9nationaldex": {
        "input": GENERATED_DIR / "gen9nationaldex_legal_candidates.json",
        "damage": GENERATED_DIR / "gen9nationaldex_damage_analysis.json",
        "output": GENERATED_DIR / "gen9nationaldex_ranked_candidates.json",
    },
}

WEIGHTS = {
    "defensive": 35,
    "offensive": 25,
    "speed": 15,
    "roles": 15,
    "matchups": 10,
}

HAZARD_MOVES = {
    "Stealth Rock", "Spikes", "Toxic Spikes",
    "Sticky Web", "Ceaseless Edge", "Stone Axe",
}

REMOVAL_MOVES = {
    "Rapid Spin", "Defog", "Mortal Spin", "Tidy Up",
}

RECOVERY_MOVES = {
    "Recover", "Roost", "Slack Off", "Moonlight",
    "Synthesis", "Wish", "Shore Up", "Soft-Boiled",
    "Strength Sap", "Rest", "Milk Drink",
    "Morning Sun", "Heal Order", "Life Dew",
    "Jungle Healing", "Pollen Puff",
}

SETUP_MOVES = {
    "Swords Dance", "Nasty Plot", "Calm Mind",
    "Dragon Dance", "Bulk Up", "Quiver Dance",
    "Iron Defense", "Curse", "Shell Smash",
    "Agility", "Growth", "Shift Gear",
    "Tail Glow", "Geomancy", "Coil",
    "Belly Drum", "Victory Dance", "Fillet Away",
    "Clangorous Soul", "No Retreat",
}

PIVOT_MOVES = {
    "U-turn", "Volt Switch", "Flip Turn",
    "Parting Shot", "Teleport", "Chilly Reception",
    "Baton Pass",
}

SPEED_CONTROL_MOVES = {
    "Thunder Wave", "Glare", "Nuzzle",
    "Icy Wind", "Electroweb", "Tailwind",
    "Trick Room", "Scary Face", "String Shot",
    "Rock Tomb", "Bulldoze", "Sticky Web",
}

PRIORITY_MOVES = {
    "Aqua Jet", "Bullet Punch", "Extreme Speed",
    "Ice Shard", "Mach Punch", "Quick Attack",
    "Shadow Sneak", "Sucker Punch", "First Impression",
    "Accelerock", "Jet Punch", "Grassy Glide",
    "Vacuum Wave", "Water Shuriken",
}

STATUS_MOVES = {
    "Will-O-Wisp", "Toxic", "Thunder Wave",
    "Spore", "Sleep Powder", "Hypnosis",
    "Yawn", "Encore", "Taunt", "Haze",
    "Whirlwind", "Roar", "Dragon Tail",
    "Circle Throw", "Leech Seed",
}

SCREEN_MOVES = {
    "Reflect", "Light Screen", "Aurora Veil",
}

RECOVERY_ABILITIES = {
    "Regenerator", "Poison Heal",
}

PASSIVE_RECOVERY_ITEMS = {
    "Leftovers", "Black Sludge",
}

SPEED_ABILITIES = {
    "Swift Swim", "Chlorophyll", "Sand Rush",
    "Slush Rush", "Surge Surfer", "Unburden",
    "Speed Boost", "Quick Feet",
}

ROLE_WEIGHTS = {
    "hazards": 12,
    "hazard_removal": 12,
    "recovery": 15,
    "setup": 15,
    "pivot": 12,
    "speed_control": 18,
    "priority": 8,
    "status": 8,
}

ROLE_TARGET = 5


def load_json(path):
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")

    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def load_optional_json(path, default):
    if not path.exists():
        print(f"Optional report not found: {path}")
        return default

    return load_json(path)


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=4, ensure_ascii=False)


def normalize_moves(pokemon):
    moves = pokemon.get("moves", [])

    if not isinstance(moves, list):
        return set()

    return {
        str(move).strip()
        for move in moves
        if isinstance(move, str)
    }


def detect_pokemon_roles(pokemon):
    moves = normalize_moves(pokemon)

    ability = str(pokemon.get("ability", ""))
    item = str(pokemon.get("item", ""))

    roles = set()

    if moves & HAZARD_MOVES:
        roles.add("hazards")

    if moves & REMOVAL_MOVES:
        roles.add("hazard_removal")

    if (
        moves & RECOVERY_MOVES
        or ability in RECOVERY_ABILITIES
        or item in PASSIVE_RECOVERY_ITEMS
    ):
        roles.add("recovery")

    if moves & SETUP_MOVES:
        roles.add("setup")

    if moves & PIVOT_MOVES:
        roles.add("pivot")

    if moves & SPEED_CONTROL_MOVES:
        roles.add("speed_control")

    if (
        moves & PRIORITY_MOVES
        or "Choice Scarf" in item
        or ability in SPEED_ABILITIES
    ):
        roles.add("priority" if moves & PRIORITY_MOVES else "speed_control")

    if moves & STATUS_MOVES:
        roles.add("status")

    if moves & SCREEN_MOVES:
        roles.add("screens")

    return sorted(roles)


def detect_team_roles(team):
    team_roles = set()
    pokemon_reports = []

    for pokemon in team:
        roles = detect_pokemon_roles(pokemon)
        team_roles.update(roles)

        pokemon_reports.append({
            "species": pokemon.get("species", "Unknown"),
            "roles": roles,
            "moves": sorted(normalize_moves(pokemon)),
            "ability": pokemon.get("ability"),
            "item": pokemon.get("item"),
        })

    return {
        "roles": sorted(team_roles),
        "role_count": len(team_roles),
        "pokemon_roles": pokemon_reports,
        "has_hazards": "hazards" in team_roles,
        "has_hazard_removal": "hazard_removal" in team_roles,
        "has_recovery": "recovery" in team_roles,
        "has_setup": "setup" in team_roles,
        "has_pivot": "pivot" in team_roles,
        "has_speed_control": "speed_control" in team_roles,
        "has_priority": "priority" in team_roles,
        "has_status": "status" in team_roles,
        "has_screens": "screens" in team_roles,
    }


def calculate_role_score(role_report):
    detected = set(role_report.get("roles", []))

    weighted_coverage = sum(
        weight
        for role, weight in ROLE_WEIGHTS.items()
        if role in detected
    )

    weighted_coverage = min(weighted_coverage, 100)

    diversity = min(
        len(detected) / ROLE_TARGET,
        1.0
    ) * 100

    score = (
        weighted_coverage * 0.60
        + diversity * 0.40
    )

    return round(score)


def calculate_speed_score(speed_report):
    if not speed_report:
        return 0

    benchmark_count = speed_report.get("benchmark_count", 0)

    if benchmark_count <= 0:
        return 0

    valid = [
        pokemon
        for pokemon in speed_report.get("pokemon", [])
        if "error" not in pokemon
    ]

    if not valid:
        return 0

    scores = []

    for pokemon in valid:
        comparison = pokemon.get("benchmark_comparison", {})
        outsped = comparison.get("benchmarks_outsped", 0)

        scores.append(
            (outsped / benchmark_count) * 100
        )

    return round(sum(scores) / len(scores))


def calculate_matchup_score(defensive_report):
    threats = defensive_report.get("threats", {})

    if not threats:
        return {
            "score": 50,
            "uncovered_types": [],
            "dangerous_types": [],
            "details": {},
        }

    details = {}
    uncovered = []
    dangerous = []
    total_risk = 0

    for attack_type, data in threats.items():
        weak_2x = len(data.get("weak_2x", []))
        weak_4x = len(data.get("weak_4x", []))
        support = len(data.get("resists", [])) + len(
            data.get("immune", [])
        )

        weaknesses = weak_2x + weak_4x

        # One weakness is less concerning when teammates
        # can switch into the attack.
        unsupported = max(
            0,
            weaknesses - support
        )

        risk = (
            weak_2x
            + weak_4x * 2
            + unsupported * 0.75
        )

        if weaknesses > 0 and support == 0:
            uncovered.append(attack_type)

        if weak_2x >= 2 or weak_4x >= 1:
            dangerous.append(attack_type)

        total_risk += risk

        details[attack_type] = {
            "weak_2x": weak_2x,
            "weak_4x": weak_4x,
            "defensive_support": support,
            "unsupported_weaknesses": unsupported,
            "risk": round(risk, 2),
        }

    average_risk = total_risk / max(len(threats), 1)

    score = max(
        0,
        min(100, round(100 - average_risk * 5))
    )

    return {
        "score": score,
        "uncovered_types": uncovered,
        "dangerous_types": dangerous,
        "details": details,
    }


def calculate_combined_score(
    defensive,
    offensive,
    speed_score,
    role_score,
    matchup_score,
):
    defensive_score = defensive["score"]
    offensive_score = offensive["score"]

    combined = round(
        defensive_score * 0.35
        + offensive_score * 0.25
        + speed_score * 0.15
        + role_score * 0.15
        + matchup_score * 0.10
    )

    return {
        "score": combined,
        "defensive_score": defensive_score,
        "offensive_score": offensive_score,
        "speed_score": speed_score,
        "role_score": role_score,
        "matchup_score": matchup_score,
        "weights": WEIGHTS,
    }


def get_damage_diagnostics(candidate_name, damage_lookup):
    report = damage_lookup.get(candidate_name)

    if not report:
        return {
            "available": False,
            "matchups_tested": 0,
            "failed": 0,
            "skipped_status_moves": 0,
            "matchups": [],
        }

    return {
        "available": True,
        "matchups_tested": report.get("matchups_tested", 0),
        "failed": report.get("failed", 0),
        "skipped_status_moves": report.get(
            "skipped_status_moves", 0
        ),
        "matchups": report.get("matchups", []),
    }


def analyze_candidate(
    candidate,
    defensive_engine,
    offensive_engine,
    speed_engine,
    damage_lookup,
):
    team = candidate.get("pokemon", [])

    if not isinstance(team, list) or len(team) != 6:
        raise ValueError(
            f"Expected 6 Pokemon, found {len(team) if isinstance(team, list) else 0}"
        )

    species = [
        pokemon.get("species", "")
        for pokemon in team
    ]

    if len(set(species)) != 6 or any(not name for name in species):
        raise ValueError(
            "Team contains duplicate or missing species."
        )

    defensive_report = defensive_engine.evaluate(team)

    defensive_score = calculate_defensive_score(
        defensive_report
    )

    offensive_report = offensive_engine.evaluate(team)

    offensive_score = calculate_offensive_score(
        offensive_report
    )

    speed_report = speed_engine.evaluate(team)

    speed_score = calculate_speed_score(speed_report)

    role_report = detect_team_roles(team)

    role_score = calculate_role_score(role_report)

    matchup_report = calculate_matchup_score(
        defensive_score
    )

    combined_score = calculate_combined_score(
        defensive_score,
        offensive_score,
        speed_score,
        role_score,
        matchup_report["score"],
    )

    name = candidate.get("name", "Unnamed team")

    damage_report = get_damage_diagnostics(
        name,
        damage_lookup,
    )

    return {
        "name": name,
        "format": candidate.get("format"),
        "source": candidate.get("source", "unknown"),
        "original_generation_score": candidate.get("score"),

        "scores": {
            "defensive": defensive_score,
            "offensive": offensive_score,
            "speed": speed_score,
            "roles": role_score,
            "matchups": matchup_report["score"],
            "combined": combined_score,
        },

        "role_analysis": role_report,
        "matchup_analysis": matchup_report,
        "speed_analysis": speed_report,
        "damage_analysis": damage_report,

        "diagnostics": {
            "unknown_species": defensive_report.get(
                "unknown_species", []
            ),
            "unknown_moves": offensive_report.get(
                "unknown_moves", []
            ),
            "uncovered_types": offensive_report.get(
                "uncovered_types", []
            ),
        },

        "pokemon": team,
    }


def analyze_format(format_id, config):
    print("\n" + "=" * 70)
    print("POKEMONPILOT COMPETITIVE ANALYSIS:", format_id)
    print("=" * 70)

    candidates = load_json(config["input"])

    if not isinstance(candidates, list) or not candidates:
        raise ValueError("No candidate teams found.")

    damage_reports = load_optional_json(
        config["damage"],
        [],
    )

    damage_lookup = {
        report["name"]: report
        for report in damage_reports
        if isinstance(report, dict) and "name" in report
    }

    defensive_engine = TeamEvaluator()
    offensive_engine = OffensiveEvaluator()
    speed_engine = SpeedEvaluator(format_id)

    ranked = []
    failed = []

    for index, candidate in enumerate(candidates, start=1):
        name = candidate.get("name", f"Candidate {index}")

        print(
            f"\n[{index}/{len(candidates)}] Analyzing {name}"
        )

        try:
            result = analyze_candidate(
                candidate,
                defensive_engine,
                offensive_engine,
                speed_engine,
                damage_lookup,
            )

            ranked.append(result)

            scores = result["scores"]

            print(
                "RESULT: ANALYZED |",
                f"Total: {scores['combined']['score']}/100 |",
                f"Speed: {scores['speed']}/100 |",
                f"Roles: {scores['roles']}/100 |",
                f"Matchups: {scores['matchups']}/100"
            )

        except Exception as error:
            failed.append({
                "name": name,
                "error": str(error),
            })

            print("RESULT: ANALYSIS FAILED")
            print("Reason:", error)

    ranked.sort(
        key=lambda item: (
            item["scores"]["combined"]["score"],
            item["scores"]["defensive"]["score"],
            item["scores"]["offensive"]["score"],
        ),
        reverse=True,
    )

    for rank, result in enumerate(ranked, start=1):
        result["rank"] = rank

    output = {
        "analysis_version": 4,
        "format": format_id,
        "scoring_method": WEIGHTS,
        "damage_data_integrated": True,
        "total_candidates": len(candidates),
        "analyzed_candidates": len(ranked),
        "failed_candidates": len(failed),
        "rankings": ranked,
        "failures": failed,

        "limitations": [
            "Scores are heuristic evaluations, not win probabilities.",
            "Speed benchmarks are not weighted by opponent encounter probability.",
            "National Dex damage calculations may not support every mechanic.",
            "Damage reports are diagnostics and do not directly affect scores.",
            "Role detection is move- and ability-based, not a complete strategic understanding.",
            "Passive recovery items are treated as recovery support.",
            "Matchup scoring uses the defensive evaluator's type-based report.",
            "Abilities, items, Tera and battle conditions are not fully represented in matchup scoring.",
            "Conditional speed effects are not fully represented.",
        ],
    }

    save_json(config["output"], output)

    print("\n" + "-" * 70)
    print("FORMAT ANALYSIS SUMMARY")
    print("-" * 70)

    print("Total teams:", len(candidates))
    print("Successfully analyzed:", len(ranked))
    print("Failed:", len(failed))

    print("\nTOP 10 TEAMS")

    for result in ranked[:10]:
        scores = result["scores"]

        print(
            f"#{result['rank']:02d} | "
            f"{result['name']} | "
            f"{scores['combined']['score']}/100"
        )

    if ranked:
        print("\nBEST TEAM MEMBERS:")

        for pokemon in ranked[0]["pokemon"]:
            print(" -", pokemon["species"])

    print("\nSaved ranking:")
    print(config["output"])

    return output


def main():
    print("=" * 70)
    print("POKEMONPILOT - COMPETITIVE INTELLIGENCE ENGINE V4")
    print("=" * 70)

    results = {}

    for format_id, config in FORMATS.items():
        try:
            results[format_id] = analyze_format(
                format_id,
                config,
            )

        except Exception as error:
            print("\nFORMAT ERROR:", format_id)
            print(error)

    summary = {
        "analysis_version": 4,
        "formats": {
            format_id: {
                "total": result["total_candidates"],
                "analyzed": result["analyzed_candidates"],
                "failed": result["failed_candidates"],
                "top_team": (
                    result["rankings"][0]["name"]
                    if result["rankings"]
                    else None
                ),
                "top_score": (
                    result["rankings"][0]["scores"]["combined"]["score"]
                    if result["rankings"]
                    else None
                ),
            }
            for format_id, result in results.items()
        },
    }

    save_json(
        GENERATED_DIR / "competitive_ranking_summary.json",
        summary,
    )

    print("\n" + "=" * 70)
    print("POKEMONPILOT V4 ANALYSIS FINISHED")
    print("=" * 70)

    print(json.dumps(summary, indent=4))


if __name__ == "__main__":
    main()
