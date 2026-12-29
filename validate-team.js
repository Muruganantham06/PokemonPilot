
const fs = require("fs");
const { TeamValidator } = require("pokemon-showdown");

function main() {
    try {
        const input = JSON.parse(fs.readFileSync(0, "utf8"));

        const format = input.format;
        const team = input.team;

        if (!format || !Array.isArray(team)) {
            throw new Error("A format and team array are required.");
        }

        if (team.length !== 6) {
            throw new Error(
                `A team must contain exactly 6 Pokemon. Found: ${team.length}`
            );
        }

        const validator = TeamValidator.get(format);
        const problems = validator.validateTeam(team);

        const result = {
            format,
            valid: !problems || problems.length === 0,
            problems: problems || [],
            pokemon_count: team.length
        };

        process.stdout.write(JSON.stringify(result));

    } catch (error) {
        process.stdout.write(JSON.stringify({
            valid: false,
            error: error.message,
            problems: []
        }));

        process.exitCode = 1;
    }
}

main();
