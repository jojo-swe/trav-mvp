// node tests/test_extension.js — testar kupongtolkningen i webbläsartillägget.
const assert = require("assert");
const path = require("path");
const fs = require("fs");
const os = require("os");
const { execFileSync } = require("child_process");
const C = require(path.join(__dirname, "..", "browser-extension", "coupon.js"));

const legs = C.parseNotation("1:3/5-2:4-3:1,2,7");
assert.deepStrictEqual(legs.map((l) => [l.leg, l.numbers]), [[1, [3, 5]], [2, [4]], [3, [1, 2, 7]]]);
assert.strictEqual(C.rowCount(legs), 6);
assert.strictEqual(C.marks([2, 4, 11], 15), "010100000010000");
assert.throws(() => C.parseNotation("1:3-1:4"), /två gånger/);
assert.throws(() => C.parseNotation("hej"), /Kan inte läsa/);

const parsed = C.parseInput("V75 1:3-2:4-3:1-4:6-5:2-6:9-7:11/12");
assert.strictEqual(parsed.gameType, "V75");
const json = C.parseInput(JSON.stringify({ kind: "trav-mvp-coupon", game_type: "v86", date: "2026-11-28",
  legs: [1, 2, 3, 4, 5, 6, 7, 8].map((leg) => ({ leg, numbers: [leg], reserves: [leg + 1] })) }));
assert.strictEqual(json.gameType, "V86");
assert.throws(() => C.toAtgXml(json, { date: "2026-11-28" }), /bankod/);

const { xml, filename } = C.toAtgXml(parsed, { date: "2026-11-28" });
assert.match(filename, /^trav-mvp_V75_2026-11-28_[0-9A-F]{4}\.xml$/);
assert.ok(xml.includes('<leg legno="7" marks="000000000011000"/>'));
assert.strictEqual(C.crc16arc("123456789"), 0xbb3d);
assert.throws(() => C.toAtgXml(C.parseInput("V85 1:1-2:1-3:1-4:1-5:1-6:1-7:1-8:1"), { date: "2026-11-28" }), /bankod/);
const v3 = C.toAtgXml(C.parseInput("V3 1:1-2:2-3:16"), { date: "2026-11-28", trackcode: 5 }).xml;
assert.ok(v3.includes('<leg legno="3" marks="00000000000000010000"/>'));
assert.throws(() => C.toAtgXml(C.parseInput("V75 1:3"), { date: "2026-11-28" }), /7 avdelningar/);

// Validera mot ATG:s XSD om xmllint finns.
try {
  const xsd = path.join(__dirname, "fixtures", "atg_filebetting_latest.xsd");
  const cases = [
    [parsed, { date: "2026-11-28" }],
    [json, { date: "2026-11-28", trackcode: 5 }],
    [C.parseInput("V85 1:1/16-2:1-3:1-4:1-5:1-6:1-7:1-8:1"), { date: "2026-11-28", trackcode: 7 }],
    [C.parseInput("V3 1:1-2:2-3:16"), { date: "2026-11-28", trackcode: 5 }],
    [C.parseInput("V4 1:1-2:2-3:3-4:4/5"), { date: "2026-11-28", trackcode: 5 }],
  ];
  for (const [coupon, opts] of cases) {
    const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "tm-")), "c.xml");
    fs.writeFileSync(file, C.toAtgXml(coupon, opts).xml);
    execFileSync("xmllint", ["--noout", "--schema", xsd, file], { stdio: "pipe" });
  }
  console.log("xsd: ok");
} catch (err) {
  if (err.code === "ENOENT") console.log("xsd: xmllint saknas, hoppar över");
  else throw err;
}
console.log("extension tests: ok");
