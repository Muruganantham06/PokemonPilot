
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

TYPE_CHART_FILE = DATA_DIR / "type-chart-gen9.json"
DEX_FILE = DATA_DIR / "showdown-gen9.json"

STANDARD_TYPES = [
    "Normal", "Fire", "Water", "Electric", "Grass",
    "Ice", "Fighting", "Poison", "Ground", "Flying",
    "Psychic", "Bug", "Rock", "Ghost", "Dragon",
    "Dark", "Steel", "Fairy"
]


def load_json(path):
    with open(path, "r", encoding="utf-8") as file:
        return json.load(file)


def get_multiplier(chart, attacking_type, defending_types):
    multiplier = 1.0

    for defending_type in defending_types:
        defense_chart = chart.get(defending_type, {})
        value = defense_chart.get(attacking_type, 0)

        if value == 1:
            multiplier *= 2
        elif value == 2:
            multiplier *= 0.5
        elif value == 3:
            multiplier *= 0

    return multiplier


class TeamEvaluator:

    def __init__(self):
        self.chart = load_json(TYPE_CHART_FILE)
        dex = load_json(DEX_FILE)

        self.species = {
            pokemon["name"].lower(): pokemon
            for pokemon in dex["species"]
        }

    def evaluate(self, team):

        if len(team) != 6:
            raise ValueError("A team must contain exactly 6 Pokemon.")

        results = {
            "team_size": len(team),
            "pokemon": [],
            "weaknesses": {},
            "resistances": {},
            "immunities": {},
            "unknown_species": []
        }

        for pokemon in team:

            name = pokemon.get("species", "")
            info = self.species.get(name.lower())

            if not info:
                results["unknown_species"].append(name)
                continue

            defending_types = info["types"]

            pokemon_result = {
                "name": name,
                "types": defending_types,
                "weak_to": [],
                "resists": [],
                "immune_to": [],
                "four_times_weak": []
            }

            for attack_type in STANDARD_TYPES:

                multiplier = get_multiplier(
                    self.chart,
                    attack_type,
                    defending_types
                )

                if multiplier >= 4:
                    pokemon_result["four_times_weak"].append(
                        attack_type
                    )
                elif multiplier > 1:
                    pokemon_result["weak_to"].append(
                        attack_type
                    )
                elif multiplier == 0:
                    pokemon_result["immune_to"].append(
                        attack_type
                    )
                elif multiplier < 1:
                    pokemon_result["resists"].append(
                        attack_type
                    )

                if multiplier > 1:
                    results["weaknesses"].setdefault(
                        attack_type, []
                    ).append(name)

                elif multiplier == 0:
                    results["immunities"].setdefault(
                        attack_type, []
                    ).append(name)

                elif multiplier < 1:
                    results["resistances"].setdefault(
                        attack_type, []
                    ).append(name)

            results["pokemon"].append(pokemon_result)

        return results


def calculate_defensive_score(report):

    score = 100
    threat_report = {}

    total_2x = 0
    total_4x = 0

    for attack_type in STANDARD_TYPES:

        weak_2x = []
        weak_4x = []
        resists = []
        immune = []

        for pokemon in report["pokemon"]:

            name = pokemon["name"]

            if attack_type in pokemon["weak_to"]:
                weak_2x.append(name)

            if attack_type in pokemon["four_times_weak"]:
                weak_4x.append(name)

            if attack_type in pokemon["resists"]:
                resists.append(name)

            if attack_type in pokemon["immune_to"]:
                immune.append(name)

        total_2x += len(weak_2x)
        total_4x += len(weak_4x)

        # A 4x weakness has twice the weight of a 2x weakness.
        weakness_weight = (
            len(weak_2x) + (len(weak_4x) * 2)
        )

        vulnerable_count = len(weak_2x) + len(weak_4x)
        defensive_support = len(resists) + len(immune)

        if vulnerable_count > 0:

            # Teammate resistances and immunities reduce
            # the weakness penalty, up to 75%.
            coverage_ratio = min(
                1.0,
                defensive_support / vulnerable_count
            )

            penalty_factor = 1 - (0.75 * coverage_ratio)

            penalty = weakness_weight * penalty_factor * 1.5

            score -= penalty

            # Extra warning for heavily shared weaknesses
            # with absolutely no defensive support.
            if vulnerable_count >= 3 and defensive_support == 0:
                score -= 3

        threat_report[attack_type] = {
            "weak_2x": weak_2x,
            "weak_4x": weak_4x,
            "resists": resists,
            "immune": immune,
            "defensive_support": defensive_support
        }

    score = max(0, min(100, round(score)))

    return {
        "score": score,
        "total_2x_weaknesses": total_2x,
        "total_4x_weaknesses": total_4x,
        "threats": threat_report
    }


