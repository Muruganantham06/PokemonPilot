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

        // Use format's maxTeamSize instead of hardcoding 6
        const fmtData = TeamValidator.get(format);
        const maxTeamSize = fmtData && fmtData.maxTeamSize
            ? fmtData.maxTeamSize
            : (format.maxTeamSize || 6);

        if (team.length < 1 || team.length > maxTeamSize) {
            throw new Error(
                `A team must contain between 1 and ${maxTeamSize} Pokemon. Found: ${team.length}`
            );
        }

        const validator = TeamValidator.get(format);
        const problems = validator.validateTeam(team);

        const result = {
            format,
            valid: !problems || problems.length === 0,
            problems: problems || [],
            pokemon_count: team.length,
            maxTeamSize
        };

        process.stdout.write(JSON.stringify(result));

    } catch (error) {
        process.stdout.write(JSON.stringify({
            valid: false,
            error: error.message,
            problems: [],
            maxTeamSize: 6
        }));

        process.exitCode = 1;
    }
}

main();