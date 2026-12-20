// Static checks of the phone stylesheet (Mobil 1/3). jsdom applies no media queries, so these rules are read from the CSS.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const css = name => readFileSync(new URL(`../src/${name}`, import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const mobile = css("mobile.css");
// z-index of the first rule for exactly this selector that sets one
const zIndex = (source, selector) => Number(new RegExp(`(?:^|[}\\s])${selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\{[^}]*?z-index:(\\d+)`).exec(source)?.[1]);

test("a telefonos stíluslap csak a 760 px-es töréspont alatt hat, az asztali nézet nem változik", () => {
  const outside = mobile.replace(/@media[^{]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}/g, "").trim();
  assert.equal(outside, ".mobile-topbar,.mobile-nav{display:none}");
  for (const [query] of mobile.matchAll(/@media[^{]*/g)) assert.match(query, /max-width:760px/);
});

test("az alsó navigáció a bevezető és a felugró ablakok alatt marad", () => {
  const nav = zIndex(mobile, ".mobile-nav");
  assert.ok(nav > 0);
  assert.ok(nav < zIndex(css("personalization.css"), ".onboarding-backdrop"), "a bevezető takarja az alsó sávot");
  assert.ok(nav < zIndex(mobile, ".modal-backdrop"), "a felugró ablak takarja az alsó sávot");
});

test("telefonon olvasható a szöveg és elég nagyok az érintési célok", () => {
  const sizes = [...mobile.matchAll(/font-size:(\d+(?:\.\d+)?)px/g)].map(match => Number(match[1]));
  assert.ok(sizes.length && sizes.every(size => size >= 11), `11 px alatti betűméret: ${sizes.filter(size => size < 11)}`);
  assert.match(mobile, /\.content input,\.content select,\.content textarea[^{]*\{font-size:16px\}/);
  assert.match(mobile, /\.content button,\.modal button\{min-width:44px\}/);
  assert.match(mobile, /\.content button,\.content select[^{]*\{min-height:44px\}/);
});

test("a Ma oldal döntéskártyája telefonon egy oszlopba tördelődik, a feliratai olvashatók", () => {
  assert.match(mobile, /\.app\.phone \.decision-main\{flex-wrap:wrap;/);
  assert.match(mobile, /\.app\.phone \.decision-copy\{flex:1 1 100%;min-width:0\}/);
  assert.match(mobile, /\.app\.phone \.metric\{grid-template-columns:28px minmax\(0,1fr\) auto 16px;/);
  assert.match(mobile, /\.app\.phone \.check-footer\{grid-template-columns:1fr\}/);
  for (const selector of [".recommend span", ".decision-note b", ".metric b", ".week-stats span", ".heat-legend"]) assert.ok(mobile.includes(`.app.phone ${selector}`), `hiányzó telefonos betűméret: ${selector}`);
});

test("a telefonos stíluslap nem rejti el a túllógást, hanem megszünteti", () => {
  assert.doesNotMatch(mobile, /overflow-x:(hidden|clip)/);
});

test("az alsó sáv zárolt gombja is megtartja az ikonját (a zárolt kártya stílusa nem nyomja össze)", () => {
  assert.match(mobile, /\.mobile-nav button\{margin:6px 2px;padding:4px 2px\}/);
  assert.match(mobile, /\.mobile-nav button svg,\.mobile-more-list button svg\{flex-shrink:0\}/);
});
