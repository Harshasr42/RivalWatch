// Formatting helpers. Dates from the API are naive UTC ISO strings.
const asDate = (iso: string) => new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : iso + "Z");

export function fmtDate(iso: string | null | undefined, withTime = false) {
  if (!iso) return "—";
  const d = asDate(iso);
  return d.toLocaleString("en-GB", { day: "2-digit", month: "short", year: "numeric", ...(withTime ? { hour: "2-digit", minute: "2-digit", timeZone: "UTC", timeZoneName: "short" } : { timeZone: "UTC" }) });
}

export function fmtShort(iso: string | null | undefined) {
  if (!iso) return "—";
  return asDate(iso).toLocaleDateString("en-GB", { day: "2-digit", month: "short", timeZone: "UTC" });
}

export function ago(iso: string | null | undefined, now = Date.now()) {
  if (!iso) return "never";
  const s = Math.round((now - asDate(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 604800 * 2) return `${Math.floor(s / 86400)} d ago`;
  return `${Math.floor(s / 604800)} w ago`;
}

export const pct = (v: number | null | undefined, digits = 0) => (v == null ? "—" : `${(v * 100).toFixed(digits)}%`);
export const num = (v: number | null | undefined, digits = 2) => (v == null ? "—" : v.toFixed(digits));

export function money(v: number | null | undefined, currency?: string | null) {
  if (v == null) return "custom";
  const sym = currency === "EUR" ? "€" : currency === "GBP" ? "£" : currency === "INR" ? "₹" : currency && currency !== "USD" ? currency + " " : "$";
  return `${sym}${Number.isInteger(v) ? v : v.toFixed(2)}`;
}

export const host = (url: string | null | undefined) => {
  if (!url) return "";
  try { const u = new URL(url); return u.host + (u.pathname === "/" ? "" : u.pathname); } catch { return url; }
};

export const MOVE_LABEL: Record<string, string> = {
  pricing_move: "Pricing move", repositioning: "Repositioning", product_launch: "Product launch",
  feature_removal: "Feature removal", market_expansion: "Market expansion", hiring_signal: "Hiring signal",
  funding_leadership: "Funding / leadership", funding_event: "Funding", leadership_event: "Leadership",
};
export const moveLabel = (t: string) => MOVE_LABEL[t] ?? t.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());

export const FIELD_LABEL: Record<string, string> = {
  value_proposition: "Value proposition", target_market: "Target market", features: "Features",
  pricing_tiers: "Pricing tiers", "pricing_tiers.included": "Plan inclusions", "pricing_tiers.terms": "Pricing terms", open_roles: "Open roles",
  integrations: "Integrations", customers: "Customers", compliance: "Compliance", trial: "Free trial", watches: "Custom watch",
};
export const fieldLabel = (f: string) => FIELD_LABEL[f] ?? f.replace(/_/g, " ");
