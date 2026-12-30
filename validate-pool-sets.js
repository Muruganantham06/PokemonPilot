const fs = require("fs");
const { TeamValidator, Dex } = require("pokemon-showdown");

function main() {
  try {
    const input = JSON.parse(fs.readFileSync(0, "utf8") || "{}");
    const formatId = String(input.format || "").toLowerCase().trim();
    const sets = Array.isArray(input.sets) ? input.sets : [];
    const fmt = Dex.formats.get(formatId);
    if (!fmt || !fmt.exists || fmt.effectType !== "Format") {
      process.stdout.write(JSON.stringify({ ok: false, error: `Unknown format '${formatId}'` }));
      process.exitCode = 1;
      return;
    }
    const validator = TeamValidator.get(fmt.id);
    const rt = Dex.formats.getRuleTable(fmt);
    const isChampions = fmt.id.includes("champions");
    const isNatDex = fmt.id.includes("nationaldex");
    const genMatch = fmt.id.match(/^gen(\d)/);
    const gen = genMatch ? Number(genMatch[1]) : 9;
    const allowTera = gen === 9 && !isNatDex && !isChampions && !rt.has("terastalclause");

    const results = sets.map(raw => {
      const s = { ...raw };
      if (!allowTera) {
        delete s.teraType;
        delete s.tera;
      }
      if (!s.name) s.name = s.species;
      try {
        const problems = validator.validateSet(s) || [];
        return {
          species: s.species || s.name || "",
          valid: problems.length === 0,
          problems,
        };
      } catch (err) {
        return {
          species: s.species || s.name || "",
          valid: false,
          problems: [err.message || String(err)],
        };
      }
    });
    process.stdout.write(JSON.stringify({ ok: true, format: fmt.id, results }));
  } catch (err) {
    process.stdout.write(JSON.stringify({ ok: false, error: err.message || String(err) }));
    process.exitCode = 1;
  }
}

main();
