const fs = require("fs");
const { TeamValidator, Dex } = require("pokemon-showdown");

function main() {
  try {
    const input = JSON.parse(fs.readFileSync(0, "utf8"));
    const format = input.format || "gen9ou";
    const set = input.set || {};

    if (!set.species) {
      process.stdout.write(JSON.stringify({ valid: true, problems: [], illegal_moves: [], illegal_item: false, item_message: "" }));
      return;
    }

    const validator = TeamValidator.get(format);
    const cleanedSet = {
      species: set.species,
      ability: set.ability || undefined,
      item: set.item || undefined,
      nature: set.nature || "Serious",
      level: Number(set.level) || 100,
      gender: set.gender || undefined,
      teraType: format === "gen9nationaldex" ? undefined : (set.teraType || set.tera || undefined),
      moves: Array.isArray(set.moves) ? set.moves.filter(Boolean) : [],
      evs: set.evs || { hp: 0, atk: 0, def: 0, spa: 0, spd: 0, spe: 0 },
      ivs: set.ivs || { hp: 31, atk: 31, def: 31, spa: 31, spd: 31, spe: 31 },
    };

    const problems = validator.validateSet(cleanedSet) || [];
    const illegalMoves = [];
    let illegalItem = false;
    let itemMessage = "";

    const itemObj = cleanedSet.item ? Dex.items.get(cleanedSet.item) : null;
    if (format === "gen9ou" && itemObj && itemObj.exists) {
      if (itemObj.zMove) {
        illegalItem = true;
        itemMessage = `Z-Crystal "${cleanedSet.item}" (Z-Moves) is not allowed in Gen 9 OU.`;
      } else if (itemObj.megaStone) {
        illegalItem = true;
        itemMessage = `Mega Stone "${cleanedSet.item}" is not allowed in Gen 9 OU.`;
      } else if (itemObj.isNonstandard === "Past") {
        illegalItem = true;
        itemMessage = `"${cleanedSet.item}" is not available in Gen 9 OU.`;
      }
    }

    for (const problem of problems) {
      const low = problem.toLowerCase();
      if (cleanedSet.item && low.includes(cleanedSet.item.toLowerCase()) && low.includes("item")) {
        illegalItem = true;
        if (!itemMessage) itemMessage = problem;
      }
      for (const mv of cleanedSet.moves) {
        if (low.includes(mv.toLowerCase()) && (low.includes("learn") || low.includes("move") || low.includes("banned") || low.includes("does not exist") || low.includes("illegal"))) {
          if (!illegalMoves.includes(mv)) illegalMoves.push(mv);
        }
      }
    }

    // Also catch moves that don't exist in Gen 9 OU or fail directly
    if (cleanedSet.moves.length > 0 && illegalMoves.length === 0) {
      for (const mv of cleanedSet.moves) {
        const mvObj = Dex.moves.get(mv);
        if (!mvObj || !mvObj.exists) {
          illegalMoves.push(mv);
          problems.push(`Move "${mv}" does not exist.`);
        } else if (format === "gen9ou" && mvObj.isNonstandard === "Past") {
          illegalMoves.push(mv);
          problems.push(`Move "${mv}" is not available in Gen 9 OU.`);
        }
      }
    }

    process.stdout.write(JSON.stringify({
      format,
      valid: problems.length === 0 && !illegalItem && illegalMoves.length === 0,
      problems,
      illegal_moves: illegalMoves,
      illegal_item: illegalItem,
      item_message: itemMessage,
    }));
  } catch (error) {
    process.stdout.write(JSON.stringify({
      valid: false,
      error: error.message,
      problems: [error.message],
      illegal_moves: [],
      illegal_item: false,
      item_message: "",
    }));
    process.exitCode = 1;
  }
}

main();
