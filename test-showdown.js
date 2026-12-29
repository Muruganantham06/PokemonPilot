
const { Dex } = require("pokemon-showdown");

// Use Generation 9 competitive data
const dex = Dex.mod("gen9");

// Test Pokémon
const pokemon = dex.species.get("Garganacl");

// Test moves
const moves = dex.moves.get("Salt Cure");

// Test ability
const ability = dex.abilities.get("Purifying Salt");

// Test item
const item = dex.items.get("Leftovers");

// Display results
console.log("POKEMON:", pokemon.name);
console.log("MOVES:", moves.name);
console.log("ABILITY:", ability.name);
console.log("ITEM:", item.name);

// Display available natures
console.log(
    "NATURES:",
    dex.natures.all().map(n => n.name)
);
