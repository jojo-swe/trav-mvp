# HANDOVER.md

Överlämning mellan agenter och sessioner. Läs innan du börjar, uppdatera innan du slutar.

## Aktuellt läge

*Senast uppdaterat 2026-11-06 av Claude (Claude Code).*

Projekt: Personligt forskningsprojekt: historisk svensk travdata → vinstsannolikheter per häst, med fokus på **tränarbyte**, **distansbetingad form** och **marknadsprissättning**.

- Huvudbranch: `main`
- Senaste commit på `main`: 2026-11-04 `3327801` Merge pull request #7 from jojo-swe/chore/agents-handover
- Öppna PR:er: 0
- Andra brancher på remote: 6

## Pågående arbete

| Agent/vem | Branch | Status | Beskrivning |
|-----------|--------|--------|-------------|
| Cursor | `cursor/privacy-guard-kit-98db` | branch utan PR, senaste commit 2026-11-01 | Add a privacy-guard kit that blocks personal data in git. |
| Cursor | `cursor/fix-live-tips-8aed` | branch utan PR, senaste commit 2026-11-01 | Document game types, the numbered coupon and the new exit codes. |
| Cursor | `cursor/expand-atg-history-0181` | branch utan PR, senaste commit 2026-10-07 | Add a year of Swedish trot starters for V85 scoring. |
| Cursor | `cursor/live-vgame-predict-03e9` | branch utan PR, senaste commit 2026-10-07 | Add a live V75/V85 fetch and suggested row. |
| Cursor | `cursor/add-trav-mvp-files-d3c5` | branch utan PR, senaste commit 2026-10-07 | Add a Streamlit GUI for Trav MVP results. |

## Nästa steg

- **Live-validering med nätåtkomst till ATG.** Färdig prompt: `docs/agent-prompts/grok-live-validering.md`.
  Hämta om ett års historik (diskade hästar saknas i nuvarande CSV), träna om, kör en riktig omgång,
  validera ATG-filerna mot senaste XSD och kontrollera tilläggets selektorer på atg.se.
- Användaren laddar själv upp en ATG-fil en gång på atg.se/spel/reducerat → lämna fil och bekräftar att den tas emot.
- `cursor/*`-brancherna: allt innehåll finns redan i `main` via tidigare squash-merge (PR #3–#5).
  De kan troligen raderas. Fråga användaren först.
- Fyll på "Bygga och testa" i AGENTS.md om något saknas eller är fel.

## Kända problem

- `data/atg_starters.csv` (t.o.m. 2026-10-07) saknar galopperade/diskade hästar och har en kopia av
  vinnaroddsen i `market_share_pool`. Koden kompenserar, men backtesten blir för optimistisk tills
  historiken hämtas om.
- ATG:s API, uppladdning av ATG-filen och tilläggets selektorer är inte provade mot riktiga atg.se.
  Molnsandlådan som byggde PR #6 nådde inte ATG.
- Docker-imagen är inte byggd (compose-filen är validerad).

## Senaste commits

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
