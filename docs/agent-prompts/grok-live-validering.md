# Uppdrag: live-validering och ny historik (för Grok eller annan agent)

Kopiera allt under linjen till agenten. Agenten behöver en maskin med internet där
`www.atg.se` och `github.com` går att nå, Python 3.11+ och git med skrivrätt till
`jojo-swe/trav-mvp`.

---

Du arbetar i GitHub-repot `jojo-swe/trav-mvp`, ett privat analysverktyg för svenskt trav
(V75/V85 m.fl.). Koden är klar och mergad i `main`. Det som saknas är det som kräver
nätåtkomst till ATG, vilket förra agenten inte hade. Ditt jobb är att hämta ny historik,
träna om, köra en riktig omgång och rapportera vad som fungerar.

## Regler (gäller hela uppdraget)

1. Läs `AGENTS.md` och `HANDOVER.md` först och följ dem. Registrera dig under "Pågående arbete".
2. Arbeta på en egen branch: `agent/grok/live-validering`. Pusha aldrig direkt till `main`,
   kör aldrig `push --force`, `reset --hard` eller radera brancher utan att fråga användaren.
3. **Lägg aldrig spel.** Logga aldrig in på atg.se, fyll aldrig i betalning och lämna aldrig in
   en kupong. ATG förbjuder robotspel. Uppladdningen av ATG-filen gör användaren själv.
4. Inga privata uppgifter i commits, PR-text eller loggar (se `AGENTS.md`). Inga nycklar i filer.
5. Respektera ATG: koden väntar minst 0,4 s mellan anrop. Ändra inte det och kör inte parallellt.
6. Hitta inte på resultat. Går något inte, skriv exakt vad som misslyckades och felmeddelandet.

## Steg

### 1. Förbered
```bash
git clone https://github.com/jojo-swe/trav-mvp && cd trav-mvp
git checkout -b agent/grok/live-validering
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt pytest
python -m pytest -q            # ska ge 62 passed
curl -s -o /dev/null -w '%{http_code}\n' https://www.atg.se/services/racinginfo/v1/api/calendar/day/$(date +%F)
```
Svarar ATG inte med 200: stoppa och rapportera det.

### 2. Hämta om historiken (tar flera timmar)
Parsern behåller nu galopperade/diskade hästar, som saknas i den incheckade
`data/atg_starters.csv`. Hämta ett år på nytt i en separat checkpoint så att gamla
`done_races.txt` inte hoppar över loppen:
```bash
mv data/history data/history_old 2>/dev/null || true
python scripts/fetch_atg_sample.py --expand --lookback-days 365
```
Avbryts den: kör samma kommando igen, den fortsätter. Kontrollera sedan:
```bash
python - <<'PY'
import pandas as pd
df = pd.read_csv("data/atg_starters.csv", low_memory=False)
print(len(df), df.date.min(), df.date.max())
print("diskade:", int(df.get("disqualified", pd.Series(dtype=float)).fillna(0).sum()))
print("pool == odds-kopia:", (abs(df.market_share_pool - df.market_implied_prob) < 1e-6).mean())
PY
```
Förväntat: senaste datum = igår, `diskade` > 0, och andelen "pool == odds-kopia" klart under 1,0.
Rader äldre än det nya fönstret behålls från den gamla filen och kan fortfarande vara kopior.

### 3. Träna om och jämför
```bash
python scripts/train_mvp.py | tee /tmp/train_ny.txt
```
Jämför med siffrorna i README ("Hur bra är modellen?"): fel per lopp modell mot marknad, vinnaren
som etta, spik-tabellen och value-avkastningen. Avkastningen bör sjunka nu när diskade hästar finns
med. Det är väntat och ärligare.

### 4. Kör en riktig omgång
```bash
python scripts/predict_live.py --budget 100 --reduce
python scripts/predict_race.py            # nästa lopp på dagens V-bana, alla spelformer
python scripts/fetch_atg_sample.py --update   # ska säga att historiken redan är uppdaterad
```
Kontrollera:
- `data/live/suggested_rows.txt` har spikar, system inom budget och ett reducerat system.
- Inga varningar om "Ingen marknad" i avdelningar som har odds på atg.se.
- Varje XML-fil i `data/live/` validerar:
  `xmllint --noout --schema tests/fixtures/atg_filebetting_latest.xsd data/live/*.xml`
  (installera `libxml2-utils` vid behov). Ladda också ner den senaste schemaversionen från
  https://static-content.prod.c1.atg.cloud/filebet-schema/latest/atg_filebetting.xsd och validera
  mot den. Skiljer den sig från fixturen: uppdatera fixturen och kör testerna igen.

### 5. Kontrollera tilläggets selektorer (utan att logga in)
Öppna en V85- eller V75-sida på atg.se i en headless-webbläsare (t.ex. Playwright) och rapportera
om dessa finns: `button[data-test-id="select-horse-button--startlist"][data-start-number]`,
`[data-race-id]` runt startlistan, `button[data-test-id="race-menu-leg"]`, samt attributen
`data-test-selected` och `data-test-scratched`. Klicka ingenting. Har ATG bytt namn: uppdatera
`browser-extension/content.js`, `tests/fixtures/mock_atg_startlist.html`, och kör
`node tests/test_extension.js`.

### 6. Leverera
- Committa den nya `data/atg_starters.csv` (inte `data/history/`, `data/live/` eller
  `data/model_cache/`, som är gitignorerade) och eventuella kod- eller fixturändringar.
- Uppdatera siffrorna i README under "Hur bra är modellen?" med de nya resultaten från steg 3.
- Uppdatera `HANDOVER.md` (läge, nästa steg, kända problem, rad i loggen).
- `python -m pytest -q` och `node tests/test_extension.js` ska passera innan push.
- Öppna en PR mot `main` med en rapport: vad som körts, nya mått mot gamla, vad som inte fungerade.
  Merga inte själv.

## Till användaren när du är klar
Skriv en kort sammanfattning: om historiken är uppdaterad (datum, antal starter, antal diskade),
nya mått, om omgången gick att köra, var ATG-filen ligger, och påminn om att användaren själv ska
ladda upp filen en gång på atg.se/spel/reducerat → lämna fil och kontrollera att den tas emot.

Fråga användaren innan du rör de gamla `cursor/*`-brancherna. Deras innehåll finns redan i `main`
via tidigare squash-merge, och de kan troligen raderas.
