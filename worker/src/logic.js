// Pure logic shared by the Worker and tests. Mirrors moneyhunter/fees.py, postage.py, tiers.py and
// config.py (Flippers Hub, checked 6 Dec 2026). eBay business fees: help 4809 (updated 1 Dec 2026).
export const PACKAGING = 0.5, RETURNS = 0.03;
// Parcel bands [S] (checked 2026-12-06): Evri home drop-off, Royal Mail Tracked 48 online, Special Delivery 1pm online.
// band: [label, Evri (cover £20), Tracked 48 (cover £75), SD £750 cover, SD £1,000 cover]
export const PARCEL_BANDS = {
  letter: ["Large letter", 2.70, 2.90, 11.95, 14.95],
  small: ["Small parcel", 3.04, 3.75, 11.95, 14.95],
  medium: ["Medium parcel", 3.52, 3.75, 16.05, 19.05],
  large: ["Large parcel", 4.79, 5.70, 16.05, 19.05],
  xl: ["Extra-large parcel", 6.68, 7.55, 22.95, 25.95],
};
export const POSTAGE_COVER = { evri: 20, tracked48: 75, fullCoverAbove: 250, sd750: 750 };
export const CATEGORY_BAND = { gaming: "letter", fragrance: "small", tech: "medium", trainers: "medium", sportswear: "small", lego: "medium", tools: "xl", tcg: "small", default: "medium" };
// Same as postage.band(category, "", sale) when no product type is known: LEGO by price, tools body-only.
export function defaultBand(cat, sale = 0) {
  if (cat === "lego") return sale <= 25 ? "small" : sale <= 60 ? "medium" : sale <= 150 ? "large" : "xl";
  if (cat === "tools") return "large";
  if (cat === "gaming" || cat === "gaming_console") return "letter";
  return CATEGORY_BAND[cat] ?? CATEGORY_BAND.default;
}
export function postageQuote(cat = "default", sale = 0, band = null) {
  const key = band && PARCEL_BANDS[band] ? band : defaultBand(cat, Number(sale) || 0);
  const [label, evri, t48, sd750, sd1000] = PARCEL_BANDS[key];
  const v = Number(sale) || 0;
  if (v <= POSTAGE_COVER.evri) return { band: key, label, cost: evri, service: "Evri (cover £20)" };
  if (v <= Math.max(POSTAGE_COVER.tracked48, POSTAGE_COVER.fullCoverAbove)) return { band: key, label, cost: t48, service: "Royal Mail Tracked 48" + (v > POSTAGE_COVER.tracked48 ? " (over £75 uninsured)" : "") };
  if (v <= POSTAGE_COVER.sd750) return { band: key, label, cost: sd750, service: "Special Delivery (cover £750)" };
  return { band: key, label, cost: sd1000, service: "Special Delivery (cover £1,000)" };
}
// Legacy export (category default at a £0 sale = Evri rate); calc() uses postageQuote at the sale price.
export const POSTAGE_BY_CAT = Object.fromEntries(Object.entries(CATEGORY_BAND).map(([k, b]) => [k, PARCEL_BANDS[b][1]]));
// Budget tiers [H] (config.BUDGET_TIERS): landed cost band -> minimum profit and ROI. No flat ROI rule.
export const MAX_PURCHASE = 1000;
export const TIERS = [
  { key: "under-100", label: "Under £100", max: 100, minProfit: 10, minRoi: 0.20 },
  { key: "under-250", label: "£100–£250", max: 250, minProfit: 20, minRoi: 0.15 },
  { key: "under-500", label: "£250–£500", max: 500, minProfit: 35, minRoi: 0.12 },
  { key: "under-1000", label: "£500–£1,000", max: 1000, minProfit: 60, minRoi: 0.10 },
];
export function tierFor(cost) {
  if (!Number.isFinite(cost) || cost <= 0 || cost > MAX_PURCHASE) return null;
  return TIERS.find(t => cost <= t.max) ?? null;
}
export function passesTier(net, cost) {
  const t = tierFor(cost); return !!(t && Number.isFinite(net) && net >= t.minProfit && net / cost >= t.minRoi);
}
export function maxLandedBuy(proceeds) {
  let best = 0, lower = 0;
  for (const t of TIERS) {
    const c = Math.min(proceeds - t.minProfit, proceeds / (1 + t.minRoi), t.max);
    if (c > lower) best = Math.max(best, Math.floor(c * 100) / 100);
    lower = t.max;
  }
  return Math.max(0, best);
}
const FVF = { sportswear: [[null, 0.119]], lego: [[null, 0.109]], tcg: [[null, 0.109]], fragrance: [[null, 0.109]], gaming: [[null, 0.099]],
  gaming_console: [[400, 0.069], [null, 0.02]], tech: [[null, 0.099]], tech_6_9: [[1000, 0.069], [null, 0.03]], tools: [[750, 0.069], [null, 0.03]], default: [[null, 0.129]] };

