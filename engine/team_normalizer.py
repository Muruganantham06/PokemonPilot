
import copy

STAT_NAMES = ["hp", "atk", "def", "spa", "spd", "spe"]


def normalize_pokemon(pokemon):
    """
    Fill missing IV entries with 31.

    Preserve every explicitly specified IV, including intentional
    0 Attack or 0 Speed IVs.

    Does not modify moves, abilities, items, nature, EVs or shiny.
    """
    result = copy.deepcopy(pokemon)

    ivs = result.get("ivs")

    # Leave absent IV objects to Showdown's own default handling.
    if ivs is None:
        return result

    # Do not silently repair malformed IV data.
    if not isinstance(ivs, dict):
        return result

    original_ivs = ivs.copy()

    normalized_ivs = {
        stat: original_ivs.get(stat, 31)
        for stat in STAT_NAMES
    }

    result["ivs"] = normalized_ivs

    return result


def normalize_team(team):
    """
    Normalize all Pokemon in a team without changing the original data.
    """
    if not isinstance(team, list):
        raise ValueError("Team must be a list.")

    return [
        normalize_pokemon(pokemon)
        for pokemon in team
    ]


if __name__ == "__main__":
    example = {
        "species": "Cresselia",
        "ivs": {
            "atk": 0
        }
    }

    print("Original:")
    print(example)

    print("\nNormalized:")
    print(normalize_pokemon(example))
