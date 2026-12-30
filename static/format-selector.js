(() => {
  const ACTIVE_KEY = "pokemonpilot-active-format";
  const FAV_KEY = "pokemonpilot-fav-formats";
  const RECENT_KEY = "pokemonpilot-recent-formats";

  let registry = null;
  let activeCategory = "all";
  let focusedFormatId = null;

  function readJSON(key, fallback) {
    try { return JSON.parse(localStorage.getItem(key) || "null") ?? fallback; } catch { return fallback; }
  }
  function writeJSON(key, val) {
    try { localStorage.setItem(key, JSON.stringify(val)); } catch {}
  }

  function getActiveFormatId() {
    try {
      const saved = localStorage.getItem(ACTIVE_KEY);
      if (saved) return saved;
      const favs = getFavorites();
      if (Array.isArray(favs) && favs.length) return favs[0];
      const prefs = JSON.parse(localStorage.getItem("pokemonpilot-prefs") || "{}");
      return prefs.format || "gen9ou";
    } catch { return "gen9ou"; }
  }
  function getFavorites() { return readJSON(FAV_KEY, ["gen9ou", "gen9nationaldex", "gen9doublesou"]); }
  function getRecents() { return readJSON(RECENT_KEY, ["gen9ou"]); }

  function toggleFavorite(id) {
    const favs = new Set(getFavorites());
    if (favs.has(id)) favs.delete(id);
    else favs.add(id);
    writeJSON(FAV_KEY, [...favs]);
  }

  function setActiveFormat(id, emit = true) {
    try {
      localStorage.setItem(ACTIVE_KEY, id);
      const prefs = JSON.parse(localStorage.getItem("pokemonpilot-prefs") || "{}");
      prefs.format = id;
      localStorage.setItem("pokemonpilot-prefs", JSON.stringify(prefs));
    } catch {}
    const recents = [id, ...getRecents().filter(x => x !== id)].slice(0, 8);
    writeJSON(RECENT_KEY, recents);
    const fmt = registry?.formats?.find(f => f.id === id);
    updateTopBarBtn(fmt);
    renderGlobalRulesBar(fmt);
    if (emit && fmt) {
      window.dispatchEvent(new CustomEvent("pp:format-change", { detail: fmt }));
    }
    return fmt;
  }

  function renderGlobalRulesBar(fmt) {
    if (!fmt) return;
    const p = window.location.pathname || "/";
    if (p === "/" || p === "/index.html") return;
    const header = document.querySelector("header");
    if (!header) return;
    let bar = document.getElementById("ppGlobalRulesBar");
    if (!bar) {
      bar = document.createElement("div");
      bar.id = "ppGlobalRulesBar";
      header.insertAdjacentElement("afterend", bar);
    }
    const r = fmt.rules || {};
    const pills = (r.ruleSummary || []).slice(0, 9).map(txt => {
      const isMech = /ON$/.test(txt);
      const isWarn = /No Abilities|No Items|Max Lv|Auto Lv|EV Cap 66|Open Team Sheets/i.test(txt);
      return `<span class="pp-rb-pill ${isMech ? "mech-on" : isWarn ? "warn" : ""}">${esc(txt)}</span>`;
    }).join("");
    bar.innerHTML = `
      <b class="pp-rb-name">${esc(fmt.name)}</b>
      <span class="pp-rb-pill">${esc(fmt.gameType === "doubles" ? "Doubles" : fmt.gameType === "freeforall" ? "FFA" : "Singles")}</span>
      ${pills}
      <button type="button" class="pp-rb-btn" onclick="window.PPFormats && window.PPFormats.open()">Change Format</button>
    `;
  }

  function esc(v) {
    return String(v ?? "").replace(/[&<>"']/g, c => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
  }

  async function ensureRegistry() {
    if (registry) return registry;
    const res = await fetch("/api/formats");
    registry = await res.json();
    return registry;
  }

  function updateTopBarBtn(fmt) {
    const btn = document.getElementById("ppFormatBtn");
    if (!btn) return;
    const label = fmt ? fmt.shortName : getActiveFormatId();
    btn.textContent = `🌐 ${label}`;
  }

  function populateFormatSelect(selectEl, { filterFn = null, selectedId = null, groupByCategory = true } = {}) {
    if (!selectEl || !registry) return;
    const cur = selectedId || selectEl.value || getActiveFormatId();
    const list = (registry.formats || []).filter(f => (filterFn ? filterFn(f) : true));
    selectEl.innerHTML = "";
    const favIds = getFavorites();
    const favItems = favIds.map(id => list.find(f => f.id === id)).filter(Boolean);
    const favSet = new Set(favItems.map(f => f.id));

    if (groupByCategory) {
      if (favItems.length) {
        const fg = document.createElement("optgroup");
        fg.label = "★ Favorite Formats";
        favItems.forEach(f => {
          const opt = document.createElement("option");
          opt.value = f.id;
          opt.textContent = `★ ${f.name}`;
          fg.appendChild(opt);
        });
        selectEl.appendChild(fg);
      }
      for (const cat of registry.categories || []) {
        const items = cat.formatIds.map(id => list.find(f => f.id === id)).filter(f => f && !favSet.has(f.id));
        if (!items.length) continue;
        const og = document.createElement("optgroup");
        og.label = `${cat.icon} ${cat.label}`;
        items.forEach(f => {
          const opt = document.createElement("option");
          opt.value = f.id;
          opt.textContent = f.name;
          og.appendChild(opt);
        });
        selectEl.appendChild(og);
      }
    } else {
      const ordered = [...favItems, ...list.filter(f => !favSet.has(f.id))];
      ordered.forEach(f => {
        const opt = document.createElement("option");
        opt.value = f.id;
        opt.textContent = f.name;
        selectEl.appendChild(opt);
      });
    }
    if ([...selectEl.options].some(o => o.value === cur)) selectEl.value = cur;
  }

  function ensureModal() {
    let modal = document.getElementById("ppFormatModal");
    if (modal) return modal;
    modal = document.createElement("div");
    modal.id = "ppFormatModal";
    modal.hidden = true;
    modal.innerHTML = `
      <div class="ppf-card" role="dialog" aria-label="Format Selector">
        <div class="ppf-head">
          <div>
            <h3>Select Battle Format</h3>
            <small id="ppfMeta">Official Pokémon Showdown registry</small>
          </div>
          <button type="button" class="ppf-close" id="ppfCloseBtn">×</button>
        </div>
        <div class="ppf-search-bar">
          <input id="ppfSearch" placeholder="Search format (e.g. UU, NatDex, Champions, VGC, Gen 7, Random)...">
          <select id="ppfGameType">
            <option value="">All Modes</option>
            <option value="singles">Singles</option>
            <option value="doubles">Doubles</option>
            <option value="freeforall">Free-For-All</option>
          </select>
          <select id="ppfGen">
            <option value="">All Gens</option>
            <option value="9">Gen 9</option><option value="8">Gen 8</option><option value="7">Gen 7</option>
            <option value="6">Gen 6</option><option value="5">Gen 5</option><option value="4">Gen 4</option>
            <option value="3">Gen 3</option><option value="2">Gen 2</option><option value="1">Gen 1</option>
          </select>
        </div>
        <div class="ppf-body">
          <div class="ppf-cats" id="ppfCats"></div>
          <div class="ppf-list" id="ppfList"></div>
          <div class="ppf-detail" id="ppfDetail"></div>
        </div>
        <div class="ppf-foot" id="ppfFoot"></div>
      </div>
    `;
    document.body.appendChild(modal);

    modal.addEventListener("click", e => { if (e.target === modal) modal.hidden = true; });
    modal.querySelector("#ppfCloseBtn").addEventListener("click", () => { modal.hidden = true; });
    modal.querySelector("#ppfSearch").addEventListener("input", renderList);
    modal.querySelector("#ppfGameType").addEventListener("change", renderList);
    modal.querySelector("#ppfGen").addEventListener("change", renderList);
    return modal;
  }

  function renderCategories() {
    const el = document.getElementById("ppfCats");
    if (!el || !registry) return;
    const base = [
      { id: "all", label: "All Formats", icon: "📋" },
      { id: "favorites", label: "Favorites", icon: "★" },
      { id: "recent", label: "Recent", icon: "🕒" },
      ...(registry.categories || []),
    ];
    el.innerHTML = base.map(c =>
      `<button type="button" class="ppf-cat-btn ${activeCategory === c.id ? "active" : ""}" data-cat="${esc(c.id)}">${c.icon} ${esc(c.label)}</button>`
    ).join("");
    el.querySelectorAll(".ppf-cat-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        activeCategory = btn.dataset.cat;
        renderCategories();
        renderList();
      });
    });
  }

  function renderDetail(fmt) {
    const el = document.getElementById("ppfDetail");
    if (!el) return;
    if (!fmt) { el.innerHTML = `<div style="color:#94a3b8">Select a format to inspect its rules, mechanics, and capabilities.</div>`; return; }
    const mech = (label, on) => `<span class="ppf-mech ${on ? "on" : "off"}">${on ? "✓" : "✕"} ${label}</span>`;
    const caps = fmt.capabilities || {};
    const r = fmt.rules || {};
    const clauses = [
      r.speciesClause ? "Species Clause" : null,
      r.itemClause ? "Item Clause" : null,
      r.sleepClause ? "Sleep Clause" : null,
      r.sleepMovesClause ? "Sleep Moves Ban" : null,
      r.abilityClause ? "Ability Clause" : null,
      r.ohkoClause ? "OHKO Clause" : null,
      r.evasionClause ? "Evasion Clause" : null,
      r.openTeamSheets ? "Open Team Sheets" : null,
    ].filter(Boolean);
    const lvlTxt = r.adjustLevel ? `Auto-adjusted to Lv ${r.adjustLevel}` : (r.maxLevel && r.maxLevel < 100 ? `Max Lv ${r.maxLevel}` : `Default Lv ${r.defaultLevel || 100}`);
    const evTxt = (r.evLimit !== null && r.evLimit !== undefined) ? `Max ${r.evLimit} EVs` : (fmt.gen <= 2 ? "DVs / Stat Exp" : "No EV Cap");
    el.innerHTML = `
      <h4>${esc(fmt.name)}</h4>
      <div class="ppf-detail-row" style="color:#93c5fd"><code>${esc(fmt.id)}</code> · Gen ${fmt.gen} · ${esc(fmt.gameType)}</div>
      <div class="ppf-detail-row">${esc(fmt.description)}</div>
      <div class="ppf-detail-row"><b>Team:</b> ${fmt.isRandom ? "Auto-Generated" : `Constructed (max ${fmt.maxTeamSize}, pick ${fmt.pickedTeamSize})`}</div>
      <div class="ppf-detail-row"><b>Level & EVs:</b> ${esc(lvlTxt)} · ${esc(evTxt)}</div>
      ${clauses.length ? `<div class="ppf-detail-row"><b>Active Clauses:</b> ${esc(clauses.join(", "))}</div>` : ""}
      <div class="ppf-mech-pills">
        ${mech("Tera", fmt.allowTera)}
        ${mech("Mega", fmt.allowMega)}
        ${mech("Z-Moves", fmt.allowZ)}
        ${mech("Dynamax", fmt.allowDynamax)}
        ${mech("Abilities", fmt.allowAbilities !== false)}
        ${mech("Items", fmt.allowItems !== false)}
      </div>
      <div class="ppf-detail-row"><b>Supported in Pilot:</b><br>
        ${mech("Validator", caps.validator)} ${mech("Calc", caps.calculator)} ${mech("Builder", caps.builder)}
        ${mech("Arena", caps.arena)} ${mech("Coach", caps.live_coach)} ${mech("Meta Stats", caps.analytics)}
      </div>
      ${(fmt.banlist || []).length ? `<div class="ppf-detail-row"><b>Key Bans:</b> <span style="color:#fca5a5">${esc(fmt.banlist.slice(0, 8).join(", "))}${fmt.banlist.length > 8 ? ` (+${fmt.banlist.length - 8} more)` : ""}</span></div>` : ""}
      <button type="button" class="ppf-apply" id="ppfUseBtn">Use ${esc(fmt.shortName)}</button>
    `;
    el.querySelector("#ppfUseBtn")?.addEventListener("click", () => {
      setActiveFormat(fmt.id, true);
      document.getElementById("ppFormatModal").hidden = true;
    });
  }

  function renderList() {
    const el = document.getElementById("ppfList");
    if (!el || !registry) return;
    const q = (document.getElementById("ppfSearch")?.value || "").trim().toLowerCase();
    const gt = document.getElementById("ppfGameType")?.value || "";
    const gen = document.getElementById("ppfGen")?.value || "";
    const favs = new Set(getFavorites());
    const recents = getRecents();

    let items = (registry.formats || []).filter(f => {
      if (activeCategory === "favorites" && !favs.has(f.id)) return false;
      if (activeCategory === "recent" && !recents.includes(f.id)) return false;
      if (!["all", "favorites", "recent"].includes(activeCategory) && !(f.categories || []).includes(activeCategory)) return false;
      if (gt && f.gameType !== gt) return false;
      if (gen && String(f.gen) !== gen) return false;
      if (q) {
        const hay = `${f.id} ${f.name} ${f.description} ${(f.categories || []).join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    if (activeCategory === "favorites") {
      const favOrder = getFavorites();
      items.sort((a, b) => favOrder.indexOf(a.id) - favOrder.indexOf(b.id));
    } else if (activeCategory === "recent") {
      items.sort((a, b) => recents.indexOf(a.id) - recents.indexOf(b.id));
    }

    if (!items.length) {
      el.innerHTML = `<div style="padding:18px;text-align:center;color:#94a3b8">No verified formats match your filters.</div>`;
      renderDetail(null);
      return;
    }

    if (!items.some(i => i.id === focusedFormatId)) focusedFormatId = items[0].id;
    el.innerHTML = items.map(f => `
      <div class="ppf-item ${f.id === focusedFormatId ? "selected" : ""}" data-id="${esc(f.id)}">
        <div class="ppf-item-main">
          <div class="ppf-item-name">${esc(f.name)}</div>
          <div class="ppf-item-sub">
            <span class="ppf-badge">Gen ${f.gen}</span>
            <span class="ppf-badge ${f.gameType === "doubles" ? "doubles" : ""}">${esc(f.gameType)}</span>
            ${f.isChampions ? `<span class="ppf-badge champ">Champions</span>` : ""}
            ${f.isNationalDex ? `<span class="ppf-badge nd">NatDex</span>` : ""}
            ${f.isRandom ? `<span class="ppf-badge rand">Random</span>` : ""}
          </div>
        </div>
        <button type="button" class="ppf-star ${favs.has(f.id) ? "fav" : ""}" data-star="${esc(f.id)}" title="Favorite">${favs.has(f.id) ? "★" : "☆"}</button>
      </div>
    `).join("");

    el.querySelectorAll(".ppf-item").forEach(row => {
      row.addEventListener("click", e => {
        if (e.target.dataset.star) return;
        focusedFormatId = row.dataset.id;
        el.querySelectorAll(".ppf-item").forEach(r => r.classList.toggle("selected", r.dataset.id === focusedFormatId));
        renderDetail(registry.formats.find(f => f.id === focusedFormatId));
      });
      row.addEventListener("dblclick", () => {
        setActiveFormat(row.dataset.id, true);
        document.getElementById("ppFormatModal").hidden = true;
      });
    });
    el.querySelectorAll(".ppf-star").forEach(btn => {
      btn.addEventListener("click", e => {
        e.stopPropagation();
        toggleFavorite(btn.dataset.star);
        renderList();
      });
    });
    renderDetail(items.find(f => f.id === focusedFormatId) || items[0]);
  }

  async function open() {
    await ensureRegistry();
    const modal = ensureModal();
    focusedFormatId = getActiveFormatId();
    document.getElementById("ppfMeta").textContent =
      `${registry.totalFormats} verified formats · pokemon-showdown v${registry.packageVersion}`;
    const unavail = (registry.unavailableRequested || []).length;
    document.getElementById("ppfFoot").textContent = unavail
      ? `Only real formats present in pokemon-showdown v${registry.packageVersion} are listed (${unavail} rotating/unreleased requests excluded instead of faked). Double-click any format to select.`
      : `Official pokemon-showdown v${registry.packageVersion} registry.`;
    renderCategories();
    renderList();
    modal.hidden = false;
    document.getElementById("ppfSearch")?.focus();
  }

  function pinFavoriteFirst(id) {
    const favs = [id, ...getFavorites().filter(x => x !== id)];
    writeJSON(FAV_KEY, favs);
  }

  window.PPFormats = {
    ensureRegistry,
    open,
    getActiveFormatId,
    setActiveFormat,
    getFavorites,
    toggleFavorite,
    pinFavoriteFirst,
    populateFormatSelect,
    renderGlobalRulesBar,
    getFormat: id => registry?.formats?.find(f => f.id === id) || null,
    getRules: id => registry?.formats?.find(f => f.id === id)?.rules || null,
  };

  let initialized = false;
  async function initFormatSelector() {
    if (initialized) return;
    initialized = true;
    const nav = document.querySelector("header nav");
    if (nav && !document.getElementById("ppFormatBtn")) {
      const btn = document.createElement("button");
      btn.id = "ppFormatBtn";
      btn.type = "button";
      btn.title = "Global Format Selector (All verified Showdown formats)";
      btn.textContent = "🌐 Formats";
      btn.addEventListener("click", open);
      nav.appendChild(btn);
    }
    try {
      await ensureRegistry();
      const btn = document.getElementById("ppFormatBtn");
      if (btn && registry?.totalFormats) {
        btn.title = `Global Format Selector (${registry.totalFormats} verified Showdown formats)`;
      }
      const active = registry.formats.find(f => f.id === getActiveFormatId()) || registry.formats[0];
      updateTopBarBtn(active);
      renderGlobalRulesBar(active);
      window.dispatchEvent(new CustomEvent("pp:formats-ready", { detail: registry }));
    } catch {}
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initFormatSelector);
  } else {
    initFormatSelector();
  }
})();