export function ebayBusinessFee(price, cat, post = 0) {
  const t = price + post; let f = 0;
  if (cat === "trainers") f = t * (price >= 100 ? 0.07 : 0.119);
  else {
    let prev = 0;
    for (const [cap, pct] of FVF[cat] ?? FVF.default) {
      const top = cap == null ? t : Math.min(t, cap);
      if (top > prev) f += (top - prev) * pct;
      if (cap == null || t <= cap) break;
      prev = cap;
    }
  }
  return r2((f + (t <= 10 ? 0.3 : 0.4) + t * 0.0035) * 1.20); // VAT on published business fees
}
export function platformFee(pl, price, cat) {
  if (["ebay_private", "vinted", "fb_cash"].includes(pl)) return 0;
  if (pl === "fb" || pl === "paypal") return r2(price * 0.029 + 0.3);   // PayPal UK goods & services
  if (pl === "ebay_business") return ebayBusinessFee(price, cat);
  if (pl === "depop") return r2(price * 0.029 + 0.3);
  if (pl === "stockx") return r2(Math.max(4.5, price * 0.09) + price * 0.03 + 4);
  throw new Error("unknown platform " + pl);
}
export function calc(buy, sell, pl = "ebay_business", cat = "default", outbound = null) {
  if (![buy, sell].every(x => Number.isFinite(x) && x >= 0) || (outbound != null && (!Number.isFinite(outbound) || outbound < 0))) throw new Error("Finite nonnegative costs required");
  const fee = platformFee(pl, sell, cat);
  const quote = postageQuote(cat.replace(/_6_9$|_console$/, ""), sell);
  const post = pl === "vinted" || pl === "fb_cash" ? 0 : (outbound ?? quote.cost);
  const ret = r2(sell * RETURNS);
  const net = r2(sell - fee - post - PACKAGING - ret - buy);
  const proceeds = sell - fee - post - PACKAGING - ret;
  const maxBuy = maxLandedBuy(proceeds);
  const tier = tierFor(buy);
  return { buy, sell, platform: pl, category: cat, fee, postage: post, postageService: outbound == null ? quote.service : "your postage", packaging: PACKAGING, returns: ret, net,
    roi: buy ? r2(net / buy * 100) : null, maxBuy, tier: tier?.label ?? null, passes: passesTier(net, buy) };
}
export function parseCsv(text) {
  const rows = []; let row = [], cur = "", q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) { if (c === '"') { if (text[i + 1] === '"') { cur += '"'; i++; } else q = false; } else cur += c; }
    else if (c === '"') q = true; else if (c === ",") { row.push(cur); cur = ""; }
    else if (c === "\n") { row.push(cur); rows.push(row); row = []; cur = ""; } else if (c !== "\r") cur += c;
  }
  if (cur || row.length) { row.push(cur); rows.push(row); }
  const [h, ...b] = rows; return b.filter(r => r.length > 1).map(r => Object.fromEntries(h.map((k, i) => [k, r[i] ?? ""])));
}
// Strict match only (mirrors moneyhunter/matching.py): every comp word must appear as a whole word,
// and kids / bundle / pre-order / used / edition words in the query that the comp lacks block the match.
const GUARD = ["girls", "boys", "kids", "junior", "infant", "toddler", "child", "youth", "baby", "bundle", "pack", "set of",
  "pre order", "preorder", "used", "pre owned", "refurbished", "refurb", "renewed", "resale", "open box", "grey import", "tester",
  "deluxe edition", "collectors", "limited edition", "special edition", "switch 2", "digital", "kit", "battery", "console"];
