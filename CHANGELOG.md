# Changelog

## Opublicerat

- Hästar utan ATG-`horse.id` behålls. Fallback-id är `noid:{start-id}` (annars namn och startnummer) och `prior_starts` är 0.
- Saknad eller tom avdelning ger avslutskod 3 och ingen kupong. Galopp ger avslutskod 4.
- Enkelrad, Rad B och system skrivs som `avdelning:startnummer`, till exempel `1:3-2:4/7`.
- `betDistribution` delas alltid med 10 000. Saknad pool blir tomt värde och `market_share_missing=1`, inte en kopia av implied probability.
- Live-scoring använder samma modell som kalibrerats på sin egen holdout. Isotonic klipper inte längre råsannolikheter till 1,0. Rapporten visar rå och kalibrerad sannolikhet.
- En modell utan aktuella odds visas bredvid marknadsfavoriten. Misslyckad nyhetssökning är en varning. Beslut från regeln säger det uttryckligen.
- `--game-type` väljer V75, V85, V86, V64, V65, V5, V4, V3, GS75, DD eller LD. DD/LD använder kombinationsodds från `game.pools` som value.
