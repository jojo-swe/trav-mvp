# Trav MVP — V75/V85-prediktion (privat)

Personligt forskningsprojekt: historisk svensk travdata → vinstsannolikheter per häst, med fokus på **tränarbyte**, **distansbetingad form** och **marknadsprissättning**.

> **Ansvar — läs detta.** Detta är ett personligt analysverktyg, inte finansiell rådgivning och inte speltips. Travspel är slumpmässigt och riskfyllt. **Placera inga spel automatiskt.** ATG förbjuder **robotspel** (automatiserad kupongoptimering mot andra spelares kuponger). Skripten hämtar bara publik racinginfo-JSON och skriver ett textförslag.

## Snabbstart

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 1. Historik: ett år svenska travlopp (första gången), sedan bara nya dagar
python scripts/fetch_atg_sample.py --expand --lookback-days 365
python scripts/fetch_atg_sample.py --update

# 2. Nästa V75/V85: förslag, spikar, system inom budget och ATG-fil
python scripts/predict_live.py --budget 150
python scripts/predict_live.py --game-type V86 --budget 100 --mode value
python scripts/predict_live.py --game-file data/game_V85_2025-10-25.json   # offline, sparad omgång

# 3. Grafiskt gränssnitt
streamlit run scripts/gui.py
```

Resultatet hamnar i `data/live/`:

| Fil | Till vad |
|-----|----------|
| `suggested_rows.txt` / `.json` | Hela rapporten, läsbar respektive maskinläsbar |
| `trav-mvp_<spel>_<datum>_<crc>.xml` | **ATG-fil.** Ladda upp på atg.se/spel/reducerat → lämna fil (inloggad) |
| `coupon_<id>.txt` | Raden att klistra in eller bocka av, `Avd 1: 3, 7` |
| `coupon_<id>.json` | Klistra in i webbläsartillägget |

## Vad som är nytt (nov 2026)

**Buggar som gav sämre tips, nu rättade**

1. **Galopp och oplacerad räknades inte i formen.** Placering 0 (28 % av alla starter) hoppades över, så fyra galopper och en seger gav perfekt form. Nu räknas de som 0. Formen räknas om från CSV:n vid varje träning, så rättelsen gäller direkt utan ny hämtning.
2. **Diskade/galopperade hästar slängdes ur historiken.** De hade odds och förlorade, men försvann ur träningen. Fältstorlek och marknad räknades på för få hästar och modellen lärde sig aldrig galopprisken. Parsern behåller dem nu (`place=0`, `galloped`, `disqualified`). Kräver ny hämtning för att slå igenom i historiken.
3. **Poolandelen betydde olika saker.** I historiken var `market_share_pool` en kopia av vinnaroddsen, live var den V-spelets streck. Modellen fick alltså fel värde live. Den används inte längre som feature, bara för streckvärde.
4. **Saknade vinnarodds förstörde tipsen.** Utan odds (dagar före loppet) fylldes medianen i och modellen blev sämre än slumpen. Nu används streck som marknad, och saknas båda används grundmodellen ensam med en varning.
5. **Live-modellen såg aldrig de senaste 2,5 månaderna.** Den tränas nu om på all historik. Mått räknas på lopp som inte använts till något.
6. **Sannolikheterna summerade inte till 1 per lopp.** Det gjorde value och radsannolikheter skeva. Nu är de normaliserade.
7. Odds 1,00 tappades, `dead`/`winter`-bana saknade kod, och en ny klon kunde skriva över hela historiken vid hämtning. Rättat.

**Nya funktioner**

- **Benter-blandning.** En grundmodell (bara fakta om häst, kusk, tränare, lopp) blandas per lopp med marknaden: `p ∝ exp(a·logit(grund) + b·log(marknad))`. Vikterna skattas på osedda lopp.
- **Spikar** (starka lågoddsare värda att stå ensamma på), **value-hästar** (chans högre än streck eller odds) och **system inom budget** med rätt radpris per spelform.
- **ATG-fil** enligt ATG:s officiella XML-schema för Filinlämning, plus text att klistra in.
- **Webbläsartillägg** som markerar kupongen på atg.se. Lämnar aldrig in.
- **Telegram och Slack:** notiser, en Telegram-bot (`/tips V85 150`) och ett Slack-slashkommando.
- **Nytt GUI** med flikar, redigerbart system och nedladdning av ATG-filen.
- **Driftsättning:** Docker, docker compose, systemd-timer och GitHub Actions.

## Hur bra är modellen?

Mätt på 895 lopp (2026-08-28 – 2026-10-07) som varken grundmodellen eller blandningen tränats på:

| | Modell + marknad | Bara marknad | Grundmodell utan odds |
|--|--|--|--|
| Fel per lopp (−log p vinnare, lägre bättre) | **1,553** | 1,566 | 1,876 |
| Vinnaren som etta | **44,1 %** | 43,4 % | 31,3 % |

Modellens favorit per chansnivå, samma lopp:

| Modellens chans | Lopp | Snitt chans | Vann |
|--|--|--|--|
| 30–40 % | 261 | 35,0 % | 33,0 % |
| 40–50 % | 220 | 44,9 % | 47,7 % |
| 50–60 % | 141 | 54,6 % | 56,7 % |
| 60–100 % | 123 | 68,1 % | 71,5 % |

Favoriterna är välkalibrerade, och i hela holdouten gav marknaden de starkaste favoriterna (modell 68 %) bara 61 %. Starka favoriter är ofta underspelade. Det är dem spikreglerna letar efter.

> **Försiktighet.** Backtesten (`python scripts/train_mvp.py`) visar positiv avkastning för value-spel, men den bygger på stängningsodds i ofta små pooler, och den incheckade historiken saknar diskade hästar (punkt 2 ovan), vilket gör alla backtester för optimistiska. Ingen garanti. Spela för pengar du har råd att förlora.

## Spikar, value och system

| Begrepp | Regel |
|--|--|
| **Stark spik** | chans ≥ 50 % och ≥ 1,8 × tvåan. Står ensam i systemet. |
| **Spik** | chans ≥ 40 % och ≥ 1,5 × tvåan. Kan garderas om budgeten räcker. |
| Ingen spik om | ingen marknad finns, hästen har < 3 starter, eller > 40 % galopp/oplacerad senaste fem |
| **Underspelad / överspelad** | chans / streck ≥ 1,10 respektive < 0,80 |
| **Value** | chans ≥ 8 % och chans/streck ≥ 1,3 eller chans × odds ≥ 1,15 |

Systemet byggs girigt: varje steg lägger till den häst som höjer chansen för alla rätt mest per krona, tills budgeten tar slut. `--mode value` föredrar understreckade hästar för bättre utdelning. Rapporten visar chansen för t.ex. 8, 7 och 6 rätt.

Radpris (ATG, nov 2026): V75 0,60 kr (från 28 nov), V85 0,50, V86 0,25, V64/V65/GS75/V5 1, V4 2, V3 10, DD/LD minst 5 kr.

## Till ATG: fil, text eller tillägg

**Fil (rekommenderas).** ATG tar emot XML under atg.se/spel/reducerat → *lämna fil* (inloggad). Filen följer [ATG File Betting XSD](https://static-content.prod.c1.atg.cloud/filebet-schema/latest/atg_filebetting.xsd), med reserver och bankod, och filnamnet slutar med en CRC16-kontrollsumma. ATG har ingen import av vanlig text för egna rader (det är Svenska Spel). Ladda upp, kontrollera och betala själv.

**Text.** `coupon_<id>.txt` har en avdelning per rad. Den är till för att bocka av mot kupongen.

**Webbläsartillägg** (`browser-extension/`, Chrome/Edge/Firefox, Manifest V3):

1. Chrome/Edge: `chrome://extensions` → *Utvecklarläge* → **Läs in okomprimerat** → välj `browser-extension/`. Firefox: `about:debugging` → *Den här Firefox* → **Läs in tillfälligt tillägg** → `manifest.json`.
2. Öppna spelet på atg.se, klicka på ikonen och klistra in `coupon_<id>.json` (eller raden `V85 1:3-2:4/7-…`).
3. **Visa checklista** öppnar en panel och markerar hästarna i den öppna avdelningen. Loppets id kontrolleras först, så rätt nummer aldrig hamnar i fel lopp. **Klicka i markerade** väljer dem. Strukna och redan valda hästar rörs inte.
4. Tillägget kan också skapa ATG-filen direkt.

