const fs = require("fs");
const { Dex, TeamValidator } = require("pokemon-showdown");

function main() {
  try {
    const input = JSON.parse(fs.readFileSync(0, "utf8"));
    const format = input.format || "gen9ou";
    const speciesName = String(input.species || "").trim();
    const validator = TeamValidator.get(format);
    const species = validator.dex.species.get(speciesName);

    if (!species || !species.exists) {
      process.stdout.write(JSON.stringify({ format, species: speciesName, moves: [] }));
      return;
    }

    const legalMoves = [];
    const ruleTable = validator.ruleTable;

    // Collect learnable move IDs directly from Showdown's Dex learnset data
    const allMoves = validator.dex.moves.all();
    const setSources = validator.allSources(species);

    for (const m of allMoves) {
      if (!m || !m.exists || m.isZ || m.isMax) continue;
      if (format === "gen9ou" && (m.isNonstandard === "Past" || m.isNonstandard === "Unobtainable" || m.isNonstandard === "CAP")) {
        continue;
      }
      if (format === "gen9nationaldex" && (m.isNonstandard === "Unobtainable" || m.isNonstandard === "CAP")) {
        continue;
      }
      if (ruleTable && ruleTable.isBanned(`move:${m.id}`)) continue;
      const problem = validator.checkCanLearn(m, species, setSources, { species: species.name, moves: [] });
      if (!problem) {
        legalMoves.push(m.id);
      }
    }

    process.stdout.write(JSON.stringify({
      format,
      species: species.name,
      moves: legalMoves,
    }));
  } catch (error) {
    process.stdout.write(JSON.stringify({
      format: "gen9ou",
      species: "",
      moves: [],
      error: error.message,
    }));
    process.exitCode = 1;
  }
}

main();
