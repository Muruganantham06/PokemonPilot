
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

TYPE_CHART_FILE = DATA_DIR / "type-chart-gen9.json"
DEX_FILE = DATA_DIR / "showdown-gen9.json"
CANDIDATES_FILE = (
    DATA_DIR / "competitive" / "generated" / "gen9ou_candidates.json"
)

STANDARD_TYPES = [
    "Normal", "Fire", "Water", "Electric", "Grass",
    "Ice", "Fighting", "Poison", "Ground", "Flying",
    "Psychic", "Bug", "Rock", "Ghost", "Dragon",
    "Dark", "Steel", "Fairy"
]


def load_json(path):
    with open(path, "r", encoding="utf-8") as file:
        return json.load(file)


def normalize_name(name):
    return "".join(
        character.lower()
        for character in str(name)
        if character.isalnum()
    )


def get_multiplier(chart, attacking_type, defending_type):
    defense_chart = chart.get(defending_type, {})
    value = defense_chart.get(attacking_type, 0)

    if value == 1:
        return 2.0
    elif value == 2:
        return 0.5
    elif value == 3:
        return 0.0

    return 1.0


class OffensiveEvaluator:

    def __init__(self):

        self.chart = load_json(TYPE_CHART_FILE)
        dex = load_json(DEX_FILE)

        self.species = {
            normalize_name(pokemon["name"]): pokemon
            for pokemon in dex["species"]
        }

        self.moves = {
            normalize_name(move["name"]): move
            for move in dex["moves"]
        }

    def get_move_data(self, move_name):

        return self.moves.get(normalize_name(move_name))

    def evaluate(self, team):

        if len(team) != 6:
            raise ValueError(
                "A team must contain exactly 6 Pokemon."
            )

        results = {
            "team_size": len(team),
            "pokemon": [],
            "all_moves": [],
            "coverage": {},
            "covered_types": [],
            "uncovered_types": [],
            "unknown_species": [],
            "unknown_moves": [],
            "physical_moves": 0,
            "special_moves": 0,
            "stab_moves": 0,
            "damaging_moves": 0
        }

        attacking_types = set()

        for pokemon in team:

            name = pokemon.get("species", "")

            species_data = self.species.get(
                normalize_name(name)
            )

            if not species_data:
                results["unknown_species"].append(name)
                continue

            pokemon_types = species_data.get("types", [])

            moves = pokemon.get("moves", [])

            if not isinstance(moves, list):
                moves = []

            pokemon_result = {
                "name": name,
                "types": pokemon_types,
                "moves": [],
                "physical": 0,
                "special": 0,
                "stab": 0
            }

            for move_name in moves:

                move_data = self.get_move_data(move_name)

                if not move_data:
                    results["unknown_moves"].append({
                        "pokemon": name,
                        "move": move_name
                    })
                    continue

                move_type = move_data.get("type", "")
                category = move_data.get("category", "Status")
                base_power = move_data.get("basePower", 0)

                if category not in ["Physical", "Special"]:
                    continue

                if not move_type or base_power <= 0:
                    continue

                is_stab = move_type in pokemon_types

                move_result = {
                    "name": move_data["name"],
                    "type": move_type,
                    "category": category,
                    "base_power": base_power,
                    "stab": is_stab
                }

                pokemon_result["moves"].append(move_result)

                results["all_moves"].append({
                    "pokemon": name,
                    **move_result
                })

                attacking_types.add(move_type)

                results["damaging_moves"] += 1

                if category == "Physical":
                    pokemon_result["physical"] += 1
                    results["physical_moves"] += 1

                elif category == "Special":
                    pokemon_result["special"] += 1
                    results["special_moves"] += 1

                if is_stab:
                    pokemon_result["stab"] += 1
                    results["stab_moves"] += 1

            results["pokemon"].append(pokemon_result)

        # Check attacking coverage against each monotype defender.
        for defending_type in STANDARD_TYPES:

            effective_moves = []
            resisted_moves = []
            immune_moves = []

            for move in results["all_moves"]:

                multiplier = get_multiplier(
                    self.chart,
                    move["type"],
                    defending_type
                )

                if multiplier > 1:
                    effective_moves.append({
                        "pokemon": move["pokemon"],
                        "move": move["name"],
                        "multiplier": multiplier
                    })

                elif multiplier == 0:
                    immune_moves.append({
                        "pokemon": move["pokemon"],
                        "move": move["name"]
                    })

                elif multiplier < 1:
                    resisted_moves.append({
                        "pokemon": move["pokemon"],
                        "move": move["name"]
                    })

            results["coverage"][defending_type] = {
                "super_effective": effective_moves,
                "resisted": resisted_moves,
                "immune": immune_moves,
                "covered": len(effective_moves) > 0
            }

            if effective_moves:
                results["covered_types"].append(defending_type)
            else:
                results["uncovered_types"].append(defending_type)

        results["attacking_types"] = sorted(attacking_types)

        return results


