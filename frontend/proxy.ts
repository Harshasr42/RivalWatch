// Same-origin gateway to the FastAPI backend: the browser calls /rw-api/*, and this forwards the request with the
// server-side API_TOKEN (never shipped to the browser). Streams (SSE run logs) and binary exports pass through.
// Before forwarding: cross-site writes are refused (CSRF), and with UI_PASSCODE set every page and API call needs
// the signed access cookie from /login (one shared passcode - not user accounts).
import { NextResponse, type NextRequest } from "next/server";
import { GATE_COOKIE, isCrossSiteWrite, verifyGate } from "./lib/gate";

const BACKEND = (process.env.RW_BACKEND_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

export async function proxy(req: NextRequest) {
  const { pathname, search } = req.nextUrl;
  const api = pathname.startsWith("/rw-api");
  if (isCrossSiteWrite(req.method, req.headers) && (api || pathname === "/rw-auth")) {
    return NextResponse.json({ detail: "cross-site request refused" }, { status: 403 });
  }
  const passcode = process.env.UI_PASSCODE;
  if (passcode && pathname !== "/login" && pathname !== "/rw-auth"
      && !(await verifyGate(passcode, req.cookies.get(GATE_COOKIE)?.value))) {
    if (api) return NextResponse.json({ detail: "sign in at /login" }, { status: 401 });
    const login = new URL("/login", req.url);
    login.searchParams.set("next", pathname + search);
    return NextResponse.redirect(login);
  }
  if (!api) return NextResponse.next();
  const target = new URL(pathname.replace(/^\/rw-api/, "") + search, BACKEND);
  const headers = new Headers(req.headers);
  headers.delete("origin"); // checked above; the backend's CORS check is for direct browser calls
  headers.delete("cookie"); // the access cookie is for this gateway only
  if (process.env.API_TOKEN) headers.set("authorization", `Bearer ${process.env.API_TOKEN}`);
  return NextResponse.rewrite(target, { request: { headers } });
}

// Everything except build assets and static files (the gate must cover pages too, not only /rw-api).
export const config = { matcher: ["/((?!_next/static|_next/image|brand/|icon.svg|favicon.ico|opengraph-image).*)"] };
