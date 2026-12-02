// Readable source of the bookmarklet in README.md. Replace API and TOKEN, then minify to one line with a
// `javascript:` prefix (the README has the ready-made line). Sends the rendered DOM + URL of the current tab to
// RivalWatch's manual snapshot endpoint, only when you click the bookmark.
(() => {
  const API = "http://127.0.0.1:8000";
  const TOKEN = "PASTE_YOUR_CAPTURE_TOKEN";
  fetch(API + "/api/snapshots/manual", {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: "Bearer " + TOKEN },
    body: JSON.stringify({ url: location.href, title: document.title, content: document.documentElement.outerHTML }),
  })
    .then((r) => r.json().then((b) => alert(r.ok
      ? `RivalWatch: snapshot #${b.snapshot && b.snapshot.id} (${b.status}), ${b.meaningful_changes} change(s) queued for review`
      : `RivalWatch: ${typeof b.detail === "string" ? b.detail : r.status}`)))
    .catch((e) => alert("RivalWatch unreachable (or blocked by this page's Content-Security-Policy): " + e));
})();
