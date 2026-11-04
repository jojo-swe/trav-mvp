// NODE_PATH=$(npm root -g) node tests/test_extension_dom.js
// Kör innehållsskriptet i Chromium mot två låtsassidor. Hoppar över om Playwright saknas.
const assert = require("assert");
const path = require("path");
let chromium;
try { ({ chromium } = require("playwright")); } catch (e) { console.log("playwright saknas, hoppar över"); process.exit(0); }
const root = path.join(__dirname, "..");

async function load(page, fixture) {
  await page.goto("file://" + path.join(root, "tests", "fixtures", fixture));
  await page.evaluate(() => {
    window.__listeners = [];
    window.chrome = { runtime: { onMessage: { addListener: (fn) => window.__listeners.push(fn) } } };
  });
  for (const f of ["coupon.js", "content.js"]) await page.addScriptTag({ path: path.join(root, "browser-extension", f) });
}
const show = (page, input) => page.evaluate((text) => {
  const coupon = TravCoupon.parseInput(text);
  window.__listeners[0]({ type: "trav-mvp-show", coupon }, null, () => {});
}, input);

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage();

  // ATG-läge med race_id: rätt lopp öppet.
  await load(page, "mock_atg_startlist.html");
  const json = JSON.stringify({ kind: "trav-mvp-coupon", game_type: "V3", legs: [
    { leg: 1, numbers: [1], race_id: "2026-11-07_9_4" },
    { leg: 2, numbers: [2, 3, 4], race_id: "2026-11-07_9_5" },
    { leg: 3, numbers: [5], race_id: "2026-11-07_9_6" }] });
  await show(page, json);
  let status = await page.textContent("#trav-mvp-panel .tm-status");
  assert.match(status, /Avd 2 är öppen: 2\/3/);
  assert.match(status, /Strukna: 3/);
  await page.click("#trav-mvp-panel .tm-primary");
  await page.waitForTimeout(600);
  const selected = await page.$$eval('[data-test-selected="true"]', (els) => els.map((e) => e.dataset.startNumber).sort());
  assert.deepStrictEqual(selected, ["2", "4"]);           // 4 var redan vald och klickades inte bort
  assert.strictEqual(await page.evaluate(() => !!window.SUBMITTED), false);

  // ATG-läge, fel lopp: inget markeras.
  await load(page, "mock_atg_startlist.html");
  await show(page, json.replace("2026-11-07_9_5", "2026-11-07_9_8"));
  status = await page.textContent("#trav-mvp-panel .tm-status");
  assert.match(status, /finns inte i kupongen/);
  assert.strictEqual(await page.$$eval(".trav-mvp-hilite", (e) => e.length), 0);

  // ATG-läge utan race_id: avdelningsfliken avgör.
  await load(page, "mock_atg_startlist.html");
  await show(page, "V3 1:1-2:5-3:2");
  status = await page.textContent("#trav-mvp-panel .tm-status");
  assert.match(status, /Avd 2 är öppen: 1\/1/);

  // Reservläge på en enkel sida med "Avd N"-rubriker.
  await load(page, "mock_atg_coupon.html");
  await show(page, "V3 1:2/5-2:4-3:3/6");
  status = await page.textContent("#trav-mvp-panel .tm-status");
  assert.match(status, /3 avdelningar och 5\/5/);
  await page.click("#trav-mvp-panel .tm-primary");
  assert.strictEqual(await page.evaluate(() => !!window.SUBMITTED), false);

  // Platt sida: alla avdelningar under samma förälder. Bara rätt avdelning får klickas.
  await load(page, "mock_flat_coupon.html");
  await show(page, "V3 1:2-2:4-3:6");
  status = await page.textContent("#trav-mvp-panel .tm-status");
  assert.match(status, /3 avdelningar och 3\/3/);
  await page.click("#trav-mvp-panel .tm-primary");
  const flat = await page.$$eval("h3", (hs) => hs.map((h) =>
    h.textContent + ":" + [...h.nextElementSibling.querySelectorAll("button.selected")].map((b) => b.textContent).join(",")));
  assert.deepStrictEqual(flat, ["Avd 1:2", "Avd 2:4", "Avd 3:6"]);
  assert.strictEqual(await page.evaluate(() => window.STAKE || null), null);

  // Avdelningen byts mellan markering och klick: inget får klickas.
  await load(page, "mock_atg_startlist.html");
  await show(page, json);
  await page.evaluate(() => document.querySelector("[data-race-id]").setAttribute("data-race-id", "2026-11-07_9_6"));
  await page.click("#trav-mvp-panel .tm-primary");
  await page.waitForTimeout(100);
  status = await page.textContent("#trav-mvp-panel .tm-status");
  assert.match(status, /Inget klickades|finns inte i kupongen/);
  const after = await page.$$eval('[data-test-selected="true"]', (els) => els.map((e) => e.dataset.startNumber));
  assert.deepStrictEqual(after, ["4"]);

  await browser.close();
  console.log("extension dom tests: ok");
})().catch((err) => { console.error(err); process.exit(1); });