def calculate_offensive_score(report):

    # Coverage: 70 points
    coverage_count = len(report["covered_types"])

    coverage_score = (
        coverage_count / len(STANDARD_TYPES)
    ) * 70

    # STAB: 15 points
    total_moves = report["damaging_moves"]

    if total_moves:
        stab_score = (
            report["stab_moves"] / total_moves
        ) * 15
    else:
        stab_score = 0

    # Physical/Special balance: 15 points
    physical = report["physical_moves"]
    special = report["special_moves"]

    if physical + special:
        balance_score = (
            1 - abs(physical - special) / (physical + special)
        ) * 15
    else:
        balance_score = 0

    total_score = round(
        coverage_score + stab_score + balance_score
    )

    return {
        "score": min(100, total_score),
        "coverage_score": round(coverage_score, 2),
        "stab_score": round(stab_score, 2),
        "balance_score": round(balance_score, 2),
        "coverage_count": coverage_count,
        "physical_moves": physical,
        "special_moves": special,
        "stab_moves": report["stab_moves"],
        "damaging_moves": total_moves
    }


def get_rating(score):

    if score >= 85:
        return "Excellent"
    elif score >= 70:
        return "Good"
    elif score >= 55:
        return "Average"
    elif score >= 40:
        return "Needs Improvement"

    return "Poor"


def print_report(report, score):

    print("\n" + "=" * 65)
    print("POKEMONPILOT OFFENSIVE COVERAGE ANALYSIS")
    print("=" * 65)

    for pokemon in report["pokemon"]:

        print(
            f"\n{pokemon['name']} - "
            f"{'/'.join(pokemon['types'])}"
        )

        if not pokemon["moves"]:
            print("No recognized damaging moves.")

        for move in pokemon["moves"]:

            stab_text = "STAB" if move["stab"] else "No STAB"

            print(
                f"  {move['name']} | "
                f"{move['type']} | "
                f"{move['category']} | "
                f"Power: {move['base_power']} | "
                f"{stab_text}"
            )

    print("\n" + "=" * 65)
    print("OFFENSIVE SYNERGY SCORE")
    print("=" * 65)

    print(f"Overall Score: {score['score']}/100")
    print("Rating:", get_rating(score["score"]))

    print(f"Coverage: {score['coverage_score']}/70")
    print(f"STAB: {score['stab_score']}/15")
    print(f"Physical/Special Balance: {score['balance_score']}/15")

    print("\nATTACKING STATISTICS")

    print("Damaging moves:", score["damaging_moves"])
    print("Physical moves:", score["physical_moves"])
    print("Special moves:", score["special_moves"])
    print("STAB moves:", score["stab_moves"])

    print("\nATTACKING TYPES")

    print(report["attacking_types"])

    print("\nSUPER-EFFECTIVE COVERAGE")

    for defending_type in STANDARD_TYPES:

        data = report["coverage"][defending_type]

        if data["covered"]:

            print(f"\n{defending_type}:")

            for move in data["super_effective"]:
                print(
                    f"  {move['pokemon']}: "
                    f"{move['move']} "
                    f"({move['multiplier']}x)"
                )

    print("\nUNCOVERED DEFENDING TYPES")

    if report["uncovered_types"]:
        print(report["uncovered_types"])
    else:
        print("All 18 types have super-effective coverage.")

    print("\nUNKNOWN SPECIES")

    print(report["unknown_species"] or "None")

    print("\nUNKNOWN MOVES")

    if report["unknown_moves"]:
        for move in report["unknown_moves"]:
            print(move)
    else:
        print("None")

    print("\n" + "=" * 65)
    print("END OF OFFENSIVE ANALYSIS")
    print("=" * 65)


def main():

    candidates = load_json(CANDIDATES_FILE)

    if not candidates:
        print("No generated teams found.")
        return

    selected = candidates[0]

    print("Testing team:", selected["name"])

    evaluator = OffensiveEvaluator()

    report = evaluator.evaluate(selected["pokemon"])

    score = calculate_offensive_score(report)

    print_report(report, score)


if __name__ == "__main__":
    main()

