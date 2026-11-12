# Changelog

## Opublicerat

### Råarkiv
- Varje ATG-svar sparas komprimerat och sorterat i `data/raw/` (kalender, lopp, starter, hästar, omgångar med tidsstämpel). `fetch_atg_sample.py --from-raw` bygger historiken från arkivet utan nätanrop. `TRAV_RAW_ARCHIVE=0` stänger av det.

### Tips och data
- Oplacerad, galopp och diskad (placering 0) räknas som 0 i form och distansform i stället för att hoppas över. Nya features: segerandel och oplaceringsandel senaste fem, dagar sedan senaste start, starter senaste 90 dagarna, auto/volt.
- Historikfeatures räknas om från CSV:n vid varje träning, så träning och live använder samma kod.
- Parsern behåller galopperade/diskade starter (`place=0`, `galloped`, `disqualified`) och läser handikapp (`start_distance`, `handicap_m`). Odds 1,00 behålls.
- `market_share_pool` och `market_share_missing` är inte längre features. Historikens värde var en kopia av vinnaroddsen, live är det V-spelets streck.
- Grundmodell utan aktuella odds plus Benter-blandning med marknaden per lopp. Sannolikheterna summerar till 1 per lopp. Saknas vinnarodds används streck, saknas båda används grundmodellen med varning.
- Mått räknas på lopp som varken modell eller blandning sett. Live-modellen tränas på all historik och cachas i `data/model_cache/`.
- Spikar, value-hästar och system inom budget med radpris per spelform (`--budget`, `--mode prob|value`).
- Varning när historiken är äldre än 7 dagar. `fetch_atg_sample.py --update` hämtar bara saknade dagar och skriver aldrig över befintliga rader.
- Odds och streck loggas per körning i `data/odds_snapshots.jsonl`.

### Reducering och spelformer
- Reducerade system med ABC-, utgångs-, poäng- och streckvillkor (`--reduce`, `--abc`, `--min-base`, `--points`, `--payout`, `--full-budget`). Automatisk sökning inom budget, jämförelse med vanligt system för samma pengar, exakt kupongkomprimering och ATG-fil med flera kuponger.
- Vinnare, Plats, Tvilling, Komb, Trio och Top 7 för enskilda lopp (`predict_race.py`, `/lopp` i Telegram, `lopp` i Slack, sektion i GUI:t). ATG-fil för Tvilling, Komb och Trio. Platsodds läses från poolen.

### Export, notiser och gränssnitt
- ATG-fil (XML) för Filinlämning enligt ATG:s senaste schema, med reserver, bankod och CRC16 i filnamnet. Text att klistra in och JSON till tillägget.
- Webbläsartillägg (Manifest V3) som visar checklista och markerar hästar på atg.se, kontrollerar loppets id och aldrig lämnar in.
- Telegram och Slack: `--notify`, `notify.py`, Telegram-bot (`/tips`) och Slack-slashkommando med signaturkontroll.
- Nytt Streamlit-GUI med flikar för omgång, modell, data och hjälp. Systemet kan ändras per avdelning och laddas ner som ATG-fil.
- `--game-file` kör en sparad omgång offline. Nyhetssökningen är avstängd som standard (`--news` slår på den).
- Docker, docker compose, systemd-timer och GitHub Actions för tester och schemalagd analys.

### Tidigare
- Hästar utan ATG-`horse.id` behålls. Fallback-id är `noid:{start-id}` (annars namn och startnummer) och `prior_starts` är 0.
- Saknad eller tom avdelning ger avslutskod 3 och ingen kupong. Galopp ger avslutskod 4.
- Enkelrad, Rad B och system skrivs som `avdelning:startnummer`, till exempel `1:3-2:4/7`.
- `betDistribution` delas alltid med 10 000. Saknad pool blir tomt värde och `market_share_missing=1`, inte en kopia av implied probability.
- Live-scoring använder samma modell som kalibrerats på sin egen holdout. Isotonic klipper inte längre råsannolikheter till 1,0. Rapporten visar rå och kalibrerad sannolikhet.
- En modell utan aktuella odds visas bredvid marknadsfavoriten. Misslyckad nyhetssökning är en varning. Beslut från regeln säger det uttryckligen.
- `--game-type` väljer V75, V85, V86, V64, V65, V5, V4, V3, GS75, DD eller LD. DD/LD använder kombinationsodds från `game.pools` som value.
