# HANDOVER.md

Överlämning mellan agenter och sessioner. Läs innan du börjar, uppdatera innan du slutar.

## Aktuellt läge

*Senast uppdaterat 2026-11-06 av Grok (live-validering).*

Projekt: Personligt forskningsprojekt: historisk svensk travdata → vinstsannolikheter per häst, med fokus på **tränarbyte**, **distansbetingad form** och **marknadsprissättning**.

- Huvudbranch: `main` på `c9f6bd959d8156a686f40a604700b3a4614c5190` (2026-11-06, merge av PR #8). Den här leveransen är inte mergad dit.
- Arbetsbranch: `agent/grok/live-validering`, startad från den SHA:n med ren arbetskopia.
- Repot är privat (`private=true`). Kontrollerat före hämtning och före push.
- Historik omhämtad för 2025-11-06–2026-11-05. CSV: 81 306 rader, senaste datum 2026-11-05, 6 707 diskade i det nya fönstret. 5 659 äldre rader behölls.
- Inget spel, ingen inloggning på atg.se, ingen kuponginlämning och ingen deploy.

## Pågående arbete

| Agent/vem | Branch | Status | Beskrivning |
|-----------|--------|--------|-------------|
| Cursor | `cursor/privacy-guard-kit-98db` | branch utan PR, senaste commit 2026-11-01 | Add a privacy-guard kit that blocks personal data in git. |
| Cursor | `cursor/fix-live-tips-8aed` | branch utan PR, senaste commit 2026-11-01 | Document game types, the numbered coupon and the new exit codes. |
| Cursor | `cursor/expand-atg-history-0181` | branch utan PR, senaste commit 2026-10-07 | Add a year of Swedish trot starters for V85 scoring. |
| Cursor | `cursor/live-vgame-predict-03e9` | branch utan PR, senaste commit 2026-10-07 | Add a live V75/V85 fetch and suggested row. |
| Cursor | `cursor/add-trav-mvp-files-d3c5` | branch utan PR, senaste commit 2026-10-07 | Add a Streamlit GUI for Trav MVP results. |
| Grok | `agent/grok/live-validering` | PR #9 öppen, inte mergad | Ett års ATG-historik, omträning, analys, XML- och selektorkontroll. |
| Grok | `agent/grok/strip-ato-person-data` | PR #13, inte mergad | Tar bort owner, breeder och birth ur ATG-JSON i trädet. Ingen historikomskrivning. |

## Nästa steg

- Råarkivet fylls från nästa hämtning. Kör `fetch_atg_sample.py --update` regelbundet så att arkiv och historik växer.

- Användaren laddar själv upp en ATG-fil en gång på atg.se/spel/reducerat → lämna fil och bekräftar att den tas emot. Agenten har bara skrivit filerna lokalt under `data/live/` (gitignorerat) och inte laddat upp dem.
- Live-valideringen 2026-11-06 är körd på den här branchen. Prompten ligger kvar i `docs/agent-prompts/grok-live-validering.md`.
- `cursor/*`-brancherna: allt innehåll finns redan i `main` via tidigare squash-merge (PR #3–#5).
  De kan troligen raderas. Fråga användaren först.
- Fyll på "Bygga och testa" i AGENTS.md om något saknas eller är fel.

## Kända problem

- Nya fönstret 2025-11-06–2026-11-05 har diskade hästar (6 707) och ingen kopia av vinnaroddsen i `market_share_pool`. De 5 659 behållna raderna 2025-10-10–2025-11-05 är fortfarande odds-kopior och har noll diskade.
- 2026-01-06 gav noll svenska travresultat i kalendern. `failed_days.txt` var tom och hämtningen avslutades med exitkod 0. Det är inte en missad dag i loggen.
- Holdouten från 2026-09-23 (943 lopp) har sämre logloss än README före den här körningen (1,6865 mot marknadens 1,6926) och ingen value-rad med `p × odds` minst 1,05. Ingen utlovad vinst.
- ATG-filerna från analysen validerade mot fixtur-XSD och mot den nedladdade latest-XSD (identiska). De är inte uppladdade.
- Selektorer för tillägget fanns i renderad V85-sida 2026-11-07. Statisk HTML för samma adress innehöll dem inte (klientrenderad sida). Ingen klickning och ingen inloggning.
- Dagens första lopp på V-banan saknade vinnarodds i racinginfo vid analystillfället. Det är en kommande start, inte en inlämnad kupong.
- Docker-imagen är inte byggd (compose-filen är validerad).

## Senaste commits

- 2026-11-06 `c9f6bd9` Merge pull request #8 (handover och live-valideringsprompt) på `main`.
- 2026-11-04 `21a760a` Merge pull request #6 from jojo-swe/claude/improve-tips-service-uf9dfj
- 2026-11-04 `6a1baf1` Ignore the local Recall session log.
- 2026-11-04 `57753a8` Stop tracking the local Recall session log.
- 2026-11-04 `d544a2c` Support every trot bet type and reduced systems in the GUI and bots.
- 2026-11-04 `299a200` Fix review findings and add reduced systems.
- 2026-11-04 `556accb` Add GUI redesign, Telegram/Slack bots, deployment files and docs.
- 2026-11-04 `f6f025d` Fix data bugs, blend model with the market and export coupons to ATG.
- 2026-11-01 `fd43b93` Add a privacy-guard kit that blocks personal data in git. (#5)
- 2026-11-01 `ea53a6a` Merge pull request #4 from jojo-swe/cursor/fix-live-tips-8aed
- 2026-11-01 `279ae34` Document game types, the numbered coupon and the new exit codes.

## Logg

| Datum | Agent | Vad som gjordes |
|-------|-------|-----------------|
| 2026-11-04 | Claude (Cowork) | Lade till AGENTS.md, HANDOVER.md och CLAUDE.md; inventerade PR:er, brancher och commits. |
| 2026-11-04 | Claude (Claude Code) | PR #6: databuggar, Benter-blandning, spikar/value/system, reducering, alla spelformer, ATG-fil, tillägg, GUI, Telegram/Slack, driftsättning. |
| 2026-11-06 | Claude (Claude Code) | Kontrollerade brancher (inget kvar att merga), uppdaterade HANDOVER.md och lade till prompt för live-validering. |
| 2026-11-06 | Grok | Live-validering: pytest 62 passed, årshämtning exit 0, omträning, V85-analys och enskilt lopp, fem XML giltiga, selektorer sedda i renderad sida. PR #9, ingen merge. |
| 2026-11-12 | Claude (Claude Code) | Mergade PR #9 och #10 efter verifiering. Råarkiv i `data/raw/` och `--from-raw` (PR #11). |
| 2026-11-26 | Grok | Tog bort owner, breeder och födelseår ur sparade ATG-JSON-filer och ur kommande hämtningar. Ingen historikomskrivning. |
