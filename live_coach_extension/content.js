/*
 * PokémonPilot Private Live Battle Coach — Content Script (STRICTLY READ-ONLY)
 *
 * Security & Read-Only Guarantee:
 *  - NEVER clicks moves or switches Pokémon.
 *  - NEVER submits battle choices or modifies Showdown controls.
 *  - Only observes DOM text via read-only MutationObserver on the user's authorized active tab.
 */
(() => {
  "use strict";

  const OVERLAY_ID = "pokemonpilot-live-coach-overlay";
  let state = {
    monitoring: false,
    paused: false,
    overlayVisible: true,
    minimized: false,
    notificationsEnabled: true,
    registeredBattleId: null,
    lastDigest: "",
    observer: null,
    debounceTimer: null,
    config: null
  };

  function getBattleIdFromUrl() {
    const hash = String(window.location.hash || window.location.pathname || "");
    const m = hash.match(/(battle-[a-z0-9-]+)/i);
    return m ? m[1].toLowerCase() : null;
  }

  function detectFormatFromBattleId(battleId) {
    const m = String(battleId || "").match(/^battle-([a-z0-9]+)-/i);
    return m ? m[1].toLowerCase() : "gen9ou";
  }

  function readAvailableMovesReadOnly() {
    const buttons = document.querySelectorAll(".movemenu button");
    const moves = [];
    for (const btn of buttons) {
      const txt = String(btn.innerText || "").split("\n").map(s => s.trim()).filter(Boolean);
      if (!txt.length) continue;
      moves.push({
        name: txt[0],
        pp: txt[txt.length - 1] || ""
      });
    }
    return moves.slice(0, 4);
  }

  function readBattleLogReadOnly() {
    const logEl = document.querySelector(".battle-log");
    return logEl ? String(logEl.innerText || "") : "";
  }

  function ensureOverlay() {
    let box = document.getElementById(OVERLAY_ID);
    if (box) return box;

    box = document.createElement("div");
    box.id = OVERLAY_ID;
    box.style.cssText =
      "position:fixed;bottom:16px;right:16px;z-index:2147483000;width:300px;" +
      "background:#1b2029;color:#edf2f9;border:1px solid #5f82b0;border-radius:10px;" +
      "font:12px/1.4 Verdana,Arial,sans-serif;box-shadow:0 10px 28px rgba(0,0,0,.55);overflow:hidden;";

    box.innerHTML = `
      <div id="pp-drag-head" style="display:flex;align-items:center;justify-content:space-between;padding:7px 10px;background:#2f3e54;cursor:move;user-select:none;border-bottom:1px solid #4c6485">
        <b style="color:#fff;font-size:12px">⚡ PokémonPilot Coach <span style="font-size:9px;color:#8cf0be;font-weight:normal">(Read-Only)</span></b>
        <span style="display:flex;gap:4px">
          <button id="pp-min-btn" title="Minimize/Maximize" style="background:#243040;color:#dce8fa;border:1px solid #4c6485;border-radius:3px;padding:1px 6px;cursor:pointer;font-size:11px">_</button>
          <button id="pp-close-btn" title="Hide Overlay" style="background:#243040;color:#ff9aa3;border:1px solid #6b4148;border-radius:3px;padding:1px 6px;cursor:pointer;font-size:11px">×</button>
        </span>
      </div>
      <div id="pp-body" style="padding:9px 10px">
        <div id="pp-status" style="font-size:10.5px;color:#9eb5d4;margin-bottom:6px">Waiting for active Showdown battle...</div>
        <div id="pp-matchup" style="font-weight:bold;color:#fff;margin-bottom:5px;display:none"></div>
        <div id="pp-rec-card" style="background:#252c38;border:1px solid #3f506b;border-radius:6px;padding:7px;margin-bottom:6px;display:none">
          <div id="pp-best" style="color:#8cf0be;font-weight:bold;font-size:13px"></div>
          <div id="pp-dmg" style="color:#ffd08a;font-size:11px;margin-top:2px"></div>
          <div id="pp-why" style="color:#d6e2f5;font-size:11px;margin-top:3px"></div>
          <div id="pp-alt" style="color:#9eb5d4;font-size:10.5px;margin-top:3px"></div>
          <div id="pp-risk" style="color:#ff9aa3;font-size:10.5px;margin-top:3px"></div>
        </div>
        <div id="pp-wp" style="font-size:10.5px;color:#b8cde8;margin-bottom:4px;display:none"></div>
        <div id="pp-updated" style="font-size:10px;color:#7e91ad">Read-only observer active.</div>
      </div>
    `;
    document.body.appendChild(box);

    // Draggable header
    const head = box.querySelector("#pp-drag-head");
    let dragging = false, startX = 0, startY = 0, startLeft = 0, startTop = 0;
    head.addEventListener("mousedown", e => {
      if (e.target.tagName === "BUTTON") return;
      dragging = true;
      const rect = box.getBoundingClientRect();
      startX = e.clientX;
      startY = e.clientY;
      startLeft = rect.left;
      startTop = rect.top;
      box.style.right = "auto";
      box.style.bottom = "auto";
      box.style.left = `${rect.left}px`;
      box.style.top = `${rect.top}px`;
    });
    document.addEventListener("mousemove", e => {
      if (!dragging) return;
      const nx = Math.max(4, Math.min(window.innerWidth - box.offsetWidth - 4, startLeft + (e.clientX - startX)));
      const ny = Math.max(4, Math.min(window.innerHeight - 40, startTop + (e.clientY - startY)));
      box.style.left = `${nx}px`;
      box.style.top = `${ny}px`;
    });
    document.addEventListener("mouseup", () => { dragging = false; });

    box.querySelector("#pp-min-btn").addEventListener("click", () => {
      state.minimized = !state.minimized;
      box.querySelector("#pp-body").style.display = state.minimized ? "none" : "block";
    });
    box.querySelector("#pp-close-btn").addEventListener("click", () => {
      state.overlayVisible = false;
      box.style.display = "none";
    });
    return box;
  }

  function renderObservation(data) {
    const box = ensureOverlay();
    box.style.display = state.overlayVisible ? "block" : "none";
    const statusEl = box.querySelector("#pp-status");
    const matchEl = box.querySelector("#pp-matchup");
    const cardEl = box.querySelector("#pp-rec-card");
    const wpEl = box.querySelector("#pp-wp");
    const updEl = box.querySelector("#pp-updated");

    const st = data.state || {};
    const rec = data.recommendation || null;
    const wp = data.win_probability || null;

    statusEl.textContent = st.ended
      ? `Battle finished · Winner: ${st.winner || "—"}`
      : `Turn ${st.turn || 0} · ${data.session?.username_matched ? "User verified" : "Observing"}`;

    if (st.player_active || st.opp_active) {
      matchEl.style.display = "block";
      matchEl.textContent = `${st.player_active || "?"} (${st.player_hp}%) vs ${st.opp_active || "?"} (${st.opp_hp}%)`;
    }

    if (rec && rec.best_action) {
      cardEl.style.display = "block";
      const b = rec.best_action;
      box.querySelector("#pp-best").textContent = `Best: ${b.label} (${b.score}/100)`;
      box.querySelector("#pp-dmg").textContent = [
        b.damage_range ? `Dmg: ${b.damage_range}` : "",
        b.ko_note ? `KO: ${b.ko_note}` : ""
      ].filter(Boolean).join(" · ") || "Utility / Switch recommendation";
      box.querySelector("#pp-why").textContent = (b.reasons || []).slice(0, 2).join(" · ");
      box.querySelector("#pp-alt").textContent = rec.alternative
        ? `Alt: ${rec.alternative.label} (${rec.alternative.score}/100)`
        : "";
      box.querySelector("#pp-risk").textContent = (rec.risks || []).length
        ? `Risk: ${rec.risks[0]}`
        : "";
    } else {
      cardEl.style.display = "none";
    }

    if (wp) {
      wpEl.style.display = "block";
      wpEl.textContent = `Win Prob: You ${wp.player_win_pct}% / Opp ${wp.opponent_win_pct}% · Conf: ${wp.model_confidence_label}`;
    }

    updEl.textContent = `Updated ${new Date().toLocaleTimeString()} · Read-only`;
  }

  function sendObservation() {
    if (!state.monitoring || state.paused) return;
    const battleId = getBattleIdFromUrl();
    if (!battleId) return;
    const logText = readBattleLogReadOnly();
    if (!logText) return;
    const digest = `${battleId}:${logText.length}:${logText.slice(-120)}`;
    if (digest === state.lastDigest) return;
    state.lastDigest = digest;

    const send = () => {
      chrome.runtime.sendMessage({
        type: "PP_OBSERVE",
        battle_id: battleId,
        notifications_enabled: state.notificationsEnabled,
        payload: {
          battle_log: logText,
          available_moves: readAvailableMovesReadOnly()
        }
      }, resp => {
        if (resp && resp.ok && resp.data && !resp.data.skipped) {
          renderObservation(resp.data);
        } else if (resp && resp.data?.error) {
          const box = ensureOverlay();
          box.querySelector("#pp-status").textContent = resp.data.error;
        }
      });
    };

    if (state.registeredBattleId !== battleId) {
      chrome.runtime.sendMessage({
        type: "PP_REGISTER",
        battle_id: battleId,
        format_id: detectFormatFromBattleId(battleId),
        username: state.config?.username || ""
      }, reg => {
        if (reg && reg.ok) {
          state.registeredBattleId = battleId;
          send();
        } else {
          const box = ensureOverlay();
          box.querySelector("#pp-status").textContent = reg?.data?.error || "Complete Privacy Checklist in Live Coach.";
        }
      });
    } else {
      send();
    }
  }

  function startObserver() {
    state.monitoring = true;
    state.paused = false;
    ensureOverlay();
    if (state.observer) state.observer.disconnect();
    state.observer = new MutationObserver(() => {
      clearTimeout(state.debounceTimer);
      state.debounceTimer = setTimeout(sendObservation, 350);
    });
    state.observer.observe(document.body, { childList: true, subtree: true, characterData: true });
    sendObservation();
  }

  function stopObserver() {
    state.monitoring = false;
    state.paused = false;
    if (state.observer) {
      state.observer.disconnect();
      state.observer = null;
    }
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg || !msg.type) return;
    if (msg.type === "PP_SET_STATE") {
      if (typeof msg.overlayVisible === "boolean") {
        state.overlayVisible = msg.overlayVisible;
        const box = document.getElementById(OVERLAY_ID);
        if (box) box.style.display = state.overlayVisible ? "block" : "none";
      }
      if (typeof msg.notificationsEnabled === "boolean") {
        state.notificationsEnabled = msg.notificationsEnabled;
      }
      if (msg.action === "start") startObserver();
      if (msg.action === "pause") state.paused = true;
      if (msg.action === "resume") { state.paused = false; sendObservation(); }
      if (msg.action === "stop") stopObserver();
      sendResponse({ ok: true, monitoring: state.monitoring, paused: state.paused });
    }
  });

  chrome.runtime.sendMessage({ type: "PP_GET_CONFIG" }, resp => {
    if (resp && resp.ok && resp.data) {
      state.config = resp.data;
      state.overlayVisible = Boolean(resp.data.overlay_enabled);
      state.notificationsEnabled = Boolean(resp.data.notifications_enabled);
    }
  });
})();
