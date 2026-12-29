
const fs = require("fs");
const path = require("path");
const { Dex } = require("pokemon-showdown");

console.log("POKEMONPILOT - TYPE CHART EXPORT");

const gen9 = Dex.mod("gen9");
const allTypes = gen9.types.all();

const typeChart = {};

for (const type of allTypes) {
    if (!type.name || type.isNonstandard) {
        continue;
    }

    typeChart[type.name] = type.damageTaken;
}

const outputDir = path.join(__dirname, "data");

if (!fs.existsSync(outputDir)) {
    fs.mkdirSync(outputDir, { recursive: true });
}

const outputFile = path.join(
    outputDir,
    "type-chart-gen9.json"
);

fs.writeFileSync(
    outputFile,
    JSON.stringify(typeChart, null, 2),
    "utf8"
);

console.log("Types exported:", Object.keys(typeChart).length);
console.log("Example:", JSON.stringify(typeChart.Fire));
console.log("Saved:", outputFile);
