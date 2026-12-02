# RivalWatch browser capture

Some competitor pages can't be collected automatically: `robots.txt` disallows RivalWatch, or the site blocks
automated requests (`ROBOTS_DISALLOWED` / `HTTP_BLOCKED`). RivalWatch never works around a block. Instead, you send
the page you are viewing in your own browser. It goes to `POST /api/snapshots/manual` and runs through the same
cleaner → extractor → diff → Evidence Gate path as a collected page. It is stored with the `user_snapshot` lane, and its
changes wait in the review queue like every other change.

A capture only happens when you click. Nothing runs in the background.

## 1. Enable the endpoint

Add a token to the repository's `.env` (16+ characters), then restart the backend:

```
CAPTURE_TOKEN=<python -c "import secrets; print(secrets.token_urlsafe(24))">
```

The token only allows posting manual snapshots. Without it, the endpoint answers `503`.
The page has to belong to a company you already track: the URL's host must match the company's domain. Otherwise the
endpoint answers `404`.

## 2a. Chrome extension (recommended)

1. Open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked**, and pick `browser-capture/extension`.
2. Open the extension's **Options**. Set the API URL (default `http://127.0.0.1:8000`, the backend, not the web app)
   and paste the capture token.
3. On a competitor page, click the RivalWatch icon, then **Send to RivalWatch**.

The extension reads the DOM in an isolated script world (`activeTab` + `scripting`), so the page's own scripts can't
see the token. The page itself is never fetched again.

## 2b. Bookmarklet

Create a bookmark whose URL is this line, with your token in place of `PASTE_YOUR_CAPTURE_TOKEN` (readable source:
`bookmarklet.js`):

```
javascript:(()=>{const A="http://127.0.0.1:8000",T="PASTE_YOUR_CAPTURE_TOKEN";fetch(A+"/api/snapshots/manual",{method:"POST",headers:{"Content-Type":"application/json",Authorization:"Bearer "+T},body:JSON.stringify({url:location.href,title:document.title,content:document.documentElement.outerHTML})}).then(r=>r.json().then(b=>alert(r.ok?"RivalWatch: snapshot #"+(b.snapshot&&b.snapshot.id)+" ("+b.status+"), "+b.meaningful_changes+" change(s) queued for review":"RivalWatch: "+(typeof b.detail==="string"?b.detail:r.status)))).catch(e=>alert("RivalWatch unreachable (or blocked by this page's Content-Security-Policy): "+e))})();
```

Limits of the bookmarklet:
- It runs inside the competitor's page. A hostile page script could intercept the token, so use a dedicated
  `CAPTURE_TOKEN` and prefer the extension.
- A page with a strict `Content-Security-Policy` (`connect-src`) blocks the request. Use the extension there.
- Chrome may ask whether the site may reach devices on your local network. Allow it once for that site, or use the
  extension.

## 3. No extension, no bookmarklet

On a competitor's page in RivalWatch, use **Manual snapshot**: paste the page copy or upload a saved `.html` file.
