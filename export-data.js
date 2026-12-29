const { Dex } = require("pokemon-showdown");
const fs = require("fs");
const path = require("path");

const dex = Dex.mod("gen9");

function cleanPokemon(p) {
    return {
        id: p.id,
        name: p.name,
        num: p.num,
        types: p.types,
        abilities: p.abilities,
        baseStats: p.baseStats,
        forme: p.forme,
        tier: p.tier,
        weightkg: p.weightkg,
        isNonstandard: p.isNonstandard || null
    };
}

function getMaxPP(m) {
    const pp = Number(m.pp || 0);
    if (!pp) return 0;
    if (m.noPPBoosts || pp === 1) return pp;
    return Math.floor(pp * 8 / 5);
}

function cleanMove(m) {
    const hasVariablePower = typeof m.basePowerCallback === "function";
    return {
        id: m.id,
        name: m.name,
        type: m.type,
        category: m.category,
        basePower: Number(m.basePower || 0),
        hasVariablePower,
        accuracy: m.accuracy,
        pp: Number(m.pp || 0),
        maxPP: getMaxPP(m),
        priority: Number(m.priority || 0),
        target: m.target,
        shortDesc: m.shortDesc || m.desc || "",
        isZ: Boolean(m.isZ),
        isMax: Boolean(m.isMax),
        isNonstandard: m.isNonstandard || null
    };
}

function cleanAbility(a) {
    return {
        id: a.id,
        name: a.name,
        rating: a.rating,
        shortDesc: a.shortDesc || "",
        isNonstandard: a.isNonstandard || null
    };
}

function cleanItem(i) {
    return {
        id: i.id,
        name: i.name,
        shortDesc: i.shortDesc || "",
        isNonstandard: i.isNonstandard || null
    };
}

const database = {
    generation: 9,
    species: dex.species.all().map(cleanPokemon),
    moves: dex.moves.all().map(cleanMove),
    abilities: dex.abilities.all().map(cleanAbility),
    items: dex.items.all().map(cleanItem),
    natures: dex.natures.all().map(n => ({
        name: n.name,
        plus: n.plus || null,
        minus: n.minus || null
    }))
};

const output = path.join(__dirname, "data", "showdown-gen9.json");
fs.writeFileSync(output, JSON.stringify(database, null, 2));

console.log("PokémonPilot database exported (Phase 1 enriched)!");
console.log("Pokémon:", database.species.length);
console.log("Moves:", database.moves.length);
console.log("Abilities:", database.abilities.length);
console.log("Items:", database.items.length);
console.log("Natures:", database.natures.length);
console.log("Saved to:", output);
