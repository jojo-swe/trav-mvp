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
2. **Diskade/galopperade hästar slängdes ur historiken.** De hade odds och förlorade, men försvann ur träningen. Fältstorlek och marknad räknades på för få hästar och modellen lärde sig aldrig galopprisken. Parsern behåller dem nu (`place=0`, `galloped`, `disqualified`). Hämtningen 2026-11-06 skrev om fönstret 2025-11-06–2026-11-05 (6 707 diskade starter). 5 659 äldre rader, 2025-10-10–2025-11-05, ligger kvar från den tidigare filen och har fortfarande poolandel lika med vinnaroddsen och inga diskade.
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

Körning 2026-11-06 av `python scripts/train_mvp.py` på `data/atg_starters.csv`: 81 306 starter (2025-10-10–2026-11-05), varav 60 978 i träning och 20 328 i test. Grundmodellen är tränad på datum före 2026-08-12. Blandningen skattas på 2026-08-12–2026-09-23. Måtten nedan är den senare, helt osedda halvan av testet: 943 lopp från 2026-09-23. Live-modellen tränas sedan om på allt t.o.m. 2026-11-05 och ingår inte i tabellen.

| | Modell + marknad | Bara marknad | Grundmodell utan odds |
|--|--|--|--|
| Fel per lopp (−log p vinnare, lägre bättre) | **1,6865** | 1,6926 | 2,0085 |
| Vinnaren som etta | **42,1 %** (397/943) | 42,1 % (397/943) | 29,1 % (274/943) |

Modellens favorit per chansnivå, samma 943 lopp. Avkastningen är 1 kr på vinnare till stängningsodds:

| Modellens chans | Lopp | Snitt chans | Vann | Avkastning |
|--|--|--|--|--|
| 30–40 % | 306 | 35,0 % | 35,3 % | −5,8 % |
| 40–50 % | 227 | 45,0 % | 44,9 % | −6,4 % |
| 50–60 % | 146 | 54,5 % | 58,2 % | +0,1 % |
| 60–100 % | 89 | 68,3 % | 65,2 % | −10,5 % |

Value-spel (`chans × stängningsodds` minst 1,05, 1,15 och 1,30) gav noll starter i den här holdouten. Skriptet skrev därför inga value-rader. Den tidigare texten om positiv value-avkastning och om att marknaden bara träffade 61 % av de starkaste favoriterna gäller inte den här körningen.

> **Försiktighet.** Avkastningen bygger på stängningsodds, ofta i små pooler, och är en övre gräns för vad tidigare odds hade gett. Fönstret 2025-11-06–2026-11-05 innehåller diskade hästar; de 5 659 äldre raderna gör det inte. Ingen garanti och ingen utlovad vinst.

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

## Reducerade system

Som i Travcash nybörjarguide till reducerat V75: bygg ett större system och behåll bara raderna som uppfyller villkor. Villkoren är samma som i ATG:s reduceringsverktyg.

| Villkor | Flagga | Betydelse |
|--|--|--|
| ABC | `--abc "A>=5,C<=1"` | A = avdelningens etta och hästar nära den, B = rimliga (≥ 10 %), C = chansbud |
| Utgångshästar | `--min-base 5` / `--max-base` | utgång = modellens etta i varje avdelning |
| Poäng | `--points 250-400` | poäng = chans i procent, radens summa i intervallet |
| Utdelning | `--payout 5000-200000` | streckindex 1/∏streck, låga värden = favoritrader |

```bash
python scripts/predict_live.py --budget 100 --reduce                     # villkor väljs automatiskt inom budget
python scripts/predict_live.py --budget 100 --abc "A>=5,C<=1" --full-budget 300
```

