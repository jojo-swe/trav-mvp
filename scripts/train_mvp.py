#!/usr/bin/env python3
"""MVP: Gradient boosting win-probability for Swedish harness (V75/V85).

Obligatoriska faktorer:
  1) trainer_change  – tränarbyte vs senaste starter i stickprovet
  2) distance_form   – form betingad på distansklass (short/medium/long)
  3) market_*        – marknadspris (implicerad sannolikhet / poolandel)

Datakälla: data/atg_starters.csv (ATG racinginfo, alla avslutade svenska travlopp
i hämtningsfönstret). Bygg om med:
  python scripts/fetch_atg_sample.py --expand --from-date 2025-10-10 --to-date 2026-10-09 --game-id V85_2026-10-10_5_6
"""
from __future__ import annotations

from mvp_core import FEATURES, run_mvp


def main():
    result = run_mvp()
    m = result.metrics
    print("=== Trav MVP (HistGradientBoosting) ===")
    print(f"Data: {m['data_path']}")
    print(f"Starter totalt: {m['n_total']} | train: {m['n_train']} | test: {m['n_test']}")
    if m.get("prior_start_rate") is not None:
        print(
            f"Rader med tidigare start: {m.get('rows_with_prior')} "
            f"({m['prior_start_rate']:.1%}) | "
            f"distansform från starter: {m.get('distance_form_starts_rate', 0):.1%} | "
            f"tränarbyte: {m.get('trainer_change_rate', 0):.1%}"
        )
    print(
        f"Grundmodell tränad före {m['cut_date']}. Blandning skattad {m['cut_date']}–{m['eval_from']}, "
        f"mått på osedda lopp från {m['eval_from']} ({m['n_races']} lopp). Live tränas på allt t.o.m. {m['data_through']}."
    )
    print(f"Features ({len(FEATURES)}): {', '.join(FEATURES)}")
    print(f"Blandning: {m['blend']}  (a = modell, b = marknad, c = modell utan marknad)")
    print()
    print(f"Fel per lopp (−log p för vinnaren, lägre är bättre):")
    print(f"  modell+marknad {m['race_logloss_model']:.4f} | marknad {m['race_logloss_market']:.4f} | grundmodell {m['race_logloss_fundamental']:.4f}")
    print(f"Log-loss per start {m['log_loss']:.4f} | Brier {m['brier']:.4f} | AUC {m['roc_auc']:.4f} | ECE {m['calibration_ece']:.4f}")
    print(
        f"Vinnare som etta: modell {m['top1_model_count']}/{m['n_races']} = {m['top1_model']:.3f} | "
        f"marknad {m['top1_market_count']}/{m['n_races']} = {m['top1_market']:.3f} | "
        f"utan odds {m['top1_no_odds_count']}/{m['n_races']} = {m['top1_no_odds']:.3f}"
    )
    print()
    print("Modellens favorit per chansnivå (vinnare 1 kr, stängningsodds):")
    for row in result.backtest["spikes"]:
        if row["n"]:
            print(
                f"  {row['bucket']:>9}  {row['n']:>4} lopp  snitt chans {row['mean_p']:.1%}  "
                f"vann {row['hit_rate']:.1%}  avkastning {row['roi']:+.1%}"
            )
    print("Value-spel (chans × odds ≥ gräns):")
    for row in result.backtest["value"]:
        if row["n"]:
            print(f"  ≥{row['min_edge']:.2f}  {row['n']:>4} spel  vann {row['hit_rate']:.1%}  avkastning {row['roi']:+.1%}")
    print("Avkastningen bygger på stängningsodds i ofta små pooler. Räkna med lägre i verkligheten.")

    last_race = result.df_te["race_id"].iloc[-1]
    g = result.df_te[result.df_te["race_id"] == last_race].copy()
    g = g.sort_values("model_p", ascending=False)
    print()
    print(
        f"--- Exempel toppickar: {last_race} "
        f"({g['track_name'].iloc[0]}, {g['date'].iloc[0].date()}) ---"
    )
    cols = [
        "start_number",
        "horse_name",
        "trainer_change",
        "distance_form",
        "market_p",
        "model_p",
        "place",
        "final_odds",
    ]
    print(g[cols].head(5).to_string(index=False))
    print()
    print("Trav är brusigt. Målet är kalibrerade sannolikheter och value mot marknaden, inte att alltid hitta vinnaren.")


if __name__ == "__main__":
    main()