Tillägget klickar aldrig på något som lämnar in, betalar eller spelar. Om ATG ändrar sidan visas checklistan ändå.

## Telegram och Slack

Hemligheter läses bara från miljövariabler (se `.env.example`) och skrivs aldrig ut.

```bash
export TELEGRAM_BOT_TOKEN=...   TELEGRAM_CHAT_ID=...
export SLACK_WEBHOOK_URL=...
python scripts/notify.py --test                       # provmeddelande
python scripts/predict_live.py --notify telegram,slack # rapport + ATG-fil i Telegram

# Telegram-bot: /tips V85 150 value
export TELEGRAM_ALLOWED_CHAT_IDS=<ditt chatt-id>       # /id i boten visar det
python scripts/telegram_bot.py

# Slack-slashkommando /tips (kräver publik HTTPS-adress, t.ex. via tunnel)
export SLACK_SIGNING_SECRET=...
python scripts/slack_bot.py --port 3000                # Request URL: https://<adress>/slack/command
```

## Driftsättning

| Sätt | Kommando |
|--|--|
| Docker | `docker compose up -d gui` → http://localhost:8501 |
| Schemalagd analys i Docker | `docker compose run --rm update && docker compose run --rm predict` (cron på värden) |
| Bottar i Docker | `docker compose --profile bots up -d` |
| Linux-server | `deploy/systemd/trav-predict.{service,timer}` (fre/lör 09:10) och `trav-telegram.service` |
| GitHub Actions | `.github/workflows/predict.yml` (fre/lör + manuellt), rapporten som artefakt, notis via repo-hemligheter |
| Tester i CI | `.github/workflows/tests.yml` |

