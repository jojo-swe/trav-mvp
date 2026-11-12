# AGENTS.md

## Privacy / Integritet

Inga privata uppgifter får committas, och de får inte stå i PR-text (titel, beskrivning eller kommentar). Det gäller:

- personlig e-post — använd GitHubs noreply-adress i stället
- telefonnummer
- postadresser och hemadresser
- namn på privatpersoner
- interna IP-adresser
- Tailscale-värdnamn
- användarnamn i sökvägar
- nycklar och tokens
- innehåll i `.env`

Kör `pre-commit install` lokalt så att gitleaks granskar staged ändringar mot `.gitleaks.toml` före varje commit.

Agenter som hittar privata uppgifter maskerar dem med platshållare och skriver aldrig ut själva värdet i en commit, en pull request eller en logg. Använd till exempel `<email>`, `<user>`, `192.168.x.y`, `10.x.y.z`, `100.64.0.x` och `<host>.ts.net`.

---

<!-- agents-handover:rules -->
## Gemensamma agentregler (multi-agent)
Gemensamma regler för alla AI-agenter (Claude Code, Codex, molnagenter m.fl.) som arbetar i det här repot.
Flera agenter kan jobba här parallellt – utgå alltid från att någon annan kan ha pågående arbete.

### Innan du börjar

1. **Läs `HANDOVER.md`** – aktuellt läge, pågående arbete, nästa steg och kända problem.
2. **Kolla läget i git:**
   ```sh
   git status
   git fetch --all --prune
   git branch -a
   gh pr list --state open
   ```
3. **Gör inte om något som redan pågår.** Finns det en öppen PR, en aktiv branch eller en rad under
   "Pågående arbete" i `HANDOVER.md` som rör samma sak – bygg vidare på den eller fråga användaren.
4. Har arbetskatalogen ocommittade ändringar som inte är dina: rör dem inte. Använd en egen
   `git worktree` eller fråga användaren.

### Under arbetet

- **En branch per uppgift**, namnformat: `agent/<verktyg>/<kort-beskrivning>`
  (t.ex. `agent/claude/fix-login-timeout`, `agent/codex/add-csv-export`).
- Registrera ditt arbete under "Pågående arbete" i `HANDOVER.md` tidigt (agent, branch, status).
- **Committa ofta** med tydliga meddelanden.
- **Fråga alltid användaren innan destruktiva git-kommandon:** `push --force`, `reset --hard`,
  `clean -fd`, radera brancher (lokalt eller remote), `rebase` av delade brancher, `checkout -- .`.

### Innan sessionen avslutas

- **Inget arbete får lämnas ocommittat.** Committa (vid behov som WIP) och **pusha alltid** din branch.
- **Uppdatera `HANDOVER.md`:** aktuellt läge, pågående arbete, nästa steg, kända problem och en ny rad
  i loggen (datum, agent, vad som gjordes).
- Om repot saknar `AGENTS.md` eller `HANDOVER.md`: skapa dem från mallen
  (https://github.com/jojo-swe/repo-template) innan du börjar.

### Repo-specifikt (autodetekterat 2026-11-04)

#### Bygga och testa

- Installera: `python -m venv .venv` och `pip install -r requirements.txt`
- Test: `pytest`
- Docker: `docker compose up`
- CI: GitHub Actions (`predict.yml`, `privacy-guard.yml`, `tests.yml`)

#### Struktur

- `.github/` (3 filer)
- `.streamlit/` (1 filer)
- `browser-extension/` (11 filer)
- `data/` (7 filer)
- `deploy/` (3 filer)
- `docs/` (1 filer)
- `scripts/` (15 filer)
- `tests/` (12 filer)
- Filer i roten: `.dockerignore`, `.env.example`, `.gitignore`, `.gitleaks.toml`, `.pre-commit-config.yaml`, `AGENTS.md`, `CHANGELOG.md`, `docker-compose.yml`, `Dockerfile`, `README.md`, `requirements.txt`

#### Övrigt

<!-- Konventioner, miljövariabler, deploy, saker agenter ska undvika. -->

- **Repot ska vara privat.** Gör det aldrig publikt, och ändra inte synlighet, forkar eller
  åtkomst utan att användaren uttryckligen ber om det. Kontrollera innan du pushar data, t.ex.
  med `gh repo view --json visibility` eller GitHub-API:t (`"private": true`). Är repot publikt:
  stoppa, pusha inget och säg till användaren.
- Lägg inte upp repots innehåll, data eller ATG-filer någon annanstans (gist, pastebin, publika
  artefakter, chattar med externa tjänster). Länka bara till repot.
- Lägg aldrig spel, logga aldrig in på atg.se och lämna aldrig in kuponger. ATG förbjuder robotspel.
  Agenter tar bara fram förslag och filer, och användaren lämnar in själv.
- **Välj billigaste modell som räcker** för underagenter och delsteg. Sök i kod, läs loggar och kolla
  CI med den minsta modellen (t.ex. Haiku), eller utan underagent. Kodgranskning och tester med en
  mellanmodell (t.ex. Sonnet). Använd de dyraste modellerna (t.ex. Opus/Fable) bara för planering
  eller svåra buggar, och säg till användaren först.