Raderna komprimeras exakt till så få kuponger som möjligt och skrivs till `trav-mvp-reducerat_<spel>_<datum>_<crc>.xml`. Rapporten jämför alltid med ett vanligt system för samma pengar. På V85 2025-10-25 gav automatisk reducering (A≥6 ur 960 rader) 186 rader för 93 kr och 3,26 % chans för alla rätt, mot 2,77 % för ett vanligt system för 90 kr. Reducerade kuponger kan bara lämnas in som fil, inte via tillägget.

## Alla spelformer

| Spelform | Avdelningar | Kommando | ATG-fil |
|--|--|--|--|
| V75, V85, V86, GS75 | 7–8 | `predict_live.py --game-type V86` | ja |
| V64, V65, V5, V4, V3 | 3–6 | `predict_live.py --game-type V64` | ja |
| Dagens/Lunch Dubbel | 2 | `predict_live.py --game-type DD` | ja |
| Vinnare | 1 lopp | `predict_race.py --race 5 --bet vinnare` | nej, lämna på sidan |
| Plats | 1 lopp | `predict_race.py --race 5 --bet plats` | nej |
| Tvilling | 1 lopp | `predict_race.py --race 5 --bet tvilling` | ja |
| Komb | 1 lopp | `predict_race.py --race 5 --bet komb` | ja |
| Trio | 1 lopp | `predict_race.py --race 5 --bet trio` | ja |
| Top 7 | 1 lopp | `predict_race.py --race 5 --bet top7` | nej |

`predict_race.py` utan `--bet` ger alla sex. Utan `--race` väljs nästa lopp på dagens V-bana. `--track Solvalla`, `--race-id 2026-11-07_9_5` och `--game-file … --race 3` fungerar också, och `predict_live.py --game-type trio --race 5` skickar vidare.

Placeringschanser räknas från vinstchanserna med Harville med rabatt (Lo, Bacon-Shone & Busche): tvåan väljs med vikt p^0,81 och trean med p^0,65, så favoriter inte överskattas på andra- och tredjeplats. Plats betalar topp 3 vid minst 7 startande, annars topp 2. Tvilling/Komb/Trio byggs girigt inom budget med ATG:s tillåtna insatser (Trio från 2 kr, Komb/Tvilling från 5 kr per kombination).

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

# Telegram-bot: /tips V85 150 value  och  /lopp 5 trio 60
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

MVP:t modellerar **per-lopp vinstsannolikhet**. V-spelen och dubbeln är samma radbygge med olika antal avdelningar. Plats, Tvilling, Komb, Trio och Top 7 räknas från vinstchanserna (se *Alla spelformer*). Galopp tippas inte.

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

## Råarkiv

Varje svar från ATG sparas komprimerat i `data/raw/` (gitignorerat), även fält som modellen inte använder i dag. Ägare, uppfödare och födelseår tas bort innan sparning; tränar- och kusknamn behålls.

```
data/raw/calendar/2026/11/2026-11-07.json.gz
data/raw/races/2026/11/2026-11-07_9_5.json.gz
data/raw/starts/2026/11/2026-11-07_9_5_3.json.gz
data/raw/games/2026/11/V85_2026-11-07_9_5/20261107T093000Z.json.gz   # en ögonblicksbild per hämtning
data/raw/horses/771801.json.gz
```

Omgångar sparas med tidsstämpel eftersom odds och streck ändras fram till start. Får parsern nya fält byggs historiken om från arkivet på några minuter, utan ATG-anrop:

```bash
python scripts/fetch_atg_sample.py --from-raw                 # allt i arkivet
python scripts/fetch_atg_sample.py --from-raw --from-date 2026-01-01
TRAV_RAW_ARCHIVE=0 python scripts/predict_live.py             # stäng av arkivet
```

Ett år blir uppskattningsvis 50–100 MB. Data som hämtades före november 2026 finns inte i arkivet.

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
scripts/reduction.py          reducerade system (ABC, utgång, poäng, utdelning)
scripts/single_race.py        Vinnare, Plats, Tvilling, Komb, Trio, Top 7
scripts/predict_race.py       tips för ett enskilt lopp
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
