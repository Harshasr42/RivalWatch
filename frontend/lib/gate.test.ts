// Run with: node --experimental-strip-types --test lib/gate.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { isCrossSiteWrite, passcodeMatches, safeNext, signGate, verifyGate } from "./gate.ts";

const h = (o: Record<string, string>) => new Headers(o);

test("CSRF: cross-site writes refused, same-origin and reads allowed", () => {
  assert.equal(isCrossSiteWrite("POST", h({ "sec-fetch-site": "cross-site" })), true);
  assert.equal(isCrossSiteWrite("POST", h({ "sec-fetch-site": "same-site" })), true); // sibling subdomain is not us
  assert.equal(isCrossSiteWrite("DELETE", h({ "sec-fetch-site": "same-origin" })), false);
  assert.equal(isCrossSiteWrite("GET", h({ "sec-fetch-site": "cross-site" })), false);
  // no Sec-Fetch-Site (older browser): fall back to Origin vs Host
  assert.equal(isCrossSiteWrite("POST", h({ origin: "https://evil.example", host: "localhost:3000" })), true);
  assert.equal(isCrossSiteWrite("POST", h({ origin: "http://localhost:3000", host: "localhost:3000" })), false);
  assert.equal(isCrossSiteWrite("POST", h({ origin: "null", host: "localhost:3000" })), true);
  assert.equal(isCrossSiteWrite("POST", h({ origin: "https://t.devtunnels.ms", host: "localhost:3000",
    "x-forwarded-host": "t.devtunnels.ms" })), false);
});

test("passcode cookie: valid, tampered, expired, rotated", async () => {
  const now = 1_800_000_000;
  const c = await signGate("correct horse", now);
  assert.equal(await verifyGate("correct horse", c, now + 60), true);
  assert.equal(await verifyGate("correct horse", c.replace(/.$/, (x) => (x === "0" ? "1" : "0")), now), false);
  assert.equal(await verifyGate("correct horse", c, now + 8 * 24 * 3600), false);
  assert.equal(await verifyGate("new passcode", c, now), false);
  assert.equal(await verifyGate("correct horse", undefined, now), false);
  assert.equal(await verifyGate("correct horse", `${now + 999999}.forged`, now), false);
});

test("passcode compare and open-redirect guard", async () => {
  assert.equal(await passcodeMatches("s3cret-passcode", "s3cret-passcode"), true);
  assert.equal(await passcodeMatches("s3cret-passcode", "s3cret"), false);
  assert.equal(safeNext("/alerts?x=1"), "/alerts?x=1");
  assert.equal(safeNext("//evil.example"), "/");
  assert.equal(safeNext("/\\evil.example"), "/");
  assert.equal(safeNext("https://evil.example"), "/");
});
