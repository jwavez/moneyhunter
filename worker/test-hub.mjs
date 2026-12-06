import test from "node:test";
import assert from "node:assert/strict";
import { dealPage, _test } from "./src/index.js";
import { calc } from "./src/logic.js";

test("calculator uses budget tiers, not a flat 40% rule", () => {
  const v = _test.calcView(60, 100, "ebay_business", "gaming", null);
  const e = v.embeds[0];
  assert.match(e.title, /passes Under £100/);
  assert.ok(!JSON.stringify(e).includes("40%"));
  assert.match(e.fields.find(f => f.name === "Budget tier rule").value, /£10\+ profit and 20%\+ ROI/);
  assert.match(_test.calcView(1200, 1500, "ebay_business", "gaming", null).embeds[0].title, /max purchase/);
});

test("full maths page reconciles and escapes", () => {
  const m = { suggested_listing: 63.99, landed_cost: 30, fee_category: "lego", outbound_postage: 5.7, confidence: "moderate", observed_at: "2026-12-06T10:00:00+00:00", net_conservative: 15.1,
    sources: [{ url: "https://www.ebay.co.uk/itm/1", listed_total: 64, seller: "<b>x</b>", country: "GB", declared_condition: "new" }] };
  const html = dealPage({ title: "LEGO <script>", url: "https://www.hotukdeals.com/deals/x", category: "lego", ask_estimate: m });
  const k = calc(30, 63.99, "ebay_business", "lego", 5.7);
  assert.ok(html.includes(k.fee.toFixed(2)) && html.includes(k.net.toFixed(2)));
  assert.ok(!html.includes("<script>") && !html.includes("<b>x</b>"));
  assert.equal(dealPage({ title: "x", ask_estimate: {} }), null);
});
