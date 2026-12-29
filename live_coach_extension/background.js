const ALLOWED_BASES = new Set([
  "http://127.0.0.1:5000",
  "http://localhost:5000",
  "https://pokemonpilot.onrender.com"
]);
const DEFAULT_BASE = "http://127.0.0.1:5000";
const seenNotifications = new Set();

function resolveApiBase(cb) {
  chrome.storage.local.get(["apiBase", "baSessionId"], res => {
    const raw = String(res?.apiBase || DEFAULT_BASE).replace(/\/+$/, "");
    const safe = ALLOWED_BASES.has(raw) ? raw : DEFAULT_BASE;
    cb(safe, String(res?.baSessionId || "").trim());
  });
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || !msg.type) return;

  if (msg.type === "PP_OPEN_SIDEPANEL") {
    if (chrome.sidePanel && sender.tab?.windowId) {
      chrome.sidePanel.open({ windowId: sender.tab.windowId })
        .then(() => sendResponse({ ok: true }))
        .catch(err => sendResponse({ ok: false, error: String(err) }));
      return true;
    }
    sendResponse({ ok: false, error: "Chrome Side Panel API unavailable." });
    return;
  }

  if (msg.type === "PP_BA_LOG") {
    resolveApiBase((apiBase, storedSid) => {
      const sid = String(msg.session_id || storedSid || "").trim();
      if (!sid) {
        sendResponse({ ok: false, data: { error: "No Battle Assistant Session ID set in extension popup." } });
        return;
      }
      fetch(`${apiBase}/api/battle-assistant/sessions/${encodeURIComponent(sid)}/log`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ log: msg.log || "", replace: Boolean(msg.replace) })
      })
        .then(async r => ({ ok: r.ok, data: await r.json() }))
        .then(res => sendResponse(res))
        .catch(err => sendResponse({ ok: false, data: { error: String(err) } }));
    });
    return true;
  }

  if (msg.type === "PP_REGISTER") {
    const tabId = sender.tab ? `tab-${sender.tab.id}` : msg.tab_id;
    resolveApiBase(apiBase => {
      fetch(`${apiBase}/api/live-coach/session/register`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          tab_id: tabId,
          battle_id: msg.battle_id,
          format_id: msg.format_id,
          username: msg.username
        })
      })
        .then(async r => ({ ok: r.ok, data: await r.json() }))
        .then(res => sendResponse(res))
        .catch(err => sendResponse({ ok: false, data: { error: String(err) } }));
    });
    return true;
  }

  if (msg.type === "PP_OBSERVE") {
    const tabId = sender.tab ? `tab-${sender.tab.id}` : msg.tab_id;
    resolveApiBase(apiBase => {
      fetch(`${apiBase}/api/live-coach/session/${encodeURIComponent(tabId)}/observe`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(msg.payload || {})
      })
        .then(async r => ({ ok: r.ok, data: await r.json() }))
        .then(res => {
          if (res.ok && Array.isArray(res.data?.notifications) && msg.notifications_enabled) {
            for (const ev of res.data.notifications) {
              const key = `${msg.battle_id || tabId}:${ev.turn}:${ev.kind}:${ev.title}`;
              if (!seenNotifications.has(key)) {
                seenNotifications.add(key);
                chrome.notifications.create(key, {
                  type: "basic",
                  iconUrl: "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+X2ZkAAAAASUVORK5CYII=",
                  title: `PokémonPilot: ${ev.title}`,
                  message: ev.message
                });
              }
            }
          }
          sendResponse(res);
        })
        .catch(err => sendResponse({ ok: false, data: { error: String(err) } }));
    });
    return true;
  }

  if (msg.type === "PP_CONTROL") {
    const tabId = msg.tab_id;
    resolveApiBase(apiBase => {
      fetch(`${apiBase}/api/live-coach/session/${encodeURIComponent(tabId)}/control`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: msg.action })
      })
        .then(async r => ({ ok: r.ok, data: await r.json() }))
        .then(res => sendResponse(res))
        .catch(err => sendResponse({ ok: false, data: { error: String(err) } }));
    });
    return true;
  }

  if (msg.type === "PP_GET_CONFIG") {
    resolveApiBase(apiBase => {
      fetch(`${apiBase}/api/live-coach/config`)
        .then(r => r.json())
        .then(data => sendResponse({ ok: true, data }))
        .catch(err => sendResponse({ ok: false, error: String(err) }));
    });
    return true;
  }
});