ATG:s API kan blockera molnleverantörers IP-adresser. Fungerar inte Actions, kör hemma eller på egen server.

## V75 vs V85 (struktur, okt 2026)

| Spel | Avdelningar | Utdelning | Status |
|------|-------------|-----------|--------|
| **V75** | 7 vinnare | 7 / 6 / 5 rätt | Tillbaka som lördagsspel från **28 nov 2026** (radpris 60 öre). Källa: [omatg.se](https://omatg.se/nyheter/v75-tillbaka-pa-lordagarna-premiar-28-november/) |
| **V85** | 8 vinnare | 8 / 7 / 6 / 5 rätt | Premiär 25 okt 2025; **pausas** när V75 återkommer. Källa: samma + [ATG kundservice](https://atg-extern.kb.kundo.se/guide/vilka-spelformer-finns-och-hur-hogt-ar-radpriset) |

MVP:t modellerar **per-lopp vinstsannolikhet**. V75, V85, V86, V64, V65, V5, V4, V3, GS75, DD och LD är samma radbygge med olika antal avdelningar. Trio, Tvilling, Komb, Plats och Top7 är inte med: de kräver plats- eller ordningssannolikhet, inte bara vinnare per avdelning. Galopp tippas inte.

| Spel | Avdelningar | Poolnyckel | Anrop |
|------|-------------|------------|--------|
| V75 | 7 | `V75` | `python scripts/predict_live.py --game-type V75` |
| V85 | 8 | `V85` | `python scripts/predict_live.py --game-type V85` |
| V86 | 8 | `V86` | `python scripts/predict_live.py --game-type V86` |
| V64 | 6 | `V64` | `python scripts/predict_live.py --game-type V64` |
| V65 | 6 | `V65` | `python scripts/predict_live.py --game-type V65` |
| V5 | 5 | `V5` | `python scripts/predict_live.py --game-type V5` |
| V4 | 4 | `V4` | `python scripts/predict_live.py --game-type V4` |
| V3 | 3 | `V3` | `python scripts/predict_live.py --game-type V3` |
| GS75 | 7 | `GS75` | `python scripts/predict_live.py --game-type GS75` |
| DD | 2 | `dd` + `comboOdds` | `python scripts/predict_live.py --game-type DD` |
| LD | 2 | `ld` + `comboOdds` | `python scripts/predict_live.py --game-type LD` |

---

## 1) Datakällor — maximal officiell täckning

### A. ATG — publikt JSON (`racinginfo`) ★ primär för MVP

Odokumenterat men **live utan inloggning** (verifierat okt 2026):

| Endpoint | URL-mönster | Innehåll |
|----------|-------------|----------|
| Dagkalender | `https://www.atg.se/services/racinginfo/v1/api/calendar/day/YYYY-MM-DD` | Banor, lopp, `games` (V75/V85/V64…) |
| Spelomgång | `…/games/{GameType_YYYY-MM-DD_track_race}` | Alla avdelningar, starter, **pooler**, resultat, jackpot |
| Lopp | `…/races/{YYYY-MM-DD_track_n}` | Distans, startmetod, banförhållande, starter |
| Start | `…/races/{id}/start/{n}` | Djup häst/kusk |
| Häst | `…/horses/{id}` | Statistik, stamtavla, pengar |

**Fält som API:t faktiskt levererar (ur stickprov):**

- Identitet: häst, kusk, tränare (id + namn), ägare, uppfödare, hemmahana  
- Lopp: distans, autostart/volt, bana, `track.condition` (t.ex. `light`)  
- Resultat: placering, km-tid, prispengar, `finalOdds`  
- **Marknad:** `pools.vinnare.odds` / `finalOdds` (×100), `pools.plats`, speltypens `betDistribution` (alltid /10000 = andel)  
- Form/utrustning: skor (`shoes`), vagn/sulky (`sulky`), rekord per distansklass, `lastFiveStarts.averageOdds`, års- och livsstatistik (seger%/plats%)  
- Media-id för video  

**Djup:** historiska dagar svarar (stickprov 2024–2025). **Machine-readable:** ja (JSON). **Gratis:** ja för läsning i webbläsare/API-stil. **ToS:** ej explicit “öppen data”; ATG förbjuder **robotspel** ([guide](https://atg-extern.kb.kundo.se/guide/vad-ar-robotspel)). Bulk-scraping kan bryta villkor — håll dig till rimlig rate, gärna partneravtal för produktion.

### B. ATG — officiella partnerflöden (AIS m.m.)

- [swedishhorseracing.com — Offer and solution](https://www.swedishhorseracing.com/for-partners/offer-and-solution): **AIS** (SOAP/XML), XML race cards, PDF-program, tips/handicapping/ranking från tredjepart, **bulk historik som textfiler** för certifierade partners.  
- Inte publikt för hobby-API-nyckel.

### C. ATG startlista / “robot-” & automatiserad info (UI + underliggande data)

Ingen separat publik produkt som heter exakt **“robotinformation”** hittades. Närmaste **officiella** automatiserade / rika startlistefält:

| Källa | URL | Vad |
|-------|-----|-----|
| Tolka startlista | https://atg-extern.kb.kundo.se/guide/hur-tolkar-jag-informationen-i-startlistan | Spel%, formrader, tipskommentar (TR Media), Travfakta-loppkommentar, vagn, skor, trend |
| Vagninformation | https://atg-extern.kb.kundo.se/guide/vad-ar-vagninfo-och-hur-fungerar-det | Sulkytyp från **Svensk Travsport** via ATG |
| Förkortningar | https://atg-extern.kb.kundo.se/guide/forkortningar-i-startlistan → travsport.se PDF | Officiella koder |
| Harry Boy | https://atg-extern.kb.kundo.se/guide/harry-boy-vad-ar-det-och-hur-fungerar-det | ATG:s **algoritmiska** systembyggare (Original/Favorit/Chans) — inte öppet API |
| Elli (AI) | https://atg-extern.kb.kundo.se/guide/spelassistenten-elli-hast-fragor-kuponger-och-statistik | Inloggad AI över ATG-data — inte API |
| Robotspel (förbud) | https://atg-extern.kb.kundo.se/guide/vad-ar-robotspel | Viktigt: inte samma sak som datamodell |

I vårt CSV mappas “robot-/startliste-automation” till fält som redan finns i racinginfo: **sko, sulky, odds, betDistribution, statistik**.

### D. Svensk Travsport / travsport.se / Sportinfo

| Resurs | URL | Machine-readable | Kommentar |
|--------|-----|------------------|-----------|
| Sportinfo hästsök | https://sportapp.travsport.se/sportinfo/horse | Web UI (+ ev. underliggande XHR) | Karriärresultat, stamtavla, ägare — **gratis att titta** |
| Startlista tävlingsdag | https://sportapp.travsport.se/race/raceday/…/startlist/all | HTML (+ “Exportera”) | Propositioner, priser, spår |
| Resultat | https://sportapp.travsport.se/race/raceday/…/results/… | HTML | Placering, tid, **banförhållande**, bestraffningar |
| travsport.se | https://www.travsport.se/ | Portal | Kalender, nyheter, Pegasus-rapporter |
| Sportdata-licens | t.ex. Unibet–ST-avtal (press) | — | Officiell sportdata är **licensierad**, inte öppet API |

### E. Tredjepart (inte officiellt, men transparanta)

| Källa | URL | Pris | Kommentar |
|-------|-----|------|-----------|
| Travmaskinen API | https://travmaskinen.se/api-access | Prognos ~1499 kr/mån, databas ~2499 kr/mån | JSON sedan 2012; XGBoost+Benter, AUC ~0.83 enligt deras [metodologi](https://travmaskinen.se/metodologi) — de anger att rådata kommer från ATG:s publika API |
| Parse “ATG Horse Racing API” | https://parse.bot/… | Betald wrapper | Wrapper runt atg.se |

### F. Forskning

- DiVA: *Prediction of Swedish Harness Racing* — historiskt scraped travsport.se (ej rekommenderat som legal väg idag).

---

## Modellen i korthet

- **Grundmodell:** `HistGradientBoostingClassifier` på 26 features utan aktuella odds: form (oplacerad = 0), segerandel senaste starter, galopp-/oplaceringsandel, vila, starter senaste 90 dagar, distansform, tränar-/kuskbyte, spår, fält, distans, auto/volt, bana, ålder, kön, karriär- och årsstatistik, skor/vagn. Nyare starter väger mer (halveringstid 180 dagar).
- **Blandning:** villkorad logit per lopp med marknaden (vinnarodds, annars streck). Summerar till 1 per lopp.
- **Utvärdering:** strikt tidsbaserad. Träning före brytdatum, blandning skattad på första halvan av resten, alla mått på andra halvan.
- **Live:** grundmodellen tränas om på all historik och cachas i `data/model_cache/` tills CSV:n ändras.
- **Oddslogg:** varje körning sparar odds och streck i `data/odds_snapshots.jsonl`. Med några månaders logg kan blandningen skattas mot tidiga odds i stället för stängningsodds.

## Filer

```
scripts/fetch_atg_sample.py   ATG racinginfo: historik (--expand/--update) och parser
scripts/mvp_core.py           features, grundmodell, Benter-blandning, utvärdering, cache
scripts/tips.py               spikar, value, system inom budget
scripts/atg_export.py         ATG-XML, text, JSON till tillägget
scripts/predict_live.py       nästa omgång → rapport, filer, notiser
scripts/notify.py             Telegram och Slack
scripts/telegram_bot.py       Telegram-bot (/tips)
scripts/slack_bot.py          Slack-slashkommando
scripts/gui.py                Streamlit-GUI
scripts/train_mvp.py          träna och skriv mått/backtest
browser-extension/            Manifest V3-tillägg för atg.se
deploy/systemd/               timer och tjänster
tests/                        python -m pytest, node tests/test_extension.js
```

Tester: `python -m pytest -q` och `node tests/test_extension.js`. Tilläggets sidtest körs med Playwright: `NODE_PATH=$(npm root -g) node tests/test_extension_dom.js`.

## Privacy / Integritet

Inga privata uppgifter i git eller i PR-text. Reglerna ligger i `.gitleaks.toml` och körs lokalt med `pre-commit install` samt i CI. Så här installeras kitet: [docs/privacy-guard.md](docs/privacy-guard.md). Agentinstruktioner: [AGENTS.md](AGENTS.md).

## Licens / privat

Privat repo. Data från ATG/ST tillhör respektive rättighetsinnehavare — använd för personlig analys enligt deras villkor.
