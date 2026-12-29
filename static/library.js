(() => {
  const STAT_LABELS = { hp: "HP", atk: "Atk", def: "Def", spa: "SpA", spd: "SpD", spe: "Spe" };

  function normalizeFormat(fmt) {
    const low = String(fmt || "gen9ou").trim().toLowerCase();
    return low === "nationaldex" ? "gen9nationaldex" : low;
  }

  function formatLabel(fmt) {
    return normalizeFormat(fmt) === "gen9nationaldex" ? "NatDex OU" : "Gen 9 OU";
  }

  function toShowdownPaste(team, format) {
    const allowTera = normalizeFormat(format) !== "gen9nationaldex";
    return (team || []).map(p => {
      const name = p.name || p.species || "Unknown";
      const head = p.nickname ? `${p.nickname} (${name})` : name;
      let out = head + (p.gender ? ` (${p.gender})` : "") + (p.item ? ` @ ${p.item}` : "") + "\n";
      if (p.ability) out += `Ability: ${p.ability}\n`;
      out += `Level: ${p.level || 100}\n`;
      if (p.shiny) out += "Shiny: Yes\n";
      const tera = p.tera || p.teraType || "";
      if (allowTera && tera) out += `Tera Type: ${tera}\n`;
      const evs = Object.keys(STAT_LABELS)
        .filter(s => (p.evs?.[s] || 0) > 0)
        .map(s => `${p.evs[s]} ${STAT_LABELS[s]}`);
      if (evs.length) out += `EVs: ${evs.join(" / ")}\n`;
      out += `${p.nature || "Serious"} Nature\n`;
      const ivs = Object.keys(STAT_LABELS)
        .filter(s => (p.ivs?.[s] ?? 31) !== 31)
        .map(s => `${p.ivs[s]} ${STAT_LABELS[s]}`);
      if (ivs.length) out += `IVs: ${ivs.join(" / ")}\n`;
      (p.moves || []).filter(Boolean).forEach(m => { out += `- ${m}\n`; });
      return out.trim();
    }).join("\n\n");
  }

  async function listTeams(format = "") {
    const qs = format ? `?format=${encodeURIComponent(normalizeFormat(format))}` : "";
    const res = await fetch("/api/teams" + qs);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Could not load saved teams.");
    return data.teams || [];
  }

  async function loadTeam(teamId) {
    const res = await fetch(`/api/teams/${encodeURIComponent(teamId)}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Could not load team.");
    data.format = normalizeFormat(data.format);
    if (Array.isArray(data.team) && data.format === "gen9nationaldex") {
      data.team = data.team.map(p => ({ ...p, tera: "", teraType: "" }));
    }
    return data;
  }

  async function saveTeam({ name, format = "gen9ou", team = [], notes = "", tags = "", is_favorite = false, id = undefined }) {
    const payload = { name, format: normalizeFormat(format), team, notes, tags, is_favorite };
    if (id !== undefined && id !== null) payload.id = id;
    const res = await fetch("/api/teams", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Could not save team.");
    return data;
  }

  async function populateSelect(selectEl, { placeholder = "Library Team…", format = "" } = {}) {
    if (!selectEl) return [];
    try {
      const teams = await listTeams(format);
      selectEl.innerHTML = "";
      const defOpt = document.createElement("option");
      defOpt.value = "";
      defOpt.textContent = teams.length ? placeholder : "No saved teams yet";
      selectEl.appendChild(defOpt);
      teams.forEach(t => {
        const opt = document.createElement("option");
        opt.value = String(t.id);
        const star = t.is_favorite ? "★ " : "";
        opt.textContent = `${star}${t.name} [${formatLabel(t.format)} · ${t.count}/6]`;
        selectEl.appendChild(opt);
      });
      return teams;
    } catch {
      selectEl.innerHTML = `<option value="">Library unavailable</option>`;
      return [];
    }
  }

  window.PokemonPilotLib = {
    normalizeFormat,
    formatLabel,
    toShowdownPaste,
    listTeams,
    loadTeam,
    saveTeam,
    populateSelect,
  };
})();
