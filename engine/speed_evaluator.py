
import json
from pathlib import Path
from math import floor


ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
COMPETITIVE_DIR = DATA_DIR / "competitive"
DEX_FILE = DATA_DIR / "showdown-gen9.json"

STAT_ORDER = ["hp", "atk", "def", "spa", "spd", "spe"]

DEFAULT_LEVEL = 100
DEFAULT_IV = 31
DEFAULT_EV = 0

ITEM_SPEED_MULTIPLIERS = {
    "choice scarf": 1.5
}


def load_json(path):
    with open(path, "r", encoding="utf-8") as file:
        return json.load(file)


def normalize_stat_spread(value, default):
    """
    Supports:
    - Normal EV/IV dictionaries
    - Lists containing alternative EV/IV dictionaries
    - Missing or invalid values
    """

    if isinstance(value, list):
        value = value[0] if value else {}

    if not isinstance(value, dict):
        value = {}

    result = {}

    for stat in STAT_ORDER:
        try:
            number = int(value.get(stat, default))
        except (TypeError, ValueError):
            number = default

        result[stat] = max(0, min(252 if default == 0 else 31, number))

    return result


def get_nature_data(dex_data):
    return {
        nature["name"].lower(): nature
        for nature in dex_data.get("natures", [])
    }


def get_species_data(dex_data):
    return {
        pokemon["name"].lower(): pokemon
        for pokemon in dex_data.get("species", [])
    }


def calculate_speed(
    base_speed,
    evs=None,
    ivs=None,
    nature="Serious",
    level=100,
    nature_data=None
):
    evs = normalize_stat_spread(evs, DEFAULT_EV)
    ivs = normalize_stat_spread(ivs, DEFAULT_IV)
    nature_data = nature_data or {}

    speed_ev = evs["spe"]
    speed_iv = ivs["spe"]

    if speed_ev % 4 != 0:
        raise ValueError("Speed EVs must be divisible by 4.")

    if not 1 <= level <= 100:
        raise ValueError("Level must be between 1 and 100.")

    raw_speed = floor(
        (
            floor(
                (
                    2 * int(base_speed)
                    + speed_iv
                    + floor(speed_ev / 4)
                ) * level / 100
            )
            + 5
        )
    )

    nature_info = nature_data.get(
        str(nature).lower(),
        {}
    )

    if nature_info.get("plus") == "spe":
        raw_speed = floor(raw_speed * 1.1)

    elif nature_info.get("minus") == "spe":
        raw_speed = floor(raw_speed * 0.9)

    return raw_speed


def get_item_speed(item, raw_speed):
    multiplier = ITEM_SPEED_MULTIPLIERS.get(
        str(item or "").lower(),
        1.0
    )

    return floor(raw_speed * multiplier)


def calculate_pokemon_speed(
    pokemon,
    species_data,
    nature_data
):
    name = pokemon.get("species", "")
    info = species_data.get(name.lower())

    if not info:
        return {
            "name": name,
            "error": "Species not found in the Gen 9 Dex."
        }

    evs = normalize_stat_spread(
        pokemon.get("evs"),
        DEFAULT_EV
    )

    ivs = normalize_stat_spread(
        pokemon.get("ivs"),
        DEFAULT_IV
    )

    base_speed = info["baseStats"]["spe"]
    nature = pokemon.get("nature", "Serious")
    level = pokemon.get("level", DEFAULT_LEVEL)

    raw_speed = calculate_speed(
        base_speed=base_speed,
        evs=evs,
        ivs=ivs,
        nature=nature,
        level=level,
        nature_data=nature_data
    )

    item = pokemon.get("item", "")
    effective_speed = get_item_speed(item, raw_speed)

    return {
        "name": name,
        "base_speed": base_speed,
        "level": level,
        "nature": nature,
        "speed_ev": evs["spe"],
        "speed_iv": ivs["spe"],
        "item": item,
        "raw_speed": raw_speed,
        "effective_speed": effective_speed,
        "choice_scarf_active": (
            str(item or "").lower() == "choice scarf"
        )
    }


def build_competitive_benchmarks(
    stats_file,
    species_data,
    nature_data,
    top_spreads=5
):
    stats = load_json(stats_file)
    pokemon_stats = stats.get("pokemon", {})

    benchmarks = []

    for species_name, entry in pokemon_stats.items():

        info = species_data.get(species_name.lower())

        if not info:
            continue

        base_speed = info["baseStats"]["spe"]
        spreads = entry.get("spreads", {})

        sorted_spreads = sorted(
            spreads.items(),
            key=lambda item: item[1],
            reverse=True
        )

        for spread_string, frequency in sorted_spreads[:top_spreads]:

            try:
                nature, ev_string = spread_string.split(":", 1)

                ev_values = [
                    int(value)
                    for value in ev_string.split("/")
                ]

                if len(ev_values) != 6:
                    continue

                evs = dict(zip(STAT_ORDER, ev_values))

                speed = calculate_speed(
                    base_speed=base_speed,
                    evs=evs,
                    nature=nature,
                    level=100,
                    nature_data=nature_data
                )

                benchmarks.append({
                    "species": species_name,
                    "nature": nature,
                    "speed_ev": evs["spe"],
                    "speed": speed,
                    "frequency": frequency
                })

            except (ValueError, TypeError):
                continue

    return sorted(
        benchmarks,
        key=lambda item: item["speed"],
        reverse=True
    )


