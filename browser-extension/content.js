/* global TravCoupon, chrome */
// Innehållsskript på www.atg.se.
//
// Visar en flytande checklista med kupongen och markerar de hästknappar på
// ATG-sidan som hör till den öppna avdelningen.
//
// 1. ATG-läge: ATG:s startlista har stabila attribut
//    (button[data-test-id="select-horse-button--startlist"][data-start-number],
//    [data-race-id], data-test-selected, data-test-scratched). Loppets id
//    jämförs med kupongens race_id innan något markeras, så rätt nummer
//    aldrig hamnar i fel avdelning.
// 2. Reservläge: rubriker som "Avd 3" och knappar med bara ett nummer.
// 3. Hittas inget: bara checklistan.
//
// Skriptet klickar bara när användaren trycker "Klicka i markerade", och
// aldrig på något som ser ut att lämna in, betala eller spela.
(function () {
  "use strict";

  const PANEL_ID = "trav-mvp-panel";
  const HILITE = "trav-mvp-hilite";
  const HORSE_BTN = 'button[data-test-id="select-horse-button--startlist"]';
  const LEG_MENU_BTN = 'button[data-test-id="race-menu-leg"]';
  const FORBIDDEN = /(lämna|betala|spela|köp|bekräfta|lägg|submit|pay|checkout|insättning)/i;
  const runtime = (typeof browser !== "undefined" && browser.runtime) ? browser.runtime : chrome.runtime;

  function textOf(el) {
    return (el.innerText || el.textContent || "").replace(/\s+/g, " ").trim();
  }

  function isSelected(el) {
    if (el.getAttribute("data-test-selected") === "true") return true;
    const pressed = el.getAttribute("aria-pressed") || el.getAttribute("aria-checked");
    if (pressed === "true") return true;
    return /\b(selected|active|checked|marked)\b/i.test(String(el.className || ""));
  }

  function isScratched(el) {
    return el.getAttribute("data-test-scratched") === "true" || el.disabled === true;
  }

  function safeToClick(el) {
    if (FORBIDDEN.test(textOf(el)) || FORBIDDEN.test(el.getAttribute("aria-label") || "")) return false;
    if (el.closest("form[action*=pay], [data-test-id*=checkout], [data-testid*=checkout]")) return false;
    return true;
  }

  // ---------- ATG-läge ----------

  function atgOpenLeg(coupon) {
    const first = document.querySelector(HORSE_BTN);
    if (!first) return null;
    const box = first.closest("[data-race-id]");
    const raceId = box ? box.getAttribute("data-race-id") : null;
    let leg = null;
    let how = "";
    if (raceId && coupon.legs.some((l) => l.raceId)) {
      leg = coupon.legs.find((l) => l.raceId === raceId) || null;
      how = leg ? "race_id" : "mismatch";
    } else {
      // Utan race_id i kupongen: vilken avdelningsflik är vald?
      const menu = [...document.querySelectorAll(LEG_MENU_BTN)];
      const active = menu.findIndex((b) => b.getAttribute("aria-current") === "true"
        || b.getAttribute("aria-pressed") === "true" || b.getAttribute("data-test-selected") === "true");
      if (active >= 0) {
        leg = coupon.legs.find((l) => l.leg === active + 1) || null;
        how = "menu";
      }
    }
    return { scope: box || document, raceId, leg, how };
  }

  function atgTargets(info) {
    const targets = [];
    const scratched = [];
    if (!info.leg) return { targets, scratched };
    for (const n of info.leg.numbers) {
      const btn = info.scope.querySelector(`${HORSE_BTN}[data-start-number="${n}"]`);
      if (!btn) continue;
      if (isScratched(btn)) { scratched.push(n); continue; }
      btn.classList.add(HILITE);
      targets.push({ leg: info.leg.leg, number: n, el: btn, raceId: info.raceId });
    }
    return { targets, scratched };
  }

  function goToLeg(legNo) {
    const menu = [...document.querySelectorAll(LEG_MENU_BTN)];
    const btn = menu[legNo - 1];
    if (btn && safeToClick(btn)) { btn.click(); return true; }
    return false;
  }

  // ---------- reservläge ----------

  function numberButtons(scope) {
    const out = [];
    const nodes = scope.querySelectorAll ? scope.querySelectorAll("button,[role=button],[role=checkbox],label") : [];
    for (const el of nodes) {
      if (el.closest(`#${PANEL_ID}`)) continue;
      // Avdelningsflikar, menyer och insatsknappar är inte hästar.
      if (el.closest("nav,[role=tablist],[role=menu],[data-test-id*=menu],[data-test-id*=stake],[data-test-id*=multiplier]")) continue;
      if (/^\d{1,2}$/.test(textOf(el))) out.push(el);
    }
    return out;
  }

  function headingLeg(el) {
    if (el.closest(`#${PANEL_ID}`)) return null;
    const attr = `${el.getAttribute("data-test-id") || ""} ${el.getAttribute("data-testid") || ""}`;
    const am = attr.match(/(?:leg|race|avd)[-_ ]?(\d{1,2})\b/i);
    if (am) return Number(am[1]);
    if (el.children.length <= 3) {
      const t = textOf(el);
      const tm = t.match(/^(?:Avd(?:elning)?\.?|Lopp|V\d{2}[-:]?)\s*(\d{1,2})\b/i);
      if (tm && t.length < 40) return Number(tm[1]);
    }
    return null;
  }

  // Knappar som hör till en rubrik: i rubrikens egen behållare om den bara
  // har en avdelning, annars syskonen fram till nästa avdelningsrubrik.
  function legButtons(head, isHead) {
    let box = head;
    for (let i = 0; i < 6 && box.parentElement; i += 1) {
      box = box.parentElement;
      const heads = [...box.querySelectorAll("*")].filter(isHead);
      if (heads.length > 1) break;
      const buttons = numberButtons(box);
      if (buttons.length >= 5) return buttons;
    }
    const out = [];
    let node = head.nextElementSibling;
    while (node && !isHead(node) && ![...node.querySelectorAll("*")].some(isHead)) {
      out.push(...numberButtons(node));
      node = node.nextElementSibling;
    }
    return out;
  }

  function legContainers() {
    const found = new Map();
    const heads = [...document.querySelectorAll("h1,h2,h3,h4,h5,[role=heading],[data-test-id],[data-testid]")]
      .filter((el) => headingLeg(el) !== null);
    const headSet = new Set(heads);
    const isHead = (el) => headSet.has(el);
    for (const el of heads) {
      const leg = headingLeg(el);
      if (leg < 1 || leg > 8 || found.has(leg)) continue;
      const buttons = legButtons(el, isHead);
      if (buttons.length >= 2) found.set(leg, buttons);
    }
    // Samma knapp får aldrig höra till två avdelningar.
    const owner = new Map();
    for (const [leg, buttons] of found) {
      for (const b of buttons) {
        if (owner.has(b) && owner.get(b) !== leg) { found.delete(leg); found.delete(owner.get(b)); }
        owner.set(b, leg);
      }
    }
    return found;
  }

  function fallbackTargets(coupon) {
    const legs = legContainers();
    const targets = [];
    for (const l of coupon.legs) {
      const buttons = legs.get(l.leg);
      if (!buttons) continue;
      for (const btn of buttons) {
        const n = Number(textOf(btn));
        if (l.numbers.includes(n)) {
          btn.classList.add(HILITE);
          targets.push({ leg: l.leg, number: n, el: btn, raceId: null });
        }
      }
    }
    return { legsFound: legs.size, targets };
  }

  // ---------- gemensamt ----------

  function clearHighlights() {
    document.querySelectorAll(`.${HILITE}`).forEach((el) => el.classList.remove(HILITE));
  }

  function scan(coupon) {
    clearHighlights();
    const info = atgOpenLeg(coupon);
    if (info) {
      const { targets, scratched } = atgTargets(info);
      let message;
      if (info.how === "mismatch") {
        message = `Öppet lopp (${info.raceId}) finns inte i kupongen. Byt avdelning eller spel.`;
      } else if (!info.leg) {
        message = "Kunde inte avgöra vilken avdelning som är öppen. Klicka en avdelning i listan.";
      } else {
        message = `Avd ${info.leg.leg} är öppen: ${targets.length}/${info.leg.numbers.length} hästar markerade.`;
        if (scratched.length) message += ` Strukna: ${scratched.join(", ")} – välj ersättare själv.`;
      }
      return { mode: "atg", openLeg: info.leg ? info.leg.leg : null, targets, message };
    }
    const fb = fallbackTargets(coupon);
    const want = coupon.legs.reduce((a, l) => a + l.numbers.length, 0);
    // I reservläget klickar vi bara om varje häst hittades exakt en gång.
    const exact = fb.targets.length === want && fb.legsFound === coupon.legs.length;
    return {
      mode: fb.legsFound ? "fallback" : "none",
      openLeg: null,
      targets: exact ? fb.targets : [],
      message: fb.legsFound
        ? `Hittade ${fb.legsFound} avdelningar och ${fb.targets.length}/${want} hästar på sidan.`
          + (exact ? "" : " Sidan går inte att läsa säkert: bocka av i checklistan i stället.")
        : "Hittade ingen kupong på sidan. Öppna spelet på atg.se, eller använd checklistan.",
    };
  }

  // Sidan kan ha bytt avdelning sedan markeringen. Kontrollera varje knapp igen.
  function stillValid(t) {
    if (!t.el.isConnected) return false;
    if (t.raceId) {
      const box = t.el.closest("[data-race-id]");
      if (!box || box.getAttribute("data-race-id") !== t.raceId) return false;
      if (Number(t.el.getAttribute("data-start-number")) !== t.number) return false;
      return true;
    }
    return Number(textOf(t.el)) === t.number;
  }

  function clickTargets(targets) {
    let clicked = 0;
    const failed = [];
    if (targets.some((t) => !stillValid(t))) {
      return Promise.resolve({ clicked: 0, failed: targets.map((t) => t.number), stale: true });
    }
    for (const t of targets) {
      if (!safeToClick(t.el) || isSelected(t.el) || isScratched(t.el)) continue;
      t.el.click();
      clicked += 1;
    }
    return new Promise((resolve) => {
      setTimeout(() => {
        for (const t of targets) if (!isSelected(t.el)) failed.push(t.number);
        resolve({ clicked, failed });
      }, 400);
    });
  }

  function render(coupon) {
    let panel = document.getElementById(PANEL_ID);
    if (panel) panel.remove();
    panel = document.createElement("aside");
    panel.id = PANEL_ID;
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", "Trav MVP kupong");
    const done = new Set();

    const head = document.createElement("div");
    head.className = "tm-head";
    const title = document.createElement("strong");
    title.textContent = `${coupon.gameType || "Kupong"} · ${TravCoupon.rowCount(coupon.legs)} rader`;
    const close = document.createElement("button");
    close.className = "tm-x";
    close.textContent = "×";
    close.title = "Stäng";
    close.addEventListener("click", () => { panel.remove(); clearHighlights(); });
    head.append(title, close);
    panel.append(head);

    const list = document.createElement("ol");
    list.className = "tm-legs";
    const legRows = new Map();
    for (const l of coupon.legs) {
      const li = document.createElement("li");
      const label = document.createElement("button");
      label.className = "tm-leg";
      label.textContent = `Avd ${l.leg}`;
      label.title = "Gå till avdelningen på ATG-sidan";
      label.addEventListener("click", () => {
        if (goToLeg(l.leg)) setTimeout(refresh, 700);
      });
      li.append(label);
      for (const n of l.numbers) {
        const chip = document.createElement("button");
        chip.className = "tm-chip";
        chip.textContent = String(n);
        chip.title = "Bocka av när hästen är markerad på kupongen";
        chip.addEventListener("click", () => chip.classList.toggle("tm-done"));
        li.append(chip);
      }
      if (l.reserves && l.reserves.length) {
        const r = document.createElement("span");
        r.className = "tm-res";
        r.textContent = `res ${l.reserves.join(", ")}`;
        li.append(r);
      }
      legRows.set(l.leg, li);
      list.append(li);
    }
    panel.append(list);

    const status = document.createElement("div");
    status.className = "tm-status";
    status.setAttribute("aria-live", "polite");
    panel.append(status);

    const actions = document.createElement("div");
    actions.className = "tm-actions";
    const find = document.createElement("button");
    find.textContent = "Markera på sidan";
    const click = document.createElement("button");
    click.textContent = "Klicka i markerade";
    click.className = "tm-primary";
    click.disabled = true;
    let last = { targets: [] };

    function refresh() {
      last = scan(coupon);
      status.textContent = last.message;
      click.disabled = last.targets.length === 0;
      legRows.forEach((li, legNo) => li.classList.toggle("tm-open", legNo === last.openLeg));
    }
    find.addEventListener("click", refresh);
    click.addEventListener("click", async () => {
      click.disabled = true;
      const { clicked, failed, stale } = await clickTargets(last.targets);
      if (stale) {
        refresh();
        status.textContent = "Sidan ändrades sedan markeringen. Inget klickades. Kontrollera och försök igen.";
        click.disabled = last.targets.length === 0;
        return;
      }
      const legs = [...new Set(last.targets.map((t) => t.leg))];
      if (!failed.length) legs.forEach((leg) => { done.add(leg); legRows.get(leg)?.classList.add("tm-legdone"); });
      status.textContent = failed.length
        ? `Klickade ${clicked}. Kontrollera nummer ${failed.join(", ")} för hand.`
        : `Klickade i ${clicked} hästar. Klara avdelningar: ${done.size}/${coupon.legs.length}. Lämna in själv när allt stämmer.`;
      click.disabled = false;
    });
    actions.append(find, click);
    panel.append(actions);

    const fine = document.createElement("p");
    fine.className = "tm-fine";
    fine.textContent = "Lämnar aldrig in. Kontrollera alltid kupongen själv.";
    panel.append(fine);
    document.body.append(panel);
    refresh();
  }

  runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (message && message.type === "trav-mvp-show" && message.coupon) {
      render(message.coupon);
      sendResponse({ ok: true });
    }
    return false;
  });
})();
