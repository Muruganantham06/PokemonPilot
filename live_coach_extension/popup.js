function saveSettings() {
  const apiBase = document.getElementById("apiBase").value;
  const baSessionId = document.getElementById("baSessionId").value.trim();
  chrome.storage.local.set({ apiBase, baSessionId });
  document.getElementById("openDashLink").href = `${apiBase}/battle-assistant`;
}

function sendToActiveTab(payload) {
  saveSettings();
  chrome.tabs.query({ active: true, currentWindow: true }, tabs => {
    const tab = tabs[0];
    if (!tab || !tab.id) return;
    chrome.tabs.sendMessage(tab.id, { type: "PP_SET_STATE", ...payload }, resp => {
      const st = document.getElementById("status");
      if (chrome.runtime.lastError || !resp) {
        st.textContent = "Open a play.pokemonshowdown.com battle tab first.";
        return;
      }
      st.textContent = resp.monitoring
        ? (resp.paused ? "Paused (read-only)" : "Monitoring active in Chrome (read-only)")
        : "Stopped (read-only)";
    });
  });
}

chrome.storage.local.get(["apiBase", "baSessionId"], res => {
  const base = res?.apiBase || "http://127.0.0.1:5000";
  const sel = document.getElementById("apiBase");
  if ([...sel.options].some(o => o.value === base)) sel.value = base;
  document.getElementById("baSessionId").value = res?.baSessionId || "";
  document.getElementById("openDashLink").href = `${sel.value}/battle-assistant`;
});

document.getElementById("apiBase").addEventListener("change", saveSettings);
document.getElementById("baSessionId").addEventListener("input", saveSettings);

document.getElementById("startBtn").addEventListener("click", () => sendToActiveTab({
  action: "start",
  overlayVisible: document.getElementById("ovToggle").checked,
  notificationsEnabled: document.getElementById("nfToggle").checked
}));
document.getElementById("pauseBtn").addEventListener("click", () => sendToActiveTab({ action: "pause" }));
document.getElementById("resumeBtn").addEventListener("click", () => sendToActiveTab({ action: "resume" }));
document.getElementById("stopBtn").addEventListener("click", () => sendToActiveTab({ action: "stop" }));
document.getElementById("ovToggle").addEventListener("change", e => sendToActiveTab({ overlayVisible: e.target.checked }));
document.getElementById("nfToggle").addEventListener("change", e => sendToActiveTab({ notificationsEnabled: e.target.checked }));
document.getElementById("sidePanelBtn").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "PP_OPEN_SIDEPANEL" }, resp => {
    const st = document.getElementById("status");
    st.textContent = resp?.ok ? "Side Panel opened!" : (resp?.error || "Click extension icon in Chrome toolbar to pin Side Panel.");
  });
});
