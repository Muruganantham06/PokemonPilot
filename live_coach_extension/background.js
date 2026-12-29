const API_BASE = "http://127.0.0.1:5000";
const seenNotifications = new Set();

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || !msg.type) return;

  if (msg.type === "PP_REGISTER") {
    const tabId = sender.tab ? `tab-${sender.tab.id}` : msg.tab_id;
    fetch(`${API_BASE}/api/live-coach/session/register`, {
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
    return true;
  }

  if (msg.type === "PP_OBSERVE") {
    const tabId = sender.tab ? `tab-${sender.tab.id}` : msg.tab_id;
    fetch(`${API_BASE}/api/live-coach/session/${encodeURIComponent(tabId)}/observe`, {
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
    return true;
  }

  if (msg.type === "PP_CONTROL") {
    const tabId = msg.tab_id;
    fetch(`${API_BASE}/api/live-coach/session/${encodeURIComponent(tabId)}/control`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: msg.action })
    })
      .then(async r => ({ ok: r.ok, data: await r.json() }))
      .then(res => sendResponse(res))
      .catch(err => sendResponse({ ok: false, data: { error: String(err) } }));
    return true;
  }

  if (msg.type === "PP_GET_CONFIG") {
    fetch(`${API_BASE}/api/live-coach/config`)
      .then(r => r.json())
      .then(data => sendResponse({ ok: true, data }))
      .catch(err => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
});
