// Pure request checks used by proxy.ts (no Next imports, so node --test can run them).
// 1. CSRF: a state-changing /rw-api call must come from this app, never from another site through the user's browser.
// 2. Optional shared passcode (UI_PASSCODE): an HttpOnly cookie "exp.signature" signed with HMAC-SHA256. Not accounts.

export const GATE_COOKIE = "rw_gate";
export const GATE_MAX_AGE_S = 7 * 24 * 3600;
const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

/** True when a non-safe request was sent by another site (Sec-Fetch-Site, else an Origin/Host mismatch). */
export function isCrossSiteWrite(method: string, h: { get(name: string): string | null }): boolean {
  if (SAFE_METHODS.has(method.toUpperCase())) return false;
  const site = h.get("sec-fetch-site");
  if (site) return site !== "same-origin" && site !== "none"; // "none" = typed/bookmarked by the user
  const origin = h.get("origin");
  if (!origin) return false; // no browser cross-site signal at all (curl, server-to-server): token/passcode still apply
  const host = h.get("x-forwarded-host") ?? h.get("host");
  try {
    return new URL(origin).host !== host;
  } catch {
    return true; // "null" or malformed origin
  }
}

async function hmac(secret: string, data: string): Promise<string> {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = new Uint8Array(await crypto.subtle.sign("HMAC", key, enc.encode(`rw-gate-v1.${data}`)));
  return Array.from(sig, (b) => b.toString(16).padStart(2, "0")).join("");
}

function sameString(a: string, b: string): boolean {
  let diff = a.length ^ b.length;
  for (let i = 0; i < Math.max(a.length, b.length); i++) diff |= (a.charCodeAt(i) || 0) ^ (b.charCodeAt(i) || 0);
  return diff === 0;
}

export async function signGate(passcode: string, nowS = Math.floor(Date.now() / 1000)): Promise<string> {
  const exp = String(nowS + GATE_MAX_AGE_S);
  return `${exp}.${await hmac(passcode, exp)}`;
}

/** Valid = signed with the current passcode (rotating it logs everyone out) and not expired. */
export async function verifyGate(passcode: string, cookie: string | undefined, nowS = Math.floor(Date.now() / 1000)) {
  const [exp, sig] = (cookie ?? "").split(".");
  if (!exp || !sig || !/^\d+$/.test(exp) || Number(exp) < nowS) return false;
  return sameString(sig, await hmac(passcode, exp));
}

export async function passcodeMatches(passcode: string, attempt: string): Promise<boolean> {
  // compare digests, so neither length nor content leaks through timing
  return sameString(await hmac(passcode, "login"), await hmac(attempt, "login"));
}

/** Only same-app relative paths: blocks open redirects such as "//evil.example" or "/\\evil.example". */
export function safeNext(next: string | null): string {
  return next && next.startsWith("/") && !next.startsWith("//") && !next.startsWith("/\\") ? next : "/";
}
