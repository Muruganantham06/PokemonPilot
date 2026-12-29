function sendToActiveTab(payload) {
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
        ? (resp.paused ? "Paused (read-only)" : "Monitoring active (read-only)")
        : "Stopped (read-only)";
    });
  });
}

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