def get_score_label(score):

    if score >= 85:
        return "Excellent"

    elif score >= 70:
        return "Good"

    elif score >= 55:
        return "Average"

    elif score >= 40:
        return "Needs Improvement"

    return "Poor"


def print_report(report, defensive_score):

    print("\n" + "=" * 65)
    print("POKEMONPILOT DEFENSIVE TEAM ANALYSIS")
    print("=" * 65)

    for pokemon in report["pokemon"]:

        print(
            "\n",
            pokemon["name"],
            "-",
            "/".join(pokemon["types"])
        )

        print("Weak to:", pokemon["weak_to"] or "None")
        print("4x weak:", pokemon["four_times_weak"] or "None")
        print("Resists:", pokemon["resists"] or "None")
        print("Immune to:", pokemon["immune_to"] or "None")

    print("\n" + "=" * 65)
    print("DEFENSIVE SYNERGY SCORE")
    print("=" * 65)

    score = defensive_score["score"]

    print(f"Score: {score}/100")
    print("Rating:", get_score_label(score))

    print(
        "Total 2x weaknesses:",
        defensive_score["total_2x_weaknesses"]
    )

    print(
        "Total 4x weaknesses:",
        defensive_score["total_4x_weaknesses"]
    )

    print("\nTYPE-BY-TYPE ANALYSIS")

    for attack_type, data in defensive_score["threats"].items():

        vulnerable = (
            len(data["weak_2x"]) +
            len(data["weak_4x"])
        )

        if vulnerable == 0 and not data["resists"] and not data["immune"]:
            continue

        print(f"\n{attack_type}:")

        if data["weak_2x"]:
            print("  2x Weak:", data["weak_2x"])

        if data["weak_4x"]:
            print("  4x Weak:", data["weak_4x"])

        if data["resists"]:
            print("  Resists:", data["resists"])

        if data["immune"]:
            print("  Immune:", data["immune"])

        print(
            "  Defensive support:",
            data["defensive_support"]
        )

    print("\n" + "=" * 65)
    print("DEFENSIVE WARNINGS")
    print("=" * 65)

    warnings = []

    for attack_type, data in defensive_score["threats"].items():

        vulnerable = (
            len(data["weak_2x"]) +
            len(data["weak_4x"])
        )

        if vulnerable >= 3:
            warnings.append(
                f"{attack_type}: {vulnerable} team members are weak."
            )

        if vulnerable >= 2 and data["defensive_support"] == 0:
            warnings.append(
                f"{attack_type}: Shared weakness without defensive support."
            )

    if warnings:
        for warning in warnings:
            print("WARNING:", warning)
    else:
        print("No major shared type weaknesses detected.")

    if report["unknown_species"]:
        print("\nUNKNOWN SPECIES:", report["unknown_species"])

    print("\n" + "=" * 65)
    print("END OF ANALYSIS")
    print("=" * 65)


def main():

    candidates_file = (
        DATA_DIR
        / "competitive"
        / "generated"
        / "gen9ou_candidates.json"
    )

    candidates = load_json(candidates_file)

    if not candidates:
        print("No generated teams found.")
        return

    selected = candidates[0]

    print("Testing team:", selected["name"])

    evaluator = TeamEvaluator()

    report = evaluator.evaluate(selected["pokemon"])

    defensive_score = calculate_defensive_score(report)

    print_report(report, defensive_score)


if __name__ == "__main__":
    main()
