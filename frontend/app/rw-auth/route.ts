// POST /rw-auth (form: passcode, next): sets the signed HttpOnly access cookie when UI_PASSCODE matches.
import { NextResponse, type NextRequest } from "next/server";
import { GATE_COOKIE, GATE_MAX_AGE_S, passcodeMatches, safeNext, signGate } from "@/lib/gate";

export async function POST(req: NextRequest) {
  const passcode = process.env.UI_PASSCODE;
  const form = await req.formData().catch(() => null);
  const next = safeNext(String(form?.get("next") ?? ""));
  if (!passcode) return NextResponse.redirect(new URL(next, req.url), 303);
  const attempt = String(form?.get("passcode") ?? "");
  if (!(await passcodeMatches(passcode, attempt))) {
    await new Promise((r) => setTimeout(r, 750)); // slows online guessing; use a long random passcode
    const back = new URL("/login", req.url);
    back.searchParams.set("next", next);
    back.searchParams.set("error", "1");
    return NextResponse.redirect(back, 303);
  }
  const res = NextResponse.redirect(new URL(next, req.url), 303);
  res.cookies.set(GATE_COOKIE, await signGate(passcode), {
    httpOnly: true, sameSite: "lax", path: "/", maxAge: GATE_MAX_AGE_S,
    secure: req.nextUrl.protocol === "https:" || req.headers.get("x-forwarded-proto") === "https",
  });
  return res;
}
