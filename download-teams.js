
const fs = require("fs");
const path = require("path");

const BASE_URL = "https://pkmn.github.io/smogon/data/teams";

const FORMATS = [
    "gen9ou",
    "gen9nationaldex"
];

const OUTPUT_DIR = path.join(
    __dirname,
    "data",
    "competitive",
    "teams"
);

async function downloadTeams(format) {
    const url = `${BASE_URL}/${format}.json`;

    console.log(`Downloading ${format}...`);

    const response = await fetch(url);

    if (!response.ok) {
        throw new Error(
            `Download failed for ${format}: ${response.status}`
        );
    }

    const teams = await response.json();

    const outputFile = path.join(
        OUTPUT_DIR,
        `${format}.json`
    );

    fs.writeFileSync(
        outputFile,
        JSON.stringify(teams, null, 2),
        "utf8"
    );

    console.log(
        `Saved ${format}: ${teams.length} sample teams`
    );
}

async function main() {
    fs.mkdirSync(OUTPUT_DIR, { recursive: true });

    for (const format of FORMATS) {
        await downloadTeams(format);
    }

    console.log("\nCompetitive sample data downloaded!");
}

main().catch(error => {
    console.error("\nDownload error:", error.message);
    process.exit(1);
});
