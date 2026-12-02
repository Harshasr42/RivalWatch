const DEFAULTS = { apiUrl: "http://127.0.0.1:8000", token: "" };
const $ = (id) => document.getElementById(id);
const LOCAL = /^http:\/\/(127\.0\.0\.1|localhost):8000$/;

chrome.storage.sync.get(DEFAULTS).then(({ apiUrl, token }) => {
  $("apiUrl").value = apiUrl;
  $("token").value = token;
});

$("save").addEventListener("click", async () => {
  let origin;
  try {
    origin = new URL($("apiUrl").value.trim() || DEFAULTS.apiUrl).origin;
  } catch {
    $("saved").textContent = "That is not a valid URL.";
    return;
  }
  if (!LOCAL.test(origin)) { // reaching another host needs an explicit, user-granted permission
    const granted = await chrome.permissions.request({ origins: [origin + "/*"] });
    if (!granted) { $("saved").textContent = `Permission to reach ${origin} was not granted.`; return; }
  }
  await chrome.storage.sync.set({ apiUrl: origin, token: $("token").value.trim() });
  $("saved").textContent = "Saved.";
});
