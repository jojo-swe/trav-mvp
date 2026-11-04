/* global TravCoupon, chrome */
"use strict";

const $ = (id) => document.getElementById(id);
const store = (typeof browser !== "undefined" && browser.storage) ? browser.storage : chrome.storage;
const tabsApi = (typeof browser !== "undefined" && browser.tabs) ? browser.tabs : chrome.tabs;

// Värden i inklistrad JSON vinner över fälten, som kan ligga kvar från förra veckan.
function current() {
  const parsed = TravCoupon.parseInput($("input").value);
  if (parsed.gameType && parsed.gameType !== $("gameType").value && $("input").value.trim().startsWith("{")) {
    $("gameType").value = parsed.gameType;
  }
  if (parsed.date) $("date").value = parsed.date;
  if (parsed.trackcode) $("track").value = parsed.trackcode;
  const gameType = parsed.gameType || $("gameType").value;
  const date = parsed.date || $("date").value;
  return { ...parsed, gameType, date, trackcode: parsed.trackcode || Number($("track").value) || null };
}

function showError(message) {
  $("error").textContent = message;
  $("error").hidden = !message;
}

function refresh() {
  showError("");
  try {
    const c = current();
    const lines = c.legs.map((l) => `Avd ${l.leg}: ${l.numbers.join(", ")}`);
    const expected = TravCoupon.LEGS[c.gameType];
    let head = `${c.gameType || "?"} · ${c.date || "datum saknas"} · bankod ${c.trackcode || "–"} · ${TravCoupon.rowCount(c.legs)} rader`;
    if (expected && expected !== c.legs.length) head += ` · VARNING: ${c.gameType} har ${expected} avdelningar`;
    $("summary").textContent = [head, ...lines].join("\n");
    $("summary").hidden = false;
    store.local.set({ lastInput: $("input").value, gameType: $("gameType").value, date: $("date").value, track: $("track").value });
    return c;
  } catch (err) {
    $("summary").hidden = true;
    if ($("input").value.trim()) showError(err.message);
    return null;
  }
}

async function activeTab() {
  const [tab] = await tabsApi.query({ active: true, currentWindow: true });
  return tab;
}

$("show").addEventListener("click", async () => {
  const c = refresh();
  if (!c) return;
  const tab = await activeTab();
  if (!tab || !/^https:\/\/www\.atg\.se\//.test(tab.url || "")) {
    showError("Öppna kupongen på www.atg.se i den aktiva fliken först.");
    return;
  }
  try {
    await tabsApi.sendMessage(tab.id, { type: "trav-mvp-show", coupon: c });
    window.close();
  } catch (err) {
    showError("Ladda om ATG-sidan och försök igen.");
  }
});

$("xml").addEventListener("click", () => {
  const c = refresh();
  if (!c) return;
  try {
    const { xml, filename } = TravCoupon.toAtgXml(c, c);
    const blob = new Blob([xml], { type: "application/xml" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  } catch (err) {
    showError(err.message);
  }
});

$("copy").addEventListener("click", async () => {
  const c = refresh();
  if (!c) return;
  const text = c.legs.map((l) => `Avd ${l.leg}: ${l.numbers.join(", ")}`).join("\n");
  await navigator.clipboard.writeText(text);
  $("copy").textContent = "Kopierat ✓";
  setTimeout(() => { $("copy").textContent = "Kopiera rader"; }, 1500);
});

["input", "gameType", "date", "track"].forEach((id) => $(id).addEventListener("input", refresh));

// MV3: storage.get ger ett Promise i både Chrome och Firefox.
Promise.resolve(store.local.get(["lastInput", "gameType", "date", "track"])).then(restore);

function restore(saved) {
  saved = saved || {};
  if (saved.lastInput) $("input").value = saved.lastInput;
  if (saved.gameType) $("gameType").value = saved.gameType;
  if (saved.date) $("date").value = saved.date;
  if (saved.track) $("track").value = saved.track;
  refresh();
}
