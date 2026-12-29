(() => {
  const DB_NAME = "pokemonpilot_local_teams";
  const DB_VERSION = 1;
  const STORE = "teams";
  const STAT_LABELS = { hp: "HP", atk: "Atk", def: "Def", spa: "SpA", spd: "SpD", spe: "Spe" };

  let _dbPromise = null;

  function _uuid() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return window.crypto.randomUUID();
    }
    return "t_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 10);
  }

  function _openDB() {
    if (_dbPromise) return _dbPromise;
    _dbPromise = new Promise((resolve, reject) => {
      if (!window.indexedDB) {
        return reject(new Error("IndexedDB is not supported in this browser."));
      }
      const req = window.indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(STORE)) {
          const os = db.createObjectStore(STORE, { keyPath: "id" });
          os.createIndex("format", "format", { unique: false });
          os.createIndex("updatedAt", "updatedAt", { unique: false });
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error || new Error("Could not open local IndexedDB storage."));
    });
    return _dbPromise;
  }

  function _inferGen(formatId) {
    const m = String(formatId || "gen9ou").toLowerCase().match(/^gen(\d+)/);
    return m ? Number(m[1]) : 9;
  }

  function _normalizeTeamRecord(input) {
    const now = new Date().toISOString();
    const fmt = String(input.format || "gen9ou").trim().toLowerCase();
    const pokemon = Array.isArray(input.pokemon || input.team) ? (input.pokemon || input.team).slice(0, 6) : [];
    return {
      id: input.id || _uuid(),
      name: String(input.name || "Untitled Team").trim().slice(0, 80) || "Untitled Team",
      format: fmt === "nationaldex" ? "gen9nationaldex" : fmt,
      gen: Number(input.gen || _inferGen(fmt)),
      notes: String(input.notes || "").slice(0, 400),
      tags: Array.isArray(input.tags)
        ? input.tags.map(t => String(t || "").trim().toLowerCase()).filter(Boolean).slice(0, 8)
        : String(input.tags || "").split(",").map(t => t.trim().toLowerCase()).filter(Boolean).slice(0, 8),
      pokemon,
      createdAt: input.createdAt || now,
      updatedAt: now,
    };
  }

  function toShowdownPaste(teamObjOrList, formatId = "") {
    const list = Array.isArray(teamObjOrList) ? teamObjOrList : (teamObjOrList?.pokemon || teamObjOrList?.team || []);
    const fmt = String(formatId || teamObjOrList?.format || "gen9ou").toLowerCase();
    const allowTera = fmt.startsWith("gen9") && !fmt.includes("nationaldex");
    return list.map(p => {
      const sp = p.species || p.name || "Unknown";
      const head = p.nickname && p.nickname !== sp ? `${p.nickname} (${sp})` : sp;
      let out = head + (p.gender ? ` (${p.gender})` : "") + (p.item ? ` @ ${p.item}` : "") + "\n";
      if (p.ability) out += `Ability: ${p.ability}\n`;
      if (p.level && Number(p.level) !== 100) out += `Level: ${p.level}\n`;
      if (p.shiny) out += "Shiny: Yes\n";
      const tera = p.teraType || p.tera || "";
      if (allowTera && tera) out += `Tera Type: ${tera}\n`;
      const evParts = Object.keys(STAT_LABELS).filter(s => (Number(p.evs?.[s]) || 0) > 0).map(s => `${p.evs[s]} ${STAT_LABELS[s]}`);
      if (evParts.length) out += `EVs: ${evParts.join(" / ")}\n`;
      if (p.nature) out += `${p.nature} Nature\n`;
      const ivParts = Object.keys(STAT_LABELS).filter(s => (p.ivs?.[s] ?? 31) !== 31).map(s => `${p.ivs[s]} ${STAT_LABELS[s]}`);
      if (ivParts.length) out += `IVs: ${ivParts.join(" / ")}\n`;
      (p.moves || []).filter(Boolean).slice(0, 4).forEach(m => { out += `- ${m}\n`; });
      return out.trim();
    }).join("\n\n");
  }

  async function saveTeam(input) {
    const db = await _openDB();
    const rec = _normalizeTeamRecord(input);
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, "readwrite");
      tx.objectStore(STORE).put(rec);
      tx.oncomplete = () => resolve(rec);
      tx.onerror = () => {
        const err = tx.error;
        if (err && err.name === "QuotaExceededError") {
          reject(new Error("Browser storage quota exceeded. Export a backup and remove unused teams."));
        } else {
          reject(err || new Error("Failed to save team locally."));
        }
      };
    });
  }

  async function getTeam(id) {
    const db = await _openDB();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, "readonly");
      const req = tx.objectStore(STORE).get(id);
      req.onsuccess = () => resolve(req.result || null);
      req.onerror = () => reject(req.error || new Error("Failed to read local team."));
    });
  }

  async function listTeams({ q = "", format = "", gen = "" } = {}) {
    const db = await _openDB();
    const all = await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, "readonly");
      const req = tx.objectStore(STORE).getAll();
      req.onsuccess = () => resolve(Array.isArray(req.result) ? req.result : []);
      req.onerror = () => reject(req.error || new Error("Failed to list local teams."));
    });
    const ql = String(q || "").trim().toLowerCase();
    const fl = String(format || "").trim().toLowerCase();
    const gl = gen ? Number(gen) : 0;
    return all
      .filter(t => {
        if (fl && String(t.format || "").toLowerCase() !== fl) return false;
        if (gl && Number(t.gen || _inferGen(t.format)) !== gl) return false;
        if (ql) {
          const hay = [
            t.name || "",
            t.format || "",
            (t.tags || []).join(" "),
            t.notes || "",
            ...(t.pokemon || []).map(p => `${p.species || p.name || ""} ${p.item || ""} ${p.ability || ""}`),
          ].join(" ").toLowerCase();
          if (!hay.includes(ql)) return false;
        }
        return true;
      })
      .sort((a, b) => String(b.updatedAt || "").localeCompare(String(a.updatedAt || "")));
  }

  async function renameTeam(id, newName) {
    const cur = await getTeam(id);
    if (!cur) throw new Error("Team not found in local storage.");
    const clean = String(newName || "").trim().slice(0, 80);
    if (!clean) throw new Error("Team name cannot be empty.");
    cur.name = clean;
    return saveTeam(cur);
  }

  async function duplicateTeam(id) {
    const cur = await getTeam(id);
    if (!cur) throw new Error("Team not found in local storage.");
    return saveTeam({
      ...JSON.parse(JSON.stringify(cur)),
      id: _uuid(),
      name: `${cur.name} (Copy)`.slice(0, 80),
      createdAt: new Date().toISOString(),
    });
  }

  async function deleteTeam(id) {
    const db = await _openDB();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, "readwrite");
      tx.objectStore(STORE).delete(id);
      tx.oncomplete = () => resolve(true);
      tx.onerror = () => reject(tx.error || new Error("Failed to delete local team."));
    });
  }

  async function exportAllBackup() {
    const teams = await listTeams();
    return {
      app: "PokemonPilot",
      storage: "indexeddb-local",
      version: 1,
      exportedAt: new Date().toISOString(),
      count: teams.length,
      teams,
    };
  }

  async function importBackup(payload) {
    const list = Array.isArray(payload) ? payload : (Array.isArray(payload?.teams) ? payload.teams : []);
    if (!list.length) throw new Error("Backup file contains no teams.");
    let imported = 0;
    for (const raw of list) {
      if (!raw || typeof raw !== "object") continue;
      await saveTeam({
        ...raw,
        id: raw.id || _uuid(),
      });
      imported++;
    }
    return { imported };
  }

  async function estimateStorage() {
    const teams = await listTeams();
    const approxBytes = new Blob([JSON.stringify(teams)]).size;
    if (navigator.storage && typeof navigator.storage.estimate === "function") {
      try {
        const est = await navigator.storage.estimate();
        return {
          teamCount: teams.length,
          approxTeamBytes: approxBytes,
          usageBytes: est.usage || approxBytes,
          quotaBytes: est.quota || 0,
        };
      } catch {}
    }
    return { teamCount: teams.length, approxTeamBytes: approxBytes, usageBytes: approxBytes, quotaBytes: 0 };
  }

  function downloadFile(filename, content, mime = "application/json") {
    const blob = new Blob([content], { type: mime });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 500);
  }

  window.PPLocalTeams = {
    DB_NAME,
    saveTeam,
    getTeam,
    listTeams,
    renameTeam,
    duplicateTeam,
    deleteTeam,
    toShowdownPaste,
    exportAllBackup,
    importBackup,
    estimateStorage,
    downloadFile,
  };
})();