const norm = s => " " + s.toLowerCase().replace(/[’'`.]/g, "").replace(/[^a-z0-9£+]+/g, " ").trim() + " ";
const hasW = (t, w) => t.includes(" " + w + " ");
export function findComp(query, comps) {
  const t = norm(query); let best = null, blocked = "";
  for (const c of comps) {
    const m = norm(c.match); const words = m.trim().split(" ");
    if (!words.every(w => hasW(t, w))) continue;
    const g = GUARD.find(w => hasW(t, w) && !hasW(m, w));
    if (g) { blocked = blocked || `${c.match} (${g})`; continue; }
    if (!best || c.match.length > best.match.length) best = c;
  }
  if (!best && blocked) return { blocked };
  return best;
}
// A catalog valuation is independent of a current purchasable offer and NEVER a BUY.
// Require the full exact identity in the price-check query; absent attributes are not guesses.
export function findReviewed(query, catalog, today = new Date()) {
  const t = norm(query);
  const age = value => {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value ?? "")) return Infinity;
    const ms = Date.parse(value + "T00:00:00Z");
    if (!Number.isFinite(ms) || new Date(ms).toISOString().slice(0,10) !== value) return Infinity;
    return Math.floor((Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate()) - ms) / 86400000);
  };
  let blocked = null;
  for (const c of [...(catalog ?? [])].sort((a,b) => (b.match?.length ?? 0) - (a.match?.length ?? 0))) {
    if (typeof c.match !== "string" || !norm(c.match).trim().split(/\s+/).every(w => hasW(t,w))) continue;
    const fail = reason => { blocked = { blocked: c.match, reason, identity: c.identity }; };
    if (c.reviewed !== true || c.is_buy_signal !== false || !Number.isFinite(c.low) || !Number.isFinite(c.high) || c.low <= 0 || c.high < c.low || !Number.isInteger(c.sample_count) || c.sample_count < 1) { fail("Invalid reviewed pricing data"); continue; }
    if (age(c.sold_as_of) < 0 || age(c.sold_as_of) > 30) { fail("Sold observations missing or older than 30 days"); continue; }
    const required = {gaming:["platform","edition","format"],trainers:["sku","size","gender"],sportswear:["sku","size","gender"],lego:["set_number"],tech:["model","capacity"],tools:["model","contents"],fragrance:["concentration","ml"]}[c.category];
    if (!Array.isArray(c.sold_sources) || !c.sold_sources.length || !required || !c.identity || !["variant",...required].every(k => typeof c.identity[k] === "string" && c.identity[k].trim())) { fail("Exact identity or public sold provenance missing"); continue; }
    if (!["new", "used", "refurbished"].includes(c.identity.condition)) { fail("Exact identity missing"); continue; }
    const conditions = ["new", "used", "refurbished"].filter(w => hasW(t,w));
    if (conditions.length !== 1 || conditions[0] !== c.identity.condition) { fail("Confirm one exact condition: " + c.identity.condition); continue; }
    const m = norm(c.match + " " + Object.values(c.identity).join(" "));
    const extras = [...GUARD, "minifigure", "minifigures", "box only", "instructions only", "without", "missing", "spares", "faulty", "damaged", "job lot", "compatible", "replica", "controller", "case", "stand", "charger", "replacement"];
    const contradiction = [...extras,"ps4","ps5","xbox","switch","pc","series x","series s"].find(w => hasW(t,w) && !hasW(m,w));
    if (contradiction) { fail("Contradictory product/condition: " + contradiction); continue; }
    if (c.category === "lego") {
      const setNumbers = [...query.matchAll(/(?<!\d)\d{5,6}(?!\d)/g)].map(x=>x[0]);
      if (setNumbers.some(x=>x !== c.identity.set_number)) { fail("More than one LEGO set number"); continue; }
    }
    if (["trainers","sportswear"].includes(c.category)) {
      const sizes = [...query.toLowerCase().matchAll(/(?:uk\s*|size\s*)(\d+(?:\.5)?)(?![\d.])/g)].map(x=>Number(x[1]));
      const expected = Number(c.identity.size.toLowerCase().replace("uk","").trim());
      if (sizes.some(x=>x !== expected)) { fail("Contradictory size"); continue; }
    }
    const missing = Object.entries(c.identity).find(([key,value]) => {
      if (typeof value !== "string" || !value.trim()) return true;
      if (["variant","edition"].includes(key) && value === "standard") return false;
      return !norm(value).trim().split(/\s+/).every(w => hasW(t,w));
    });
    if (missing) { fail("Confirm exact " + missing[0] + ": " + missing[1]); continue; }
    return c;
  }
  return blocked;
}
// Round like Python's round(x, 2) on the exact binary value (penny parity with the scanner).
export const r2 = x => Number(x.toFixed(2)) + 0;
export const gbp = x => (x < 0 ? "−£" : "£") + Math.abs(x).toFixed(2);
export function hexToBytes(h) { const a = new Uint8Array(h.length / 2); for (let i = 0; i < a.length; i++) a[i] = parseInt(h.substr(i * 2, 2), 16); return a; }
export async function verifyDiscord(req, body, publicKeyHex) {
  const sig = req.headers.get("x-signature-ed25519"), ts = req.headers.get("x-signature-timestamp");
  if (!sig || !ts) return false;
  try {
    const key = await crypto.subtle.importKey("raw", hexToBytes(publicKeyHex), { name: "Ed25519" }, false, ["verify"]);
    return await crypto.subtle.verify("Ed25519", key, hexToBytes(sig), new TextEncoder().encode(ts + body));
  } catch { return false; }
}
