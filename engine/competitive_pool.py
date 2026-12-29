
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent

FORMATS = {
    "gen9ou": {
        "sets": ROOT / "data/competitive/sets/gen9ou.json",
        "stats": ROOT / "data/competitive/stats/gen9ou.json",
        "output": ROOT / "data/competitive/generated/gen9ou_pokemon_pool.json",
    },
    "gen9nationaldex": {
        "sets": ROOT / "data/competitive/sets/gen9nationaldex.json",
        "stats": ROOT / "data/competitive/stats/gen9nationaldex.json",
        "output": ROOT / "data/competitive/generated/gen9nationaldex_pokemon_pool.json",
    },
}


def load_json(path):
    if not path.exists():
        raise FileNotFoundError(f"Missing data file: {path}")

    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def choose_by_usage(options, usage_data):
    if isinstance(options, str):
        return options

    if not isinstance(options, list) or not options:
        return None

    return max(
        options,
        key=lambda option: usage_data.get(option, 0)
    )


def get_best_value(raw_value, usage_data):
    """Use the specified value, or the most-used statistical fallback."""

    if raw_value is not None:
        if isinstance(raw_value, list):
            return choose_by_usage(raw_value, usage_data)
        return raw_value

    if usage_data:
        return max(usage_data.items(), key=lambda x: x[1])[0]

    return None


def get_move_options(move_slots):
    result = []

    for slot in move_slots:
        if isinstance(slot, str):
            options = [slot]
        elif isinstance(slot, list):
            options = [move for move in slot if isinstance(move, str)]
        else:
            options = []

        if not options:
            return []

        result.append(options)

    return result


def select_moves(move_slots, move_usage):
    options = get_move_options(move_slots)

    if len(options) != 4:
        return None

    selected = []

    for slot_options in options:
        available = [
            move for move in slot_options
            if move not in selected
        ]

        if not available:
            return None

        selected.append(
            choose_by_usage(available, move_usage)
        )

    return selected


def get_spread(nature, evs, stats_record):
    if evs:
        return nature, evs

    spreads = stats_record.get("spreads", {})

    if spreads:
        best_spread = max(
            spreads.items(),
            key=lambda x: x[1]
        )[0]

        try:
            spread_nature, values = best_spread.split(":")
            values = [int(value) for value in values.split("/")]

            if len(values) == 6:
                spread_evs = dict(zip(
                    ["hp", "atk", "def", "spa", "spd", "spe"],
                    values
                ))

                return spread_nature, spread_evs

        except (ValueError, AttributeError):
            pass

    return nature or "Serious", {}


def build_format_pool(format_id, config):
    print("\n" + "=" * 65)
    print(f"BUILDING COMPETITIVE POOL: {format_id}")
    print("=" * 65)

    sets_data = load_json(config["sets"])
    stats_data = load_json(config["stats"])

    stats_pokemon = stats_data.get("pokemon", {})

    pool = {}
    total_roles = 0
    skipped = 0
    missing_abilities = []
    missing_items = []

    for species, roles in sets_data.items():
        if not isinstance(roles, dict):
            continue

        stats_record = stats_pokemon.get(species, {})

        move_usage = stats_record.get("moves", {})
        item_usage = stats_record.get("items", {})
        ability_usage = stats_record.get("abilities", {})
        tera_usage = stats_record.get("teraTypes", {})

        species_sets = []

        for role_name, set_data in roles.items():
            if not isinstance(set_data, dict):
                skipped += 1
                continue

            raw_moves = set_data.get("moves", [])
            moves = select_moves(raw_moves, move_usage)

            if not moves:
                skipped += 1
                continue

            ability = get_best_value(
                set_data.get("ability"),
                ability_usage
            )

            item = get_best_value(
                set_data.get("item"),
                item_usage
            )

            raw_nature = set_data.get("nature")

            if isinstance(raw_nature, list):
                nature = raw_nature[0] if raw_nature else None
            else:
                nature = raw_nature

            nature, evs = get_spread(
                nature,
                set_data.get("evs", {}),
                stats_record
            )

            tera_type = set_data.get(
                "teraType",
                set_data.get("teratypes")
            )

            if isinstance(tera_type, list):
                tera_type = tera_type[0] if tera_type else None

            if not tera_type and tera_usage:
                tera_type = max(
                    tera_usage.items(),
                    key=lambda x: x[1]
                )[0]

            pokemon_set = {
                "species": species,
                "role": role_name,
                "ability": ability,
                "item": item,
                "nature": nature or "Serious",
                "evs": evs,
                "moves": moves,
                "move_options": get_move_options(raw_moves),
                "usage": stats_record.get("usage", {}),
                "viability": stats_record.get("viability", []),
            }

            if ability is None:
                missing_abilities.append(f"{species} - {role_name}")

            if item is None:
                missing_items.append(f"{species} - {role_name}")

            if tera_type:
                pokemon_set["teraType"] = tera_type

            if "ivs" in set_data:
                pokemon_set["ivs"] = set_data["ivs"]

            if "gender" in set_data:
                pokemon_set["gender"] = set_data["gender"]

            if "happiness" in set_data:
                pokemon_set["happiness"] = set_data["happiness"]

            species_sets.append(pokemon_set)
            total_roles += 1

        if species_sets:
            pool[species] = species_sets

    output = {
        "format": format_id,
        "pokemon_count": len(pool),
        "role_set_count": total_roles,
        "pokemon": pool,
    }

    output_path = config["output"]
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("w", encoding="utf-8") as file:
        json.dump(output, file, indent=2, ensure_ascii=False)

    print(f"Pokemon with usable sets: {len(pool)}")
    print(f"Competitive role sets: {total_roles}")
    print(f"Skipped sets: {skipped}")
    print(f"Missing abilities: {len(missing_abilities)}")
    print(f"Missing items: {len(missing_items)}")
    print(f"Saved: {output_path}")

    if missing_abilities:
        print("\nSETS STILL MISSING ABILITIES:")
        for entry in missing_abilities[:15]:
            print(" ", entry)

    if missing_items:
        print("\nSETS STILL MISSING ITEMS:")
        for entry in missing_items[:15]:
            print(" ", entry)

    for species in list(pool.keys())[:5]:
        print(f"\n{species}")

        for entry in pool[species][:2]:
            print(f"  Role: {entry['role']}")
            print(f"  Moves: {', '.join(entry['moves'])}")
            print(f"  Ability: {entry['ability']}")
            print(f"  Item: {entry['item']}")

    return output


def main():
    print("POKEMONPILOT COMPETITIVE SET POOL BUILDER")

    for format_id, config in FORMATS.items():
        try:
            build_format_pool(format_id, config)
        except Exception as error:
            print(f"\nERROR processing {format_id}: {error}")

    print("\nCOMPETITIVE POOL BUILD COMPLETE")


if __name__ == "__main__":
    main()
