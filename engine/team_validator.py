
import json
import subprocess
from engine.node_runner import run_node_script
from pathlib import Path

from engine.team_normalizer import normalize_team

ROOT = Path(__file__).resolve().parent.parent
NODE_SCRIPT = ROOT / "validate-team.js"

GENERATED_DIR = ROOT / "data" / "competitive" / "generated"

FORMATS = {
    "gen9ou": {
        "input": GENERATED_DIR / "gen9ou_candidates.json",
        "output": GENERATED_DIR / "gen9ou_legal_candidates.json"
    },
    "gen9nationaldex": {
        "input": GENERATED_DIR / "gen9nationaldex_candidates.json",
        "output": GENERATED_DIR / "gen9nationaldex_legal_candidates.json"
    }
}

REPORT_FILE = GENERATED_DIR / "legality_report.json"


def load_json(path):
    with open(path, "r", encoding="utf-8") as file:
        return json.load(file)


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)

    with open(path, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=4)


def validate_team(team, format_id):
    try:
        normalized = normalize_team(team)

        payload = {
            "format": format_id,
            "team": normalized
        }

        result = run_node_script(NODE_SCRIPT, json.dumps(payload), timeout=60, cwd=ROOT)

        if not result.stdout.strip():
            return {
                "format": format_id,
                "valid": False,
                "problems": [],
                "error": result.stderr.strip() or "No response from Node.js"
            }

        response = json.loads(result.stdout)

        if result.returncode != 0 and not response.get("error"):
            response["error"] = (
                result.stderr.strip() or "Node.js validation failed"
            )

        return response

    except subprocess.TimeoutExpired:
        return {
            "format": format_id,
            "valid": False,
            "problems": [],
            "error": "Validation timed out."
        }

    except json.JSONDecodeError:
        return {
            "format": format_id,
            "valid": False,
            "problems": [],
            "error": "Invalid JSON returned by Node.js."
        }

    except Exception as error:
        return {
            "format": format_id,
            "valid": False,
            "problems": [],
            "error": str(error)
        }


def validate_format(format_id, paths):
    print("\n" + "=" * 60)
    print("VALIDATING:", format_id)
    print("=" * 60)

    if not paths["input"].exists():
        print("Candidate file not found:", paths["input"])
        return None

    candidates = load_json(paths["input"])

    legal_candidates = []
    results = []

    for index, candidate in enumerate(candidates, start=1):
        name = candidate.get("name", f"Team {index}")
        team = candidate.get("pokemon", [])

        print(f"\n[{index}/{len(candidates)}] {name}")

        if len(team) != 6:
            result = {
                "format": format_id,
                "valid": False,
                "problems": [
                    f"Expected 6 Pokemon, found {len(team)}."
                ]
            }
        else:
            result = validate_team(team, format_id)

        result_record = {
            "rank": candidate.get("rank", index),
            "name": name,
            "format": format_id,
            "valid": result.get("valid", False),
            "problems": result.get("problems", []),
            "error": result.get("error")
        }

        results.append(result_record)

        if result_record["valid"]:
            print("RESULT: LEGAL")

            legal_candidate = candidate.copy()
            legal_candidate["pokemon"] = normalize_team(team)
            legal_candidate["legality"] = "legal"

            legal_candidates.append(legal_candidate)

        else:
            print("RESULT: ILLEGAL OR VALIDATION ERROR")

            for problem in result_record["problems"]:
                print("  -", problem)

            if result_record.get("error"):
                print("  ERROR:", result_record["error"])

    save_json(paths["output"], legal_candidates)

    legal_count = len(legal_candidates)
    total_count = len(candidates)

    summary = {
        "format": format_id,
        "total_candidates": total_count,
        "legal_candidates": legal_count,
        "rejected_candidates": total_count - legal_count,
        "results": results,
        "legal_candidates_file": str(paths["output"])
    }

    print("\nFORMAT SUMMARY")
    print("Total candidates:", total_count)
    print("Legal candidates:", legal_count)
    print("Rejected candidates:", total_count - legal_count)
    print("Saved:", paths["output"])

    return summary


def main():
    print("\nPOKEMONPILOT - NORMALIZED LEGALITY VALIDATION")
    print("=" * 60)

    report = {
        "validation_version": 3,
        "normalization": "Partial IV objects filled with 31",
        "formats": {}
    }

    for format_id, paths in FORMATS.items():
        summary = validate_format(format_id, paths)

        if summary is not None:
            report["formats"][format_id] = summary

    save_json(REPORT_FILE, report)

    print("\n" + "=" * 60)
    print("POKEMONPILOT VALIDATION COMPLETE")
    print("=" * 60)

    for format_id, summary in report["formats"].items():
        print(
            f"{format_id}: "
            f"{summary['legal_candidates']}/"
            f"{summary['total_candidates']} legal"
        )

    print("\nDetailed report saved:")
    print(REPORT_FILE)


if __name__ == "__main__":
    main()
