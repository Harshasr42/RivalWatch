// Same-origin gateway to the FastAPI backend: the browser calls /rw-api/*, and this forwards the request with the
// server-side API_TOKEN (never shipped to the browser). Streams (SSE run logs) and binary exports pass through.
import { NextResponse, type NextRequest } from "next/server";

const BACKEND = (process.env.RW_BACKEND_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

export function proxy(req: NextRequest) {
  const target = new URL(req.nextUrl.pathname.replace(/^\/rw-api/, "") + req.nextUrl.search, BACKEND);
  const headers = new Headers(req.headers);
  headers.delete("origin"); // same-origin call: the backend's CORS check doesn't apply
  if (process.env.API_TOKEN) headers.set("authorization", `Bearer ${process.env.API_TOKEN}`);
  return NextResponse.rewrite(target, { request: { headers } });
}

export const config = { matcher: "/rw-api/:path*" };
