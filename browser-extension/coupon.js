// Delad kupongtolkning för popup, innehållsskript och tester.
// Samma notation som trav-mvp: "1:3/5-2:4-3:1" eller JSON från
// atg_export.extension_payload(). Inget här skickar något till ATG.
(function (root) {
  "use strict";

  const LEGS = { V86: 8, V85: 8, V75: 7, GS75: 7, V65: 6, V64: 6, V5: 5, V4: 4, V3: 3, DD: 2, LD: 2 };
  // ATG File Betting XSD (senaste): V3/V4 alltid 20 tecken, övriga 15-20.
  const XML = {
    V86: { el: "v86Coupon", fixed: null, track: "required" },
    V85: { el: "v85Coupon", fixed: null, track: "required" },
    V75: { el: "v75Coupon", fixed: null, track: "optional" },
    GS75: { el: "gs75Coupon", fixed: null, track: "optional" },
    V65: { el: "v65Coupon", fixed: null, track: "optional" },
    V64: { el: "v64Coupon", fixed: null, track: "optional" },
    V5: { el: "v5Coupon", fixed: null, track: "required" },
    V4: { el: "v4Coupon", fixed: 20, track: "required" },
    V3: { el: "v3Coupon", fixed: 20, track: "required" },
  };
  const SCHEMA_URL = "https://static-content.prod.c1.atg.cloud/filebet-schema/latest/atg_filebetting.xsd";

  function crc16arc(text) {
    const bytes = new TextEncoder().encode(text);
    let crc = 0;
    for (const b of bytes) {
      crc ^= b;
      for (let i = 0; i < 8; i += 1) crc = (crc & 1) ? ((crc >>> 1) ^ 0xa001) : (crc >>> 1);
    }
    return crc & 0xffff;
  }

  function parseNotation(text) {
    const raw = String(text || "").trim();
    if (!raw) throw new Error("Tom kupong.");
    const parts = raw.split(/\s*-\s*|\s+(?=\d+\s*:)/).filter((p) => p.trim());
    const legs = [];
    const seen = new Set();
    for (const part of parts) {
      const m = part.match(/^\s*(\d+)\s*:\s*([\d\s,/]+?)\s*$/);
      if (!m) throw new Error(`Kan inte läsa "${part}". Format: 1:3/5-2:4`);
      const leg = Number(m[1]);
      if (seen.has(leg)) throw new Error(`Avdelning ${leg} finns två gånger.`);
      seen.add(leg);
      const numbers = [...new Set(m[2].split(/[\s,/]+/).filter(Boolean).map(Number))].sort((a, b) => a - b);
      if (!numbers.length) throw new Error(`Avdelning ${leg} saknar hästar.`);
      legs.push({ leg, numbers, reserves: [] });
    }
    legs.sort((a, b) => a.leg - b.leg);
    return legs;
  }

  // Godtar notation, en rad med speltyp först ("V75 1:3-2:4…") eller JSON.
  function parseInput(text) {
    const raw = String(text || "").trim();
    if (raw.startsWith("{")) {
      const data = JSON.parse(raw);
      if (data.kind !== "trav-mvp-coupon") throw new Error("Okänd JSON (väntade kind=trav-mvp-coupon).");
      return {
        gameType: String(data.game_type || "").toUpperCase(),
        date: data.date || "",
        gameId: data.game_id || "",
        trackcode: data.trackcode || null,
        legs: (data.legs || []).map((l) => ({
          leg: Number(l.leg),
          numbers: (l.numbers || []).map(Number),
          reserves: (l.reserves || []).map(Number),
          raceId: l.race_id || "",
        })),
      };
    }
    const m = raw.match(/^([A-Za-z]+\d*)\s+(.*)$/s);
    let gameType = "";
    let body = raw;
    if (m && LEGS[m[1].toUpperCase()]) {
      gameType = m[1].toUpperCase();
      body = m[2].split("\n")[0];
    }
    return { gameType, date: "", gameId: "", legs: parseNotation(body) };
  }

  function rowCount(legs) {
    return legs.reduce((acc, l) => acc * Math.max(l.numbers.length, 1), 1);
  }

  function marks(numbers, width) {
    const set = new Set(numbers);
    let s = "";
    for (let i = 1; i <= width; i += 1) s += set.has(i) ? "1" : "0";
    return s;
  }

  function toAtgXml(coupon, opts) {
    const gameType = String(opts.gameType || coupon.gameType || "").toUpperCase();
    const spec = XML[gameType];
    if (!spec) throw new Error(`${gameType || "Speltyp"} kan inte exporteras som ATG-fil här.`);
    const date = opts.date || coupon.date;
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date || "")) throw new Error("Ange tävlingsdag (ÅÅÅÅ-MM-DD).");
    const expected = LEGS[gameType];
    const got = coupon.legs.map((l) => l.leg).join(",");
    const want = Array.from({ length: expected }, (_, i) => i + 1).join(",");
    if (got !== want) throw new Error(`${gameType} har ${expected} avdelningar, kupongen har ${got}.`);
    const track = Number(opts.trackcode || coupon.trackcode) || null;
    const trackOk = track >= 1 && track <= 99;
    if (spec.track === "required" && !trackOk) throw new Error(`${gameType} kräver ATG:s bankod (1-99).`);
    const highest = Math.max(1, ...coupon.legs.flatMap((l) => l.numbers));
    const width = spec.fixed || (highest <= 15 ? 15 : 20);
    const now = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    const cdate = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
    const ctime = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
    const lines = [
      '<?xml version="1.0" encoding="UTF-8"?>',
      `<issuer xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:noNamespaceSchemaLocation="${SCHEMA_URL}" company="trav-mvp" product="trav-mvp" version="1" createddate="${cdate}" createdtime="${ctime}" schemaversion="ATG File Betting XSD ver 1.8">`,
      "  <betcoupons>",
    ];
    let attrs = `couponid="1" date="${date}"`;
    if (spec.track && trackOk) attrs += ` trackcode="${track}"`;
    lines.push(`    <${spec.el} ${attrs}>`);
    for (const l of coupon.legs) {
      for (const n of l.numbers) {
        if (n < 1 || n > width) throw new Error(`Avd ${l.leg}: nummer ${n} utanför 1-${width}.`);
      }
      let legAttrs = `legno="${l.leg}" marks="${marks(l.numbers, width)}"`;
      const res = (l.reserves || []).filter((r) => !l.numbers.includes(r) && r >= 1 && r <= 20).slice(0, 2);
      if (res[0]) legAttrs += ` r1="${res[0]}"`;
      if (res[1]) legAttrs += ` r2="${res[1]}"`;
      lines.push(`      <leg ${legAttrs}/>`);
    }
    lines.push(`    </${spec.el}>`, "  </betcoupons>", "</issuer>");
    const xml = lines.join("\n") + "\n";
    const crc = crc16arc(xml).toString(16).toUpperCase().padStart(4, "0");
    return { xml, filename: `trav-mvp_${gameType}_${date}_${crc}.xml` };
  }

  const api = { LEGS, XML, parseNotation, parseInput, rowCount, marks, toAtgXml, crc16arc };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.TravCoupon = api;
})(typeof self !== "undefined" ? self : this);