def compare_speed_to_benchmarks(
    pokemon_speed,
    benchmarks
):
    speed = pokemon_speed["effective_speed"]

    outsped = []
    speed_ties = []
    slower_than = []

    for benchmark in benchmarks:

        if benchmark["speed"] < speed:
            outsped.append(benchmark)

        elif benchmark["speed"] == speed:
            speed_ties.append(benchmark)

        else:
            slower_than.append(benchmark)

    return {
        "benchmarks_outsped": len(outsped),
        "speed_ties": len(speed_ties),
        "benchmarks_faster": len(slower_than),
        "examples_outsped": outsped[:10],
        "examples_faster": slower_than[:10]
    }


class SpeedEvaluator:

    def __init__(self, format_id):

        if format_id not in (
            "gen9ou",
            "gen9nationaldex"
        ):
            raise ValueError(
                "Supported formats: gen9ou, gen9nationaldex"
            )

        self.format_id = format_id

        dex_data = load_json(DEX_FILE)

        self.species_data = get_species_data(dex_data)
        self.nature_data = get_nature_data(dex_data)

        stats_file = (
            COMPETITIVE_DIR
            / "stats"
            / f"{format_id}.json"
        )

        self.benchmarks = build_competitive_benchmarks(
            stats_file,
            self.species_data,
            self.nature_data
        )

    def evaluate(self, team):

        if len(team) != 6:
            raise ValueError(
                "A team must contain exactly 6 Pokemon."
            )

        results = []

        for pokemon in team:

            result = calculate_pokemon_speed(
                pokemon,
                self.species_data,
                self.nature_data
            )

            if "error" in result:
                results.append(result)
                continue

            result["benchmark_comparison"] = (
                compare_speed_to_benchmarks(
                    result,
                    self.benchmarks
                )
            )

            results.append(result)

        valid_results = [
            item for item in results
            if "error" not in item
        ]

        return {
            "format": self.format_id,
            "team_size": len(team),
            "pokemon": results,
            "team_speed_order": sorted(
                [
                    {
                        "name": item["name"],
                        "raw_speed": item["raw_speed"],
                        "effective_speed": item["effective_speed"]
                    }
                    for item in valid_results
                ],
                key=lambda item: item["effective_speed"],
                reverse=True
            ),
            "benchmark_count": len(self.benchmarks),
            "notes": [
                "Calculations use level 100 unless another level is specified.",
                "Missing Speed IV defaults to 31.",
                "Missing Speed EV defaults to 0.",
                "Alternative EV and IV arrays use their first spread.",
                "Choice Scarf is included in effective Speed.",
                "Other conditional Speed effects are not included yet.",
                "Benchmarks are raw competitive set speeds, not guaranteed opponent speeds.",
                "National Dex-only species absent from the Gen 9 Dex are reported as unavailable."
            ]
        }


def print_speed_report(report):

    print("\n" + "=" * 70)
    print("POKEMONPILOT - COMPETITIVE SPEED ANALYSIS")
    print("=" * 70)

    print("Format:", report["format"])
    print("Competitive benchmarks:", report["benchmark_count"])

    print("\nPOKEMON SPEED RESULTS")
    print("-" * 70)

    for pokemon in report["pokemon"]:

        if "error" in pokemon:
            print(pokemon["name"], "-", pokemon["error"])
            continue

        print("\nPokemon:", pokemon["name"])
        print("Base Speed:", pokemon["base_speed"])
        print("Nature:", pokemon["nature"])
        print("Speed EV:", pokemon["speed_ev"])
        print("Speed IV:", pokemon["speed_iv"])
        print("Item:", pokemon["item"] or "None")
        print("Raw Speed:", pokemon["raw_speed"])
        print("Effective Speed:", pokemon["effective_speed"])

        comparison = pokemon["benchmark_comparison"]

        print(
            "Competitive benchmarks outsped:",
            comparison["benchmarks_outsped"]
        )

        print(
            "Competitive speed ties:",
            comparison["speed_ties"]
        )

        print(
            "Benchmarks faster:",
            comparison["benchmarks_faster"]
        )

    print("\nTEAM SPEED ORDER")

    for index, pokemon in enumerate(
        report["team_speed_order"],
        start=1
    ):
        print(
            f"{index}. {pokemon['name']}: "
            f"{pokemon['effective_speed']}"
        )


def main():

    candidates_file = (
        COMPETITIVE_DIR
        / "generated"
        / "gen9ou_legal_candidates.json"
    )

    candidates = load_json(candidates_file)

    if not candidates:
        print("No legal teams found.")
        return

    selected = candidates[0]

    evaluator = SpeedEvaluator("gen9ou")

    report = evaluator.evaluate(selected["pokemon"])

    print("Testing team:", selected["name"])

    print_speed_report(report)


if __name__ == "__main__":
    main()
