// Runs only when the user clicks "Send to RivalWatch": reads the active tab's rendered DOM (activeTab + scripting)
// and POSTs it to /api/snapshots/manual with the user's capture token. Nothing is collected in the background.
const DEFAULTS = { apiUrl: "http://127.0.0.1:8000", token: "" };
const MAX_CHARS = 5_000_000; // backend limit
const $ = (id) => document.getElementById(id);

function show(text, kind) {
  const el = $("status");
  el.textContent = text;
  el.className = kind || "";
}

async function send() {
  const { apiUrl, token } = await chrome.storage.sync.get(DEFAULTS);
  if (!token) {
    show("Set your capture token in Options first (CAPTURE_TOKEN from RivalWatch's .env).", "err");
    return;
  }
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !tab.id || !/^https?:/.test(tab.url || "")) {
    show("Open the competitor's web page in this tab first.", "err");
    return;
  }
  $("send").disabled = true;
  show("Reading the page…");
  try {
    const [{ result }] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => ({ url: location.href, title: document.title, html: document.documentElement.outerHTML }),
    });
    if (result.html.length > MAX_CHARS) throw new Error("page is larger than 5 MB; use the paste option in RivalWatch");
    show("Sending to RivalWatch…");
    const r = await fetch(apiUrl.replace(/\/+$/, "") + "/api/snapshots/manual", {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify({ url: result.url, title: result.title, content: result.html }),
    });
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof body.detail === "string" ? body.detail : `HTTP ${r.status}`);
    show(`Snapshot #${body.snapshot ? body.snapshot.id : "?"} stored (${body.status}).\n` +
         `${body.meaningful_changes} meaningful change(s), queued for review.`, "ok");
  } catch (e) {
    show(`Not sent: ${e && e.message ? e.message : e}`, "err");
  } finally {
    $("send").disabled = false;
  }
}

$("send").addEventListener("click", send);
chrome.tabs.query({ active: true, currentWindow: true }).then(([tab]) => {
  if (tab && tab.url) $("target").textContent = `Sends ${new URL(tab.url).host} (rendered DOM + URL) to RivalWatch.`;
}).catch(() => {});
