#!/usr/bin/env python3
"""Delad kärna för Trav MVP — samma modell som train_mvp.py."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import (
    accuracy_score,
    brier_score_loss,
    log_loss,
    roc_auc_score,
)

# Halveringstid för recency-vikt vid träning: en start för ~RECENCY_HALF_LIFE_DAYS
# dagar sedan referenspunkten väger hälften av en start på referenspunkten.
# Vald som en rimlig kompromiss för trav (säsonger, form, stall-ombyten) utan
# att vara ett eget forskningsprojekt — lätt att justera om kalibreringshistoriken
# (se calibration_history.jsonl) visar att modellen glömmer för snabbt/långsamt.
RECENCY_HALF_LIFE_DAYS = 180.0

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "atg_starters.csv"

# Grundmodellen ser bara fakta om häst, kusk, tränare och lopp. Aktuella odds
# och poolandelar kommer in först i Benter-blandningen nedan, så modellen
# inte lär sig kopiera marknaden.
#
# market_share_pool ingår inte längre. I den incheckade historiken är den en
# kopia av vinnaroddsen, men live är den V-spelets streckprocent. Samma
# kolumnnamn betydde alltså olika saker vid träning och vid tips.
FEATURES = [
    "trainer_change",
    "distance_form",
    "post_position",
    "post_position_share",
    "field_size",
    "distance",
    "life_win_pct",
    "life_place_pct",
    "life_starts",
    "recent_form",
    "recent_win_rate",
    "recent_unplaced_rate",
    "days_since_last",
    "starts_last_90d",
    "avg_odds_last5",
    "trainer_win_pct_ytd",
    "driver_win_pct_ytd",
    "horse_age",
    "shoe_changed",
    "sulky_changed",
    "driver_change",
    "track_condition_code",
    "auto_start",
    "sex_mare",
    "sex_stallion",
    "sex_gelding",
]

# Bakåtkompatibla namn. Grundmodellen har inga aktuella odds alls.
CURRENT_ODDS_FEATURES = ("market_implied_prob", "market_share_pool", "market_share_missing")
NO_CURRENT_ODDS_FEATURES = list(FEATURES)

# Andel startande i ett lopp som måste ha vinnarodds för att oddsen ska
# användas som marknad. Annars används V-spelets poolandel, och saknas
# den också används bara grundmodellen.
MARKET_COVERAGE_MIN = 0.8

# Fast = hårt underlag, Heavy/Soft = tungt. Siffran är en grov ordinal skala
# (lägre = snabbare bana) så trädmodellen får ett meningsfullt numeriskt
# samband snarare än en godtycklig kategorikod. Okänt värde -> median vid
# fit-time (samma fallback som övriga features), INTE en ny kategori, så
# kodningen är identisk mellan träning och live-scoring.
TRACK_CONDITION_CODE = {
    "fast": 0,
    "firm": 0,
    "good": 1,
    "normal": 1,
    "light": 1,
    "yielding": 2,
    "soft": 2,
    "dead": 2,
    "winter": 2,
    "heavy": 3,
    "muddy": 3,
    "slow": 3,
}

_BOOL_TRUE = {"true", "1", "1.0", "yes", "ja"}
_BOOL_FALSE = {"false", "0", "0.0", "no", "nej"}


def _coerce_bool(series: pd.Series) -> pd.Series:
    """CSV skriver Python-bools som strängarna "True"/"False".

    pd.to_numeric(..., errors="coerce") gör NaN av dem (bugg som gjorde att
    shoe_changed/sulky_changed i praktiken alltid blev 0 tidigare). Mappa
    explicit till 1/0 innan vi faller tillbaka på to_numeric för riktiga
    bool-/numeriska värden.
    """

    def _one(value):
        if isinstance(value, bool):
            return 1.0 if value else 0.0
        if pd.isna(value):
            return np.nan
        text = str(value).strip().lower()
        if text in _BOOL_TRUE:
            return 1.0
        if text in _BOOL_FALSE:
            return 0.0
        try:
            return float(value)
        except (TypeError, ValueError):
            return np.nan

    return series.map(_one)




# ---------------------------------------------------------------------------
# Datainläsning och features
# ---------------------------------------------------------------------------


def load_starters(path: Path | None = None, refresh_history: bool = True) -> pd.DataFrame:
    """Läs tränings-CSV:n och räkna om historikfeatures med dagens kod.

    CSV:n byggdes med en äldre apply_history som hoppade över oplacerade
    starter. Omräkningen gör att träning och live använder exakt samma
    formberäkning, oavsett när CSV:n skrevs.
    """
    data_path = Path(path) if path else DATA
    df = pd.read_csv(data_path, low_memory=False)
    if refresh_history and {"horse_id", "race_id", "date"} <= set(df.columns):
        from fetch_atg_sample import apply_history  # samma kod som live

        rows = df.to_dict("records")
        apply_history(rows)
        df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"])
    return df.sort_values(["date", "race_id", "start_number"]).reset_index(drop=True)


def new_classifier() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        max_depth=4,
        learning_rate=0.06,
        max_iter=250,
        l2_regularization=0.5,
        min_samples_leaf=60,
        random_state=42,
    )


def _derive_engineered_columns(work: pd.DataFrame) -> pd.DataFrame:
    """Härled kolumner som inte finns rakt av i CSV:n, deterministiskt och
    identiskt vid träning och live-scoring (inga per-batch kategorikoder)."""
    if "post_position" in work.columns and "field_size" in work.columns:
        pos = pd.to_numeric(work["post_position"], errors="coerce")
        size = pd.to_numeric(work["field_size"], errors="coerce").replace(0, np.nan)
        work["post_position_share"] = pos / size
    else:
        work["post_position_share"] = np.nan

    for col in ("shoe_changed", "sulky_changed"):
        if col in work.columns:
            work[col] = _coerce_bool(work[col])
        else:
            work[col] = np.nan

    if "driver_change" not in work.columns:
        work["driver_change"] = np.nan

    if "track_condition" in work.columns:
        work["track_condition_code"] = (
            work["track_condition"].astype(str).str.strip().str.lower().map(TRACK_CONDITION_CODE)
        )
    else:
        work["track_condition_code"] = np.nan

    if "start_method" in work.columns:
        method = work["start_method"].astype(str).str.strip().str.lower()
        work["auto_start"] = np.where(
            method == "auto", 1.0, np.where(method == "volte", 0.0, np.nan)
        )
    else:
        work["auto_start"] = np.nan

    if "horse_sex" in work.columns:
        sex = work["horse_sex"].astype(str).str.strip().str.lower()
        work["sex_mare"] = (sex == "mare").astype(float)
        work["sex_stallion"] = (sex == "stallion").astype(float)
        work["sex_gelding"] = (sex == "gelding").astype(float)
        unknown = ~sex.isin({"mare", "stallion", "gelding"})
        for col in ("sex_mare", "sex_stallion", "sex_gelding"):
            work.loc[unknown, col] = np.nan
    else:
        work["sex_mare"] = np.nan
        work["sex_stallion"] = np.nan
        work["sex_gelding"] = np.nan
    return work


def feature_matrix(
    df: pd.DataFrame, medians: pd.Series | None = None
) -> tuple[pd.DataFrame, pd.Series]:
    work = df.copy()
    work = _derive_engineered_columns(work)
    for c in FEATURES:
        if c not in work.columns:
            work[c] = np.nan
        work[c] = pd.to_numeric(work[c], errors="coerce")
    if medians is None:
        medians = work[FEATURES].median(numeric_only=True)
    # HistGradientBoosting hanterar NaN själv. Medianer sparas bara för att
    # live-rader utan kolumnen ska få samma värde som vid träning.
    X = work[FEATURES].copy()
    for c in FEATURES:
        if X[c].isna().all() and c in medians.index:
            X[c] = medians[c]
    return X, medians


def recency_weights(
    dates: pd.Series, reference_date, half_life_days: float = RECENCY_HALF_LIFE_DAYS
) -> np.ndarray:
    """Exponentiellt avtagande träningsvikt: nyare starter väger mer."""
    ref = pd.Timestamp(reference_date)
    days_before = (ref - pd.to_datetime(dates)).dt.days.clip(lower=0).astype(float)
    weights = 0.5 ** (days_before / max(half_life_days, 1e-6))
    return weights.clip(lower=1e-3).to_numpy()


def calibration_curve_ece(
    proba: np.ndarray, y: pd.Series, n_bins: int = 10
) -> tuple[list[dict[str, Any]], float]:
    """Binned reliability-kurva + Expected Calibration Error (kvantilbins)."""
    frame = pd.DataFrame({"p": np.asarray(proba, dtype=float), "y": pd.Series(y).astype(int).to_numpy()})
    if frame.empty:
        return [], 0.0
    try:
        frame["bin"] = pd.qcut(frame["p"], q=min(n_bins, frame["p"].nunique()), duplicates="drop")
    except ValueError:
        frame["bin"] = 0
    curve = []
    ece = 0.0
    n_total = len(frame)
    for _, group in frame.groupby("bin", observed=True):
        mean_pred = float(group["p"].mean())
        mean_actual = float(group["y"].mean())
        n = len(group)
        curve.append({"n": n, "mean_predicted": mean_pred, "mean_actual": mean_actual})
        ece += (n / n_total) * abs(mean_pred - mean_actual)
    curve.sort(key=lambda row: row["mean_predicted"])
    return curve, float(ece)


def prepare_xy(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    X, _medians = feature_matrix(df)
    y = df["won"].astype(int)
    return X, y


def time_split(df: pd.DataFrame) -> tuple[pd.Series, pd.Series, Any]:
    cut = int(len(df) * 0.75)
    cut_date = df.iloc[cut]["date"]
    train_mask = df["date"] < cut_date
    test_mask = df["date"] >= cut_date
    if train_mask.sum() < 50 or test_mask.sum() < 20:
        train_mask = df.index < cut
        test_mask = df.index >= cut
    return train_mask, test_mask, cut_date


# ---------------------------------------------------------------------------
# Marknad och Benter-blandning
# ---------------------------------------------------------------------------


@dataclass
class Blend:
    """Villkorad logit per lopp (Benter 1994).

    Med marknad:  p_i ∝ exp(a·logit(grund_i) + b·log(marknad_i))
    Utan marknad: p_i ∝ exp(c·logit(grund_i))

    Sannolikheterna summerar alltid till 1 inom loppet. a, b och c skattas
    på lopp modellen inte tränats på.
    """

    a: float = 0.2
    b: float = 0.85
    c: float = 1.0

    def as_dict(self) -> dict[str, float]:
        return {"a": float(self.a), "b": float(self.b), "c": float(self.c)}


def _logit(p) -> np.ndarray:
    arr = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    return np.log(arr / (1 - arr))


def _race_codes(race_ids) -> tuple[np.ndarray, int]:
    codes, uniques = pd.factorize(pd.Series(race_ids).astype(str), sort=False)
    return codes.astype(int), len(uniques)


def softmax_by_race(z, codes: np.ndarray, n_groups: int) -> np.ndarray:
    z = np.asarray(z, dtype=float)
    zmax = np.full(n_groups, -np.inf)
    np.maximum.at(zmax, codes, z)
    e = np.exp(z - zmax[codes])
    total = np.zeros(n_groups)
    np.add.at(total, codes, e)
    return e / total[codes]


def market_probabilities(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Normaliserad marknadssannolikhet per start och dess källa.

    Källa per lopp: "odds" om minst MARKET_COVERAGE_MIN av startarna har
    vinnarodds, annars "pool" (V-spelets poolandel) om den täcker loppet,
    annars "none". Saknade värden i ett täckt lopp får halva loppets lägsta
    värde innan normalisering.
    """
    n = len(df)
    market = np.full(n, np.nan)
    source = np.array(["none"] * n, dtype=object)
    if n == 0:
        return market, source
    odds = pd.to_numeric(df.get("market_implied_prob", pd.Series(np.nan, index=df.index)), errors="coerce")
    pool = pd.to_numeric(df.get("market_share_pool", pd.Series(np.nan, index=df.index)), errors="coerce")
    race = df["race_id"].astype(str).to_numpy()
    positions = pd.Series(np.arange(n)).groupby(race).indices
    for _, idx in positions.items():
        idx = np.asarray(idx)
        for name, values in (("odds", odds.to_numpy()), ("pool", pool.to_numpy())):
            vals = values[idx].astype(float)
            ok = np.isfinite(vals) & (vals > 0)
            if ok.mean() >= MARKET_COVERAGE_MIN and vals[ok].sum() > 0:
                filled = np.where(ok, vals, vals[ok].min() * 0.5)
                market[idx] = filled / filled.sum()
                source[idx] = name
                break
    return market, source


def blend_probabilities(raw, market, codes: np.ndarray, n_groups: int, blend: Blend) -> np.ndarray:
    raw_logit = _logit(raw)
    market = np.asarray(market, dtype=float)
    has_market = np.isfinite(market) & (market > 0)
    z = np.where(
        has_market,
        blend.a * raw_logit + blend.b * np.log(np.where(has_market, market, 1.0)),
        blend.c * raw_logit,
    )
    return softmax_by_race(z, codes, n_groups)


def _race_nll(p: np.ndarray, won: np.ndarray, codes: np.ndarray) -> float:
    """Medel av -log p(vinnaren) per lopp med minst en vinnare."""
    winners = won == 1
    if not winners.any():
        return float("nan")
    n_races = len(np.unique(codes[winners]))
    return float(-np.log(np.clip(p[winners], 1e-9, 1.0)).sum() / n_races)


def fit_blend(raw, market, race_ids, won) -> Blend:
    """Skatta a, b (lopp med marknad) och c (grundmodellen ensam)."""
    from scipy.optimize import minimize

    raw = np.asarray(raw, dtype=float)
    market = np.asarray(market, dtype=float)
    won = np.asarray(won, dtype=int)
    codes, n_groups = _race_codes(race_ids)
    blend = Blend()

    def nll_ab(theta):
        trial = Blend(a=theta[0], b=theta[1], c=blend.c)
        return _race_nll(blend_probabilities(raw, market, codes, n_groups, trial), won, codes)

    def nll_c(theta):
        trial = Blend(a=0.0, b=0.0, c=theta[0])
        p = blend_probabilities(raw, np.full(len(raw), np.nan), codes, n_groups, trial)
        return _race_nll(p, won, codes)

    has_market = np.isfinite(market) & (market > 0)
    if has_market.any() and won.sum() > 10:
        res = minimize(nll_ab, [0.3, 0.8], method="Nelder-Mead", options={"xatol": 1e-4, "fatol": 1e-6})
        if res.success or np.isfinite(res.fun):
            blend.a, blend.b = float(res.x[0]), float(res.x[1])
    if won.sum() > 10:
        res = minimize(nll_c, [1.0], method="Nelder-Mead", options={"xatol": 1e-4, "fatol": 1e-6})
        if np.isfinite(res.fun):
            blend.c = float(res.x[0])
    return blend


def evaluate_races(p, won, race_ids) -> dict[str, float]:
    codes, _ = _race_codes(race_ids)
    p = np.asarray(p, dtype=float)
    won = np.asarray(won, dtype=int)
    frame = pd.DataFrame({"c": codes, "p": p, "w": won})
    top = frame.loc[frame.groupby("c")["p"].idxmax()]
    return {
        "race_logloss": _race_nll(p, won, codes),
        "top1": float(top["w"].mean()) if len(top) else float("nan"),
        "top1_count": int(top["w"].sum()),
        "n_races": int(len(top)),
    }


# ---------------------------------------------------------------------------
# Modellobjekt, träning och utvärdering
# ---------------------------------------------------------------------------


@dataclass
class FittedMvp:
    """Grundmodell + blandningsparametrar. Samma objekt scorar live."""

    clf: HistGradientBoostingClassifier
    medians: pd.Series
    n_rows: int
    calibrator: IsotonicRegression | None = None
    columns: tuple[str, ...] = tuple(FEATURES)
    blend: Blend = field(default_factory=Blend)
    trained_through: str | None = None


@dataclass
class MvpResult:
    df: pd.DataFrame
    df_te: pd.DataFrame
    proba: np.ndarray
    yte: pd.Series
    cut_date: Any
    n_train: int
    n_test: int
    metrics: dict[str, Any] = field(default_factory=dict)
    feature_importance: pd.DataFrame = field(default_factory=pd.DataFrame)
    race_picks: pd.DataFrame = field(default_factory=pd.DataFrame)
    calibration_curve: list[dict[str, Any]] = field(default_factory=list)
    calibrator: IsotonicRegression | None = None
    fitted: FittedMvp | None = None
    fitted_no_odds: FittedMvp | None = None
    backtest: dict[str, Any] = field(default_factory=dict)


def apply_calibrator(calibrator: IsotonicRegression | None, raw) -> np.ndarray:
    """Kalibrera råa sannolikheter utan att klippa dem till 1 (äldre väg)."""
    raw_arr = np.asarray(raw, dtype=float)
    if calibrator is None or raw_arr.size == 0:
        return raw_arr.copy()
    calibrated = np.asarray(calibrator.predict(raw_arr), dtype=float)
    out = np.where(np.isnan(calibrated), raw_arr, calibrated)
    saturated = out >= 1.0 - 1e-12
    out = np.where(saturated & (raw_arr < 1.0), raw_arr, out)
    return out


def _fit_classifier(X: pd.DataFrame, y: pd.Series, dates: pd.Series, reference_date):
    clf = new_classifier()
    clf.fit(X[FEATURES], y.astype(int), sample_weight=recency_weights(dates, reference_date))
    return clf


def fit_full(df: pd.DataFrame, blend: Blend | None = None, calibrator=None) -> FittedMvp:
    """Träna grundmodellen på alla rader med känt utfall. Används live."""
    trainable = df.dropna(subset=["won"]).copy()
    trainable["won"] = trainable["won"].astype(int)
    X, medians = feature_matrix(trainable)
    reference_date = trainable["date"].max()
    clf = _fit_classifier(X, trainable["won"], trainable["date"], reference_date)
    return FittedMvp(
        clf=clf,
        medians=medians,
        n_rows=int(len(trainable)),
        calibrator=calibrator,
        blend=blend or Blend(),
        trained_through=str(pd.Timestamp(reference_date).date()),
    )


def _bet_summary(frame: pd.DataFrame) -> dict[str, Any]:
    n = int(len(frame))
    if n == 0:
        return {"n": 0, "hits": 0, "hit_rate": None, "mean_p": None, "mean_odds": None, "roi": None}
    odds = pd.to_numeric(frame["final_odds"], errors="coerce").fillna(0.0)
    won = frame["won"].astype(int)
    return {
        "n": n,
        "hits": int(won.sum()),
        "hit_rate": float(won.mean()),
        "mean_p": float(frame["p"].mean()),
        "mean_odds": float(odds.mean()),
        "roi": float((won * odds).sum() / n - 1.0),
    }


def backtest_holdout(frame: pd.DataFrame) -> dict[str, Any]:
    """Spikar och value-spel på osedda lopp (vinnare, 1 kr, stängningsodds).

    frame: en rad per start med p (blandad sannolikhet), won, final_odds, race_id.
    Stängningsodds är samma odds som blandningen ser, så utfallet är en
    övre gräns för vad tidiga odds hade gett.
    """
    work = frame.copy()
    order = work.sort_values(["race_id", "p"], ascending=[True, False])
    top = order.groupby("race_id").head(1)
    second = order.groupby("race_id").nth(1)[["race_id", "p"]].rename(columns={"p": "p2"})
    top = top.merge(second, on="race_id", how="left")
    spikes = []
    for low, high in ((0.3, 0.4), (0.4, 0.5), (0.5, 0.6), (0.6, 1.01)):
        bucket = top[(top["p"] >= low) & (top["p"] < high)]
        spikes.append({"bucket": f"{low:.0%}–{min(high, 1.0):.0%}", **_bet_summary(bucket)})
    odds = pd.to_numeric(work["final_odds"], errors="coerce")
    work["edge"] = work["p"] * odds
    value = []
    for threshold in (1.05, 1.15, 1.3):
        value.append({"min_edge": threshold, **_bet_summary(work[work["edge"] >= threshold])})
    low_odds = work[(odds <= 4.0) & (work["edge"] >= 1.05)]
    return {
        "spikes": spikes,
        "value": value,
        "low_odds_value": _bet_summary(low_odds),
        "all_favourites": _bet_summary(top),
    }


def run_mvp(path: Path | None = None) -> MvpResult:
    """Träna, utvärdera ärligt och bygg live-modellen.

    1. Grundmodellen tränas på tiden före cut_date.
    2. Holdouten delas i två tidshalvor. Blandningen skattas på första
       halvan och alla mått räknas på andra halvan (helt osedd).
    3. Live: blandningen skattas om på hela holdouten och grundmodellen
       tränas om på all historik.
    """
    data_path = Path(path) if path else DATA
    df = load_starters(data_path)
    y = df["won"].astype(int)
    train_mask, test_mask, cut_date = time_split(df)
    X, _medians = feature_matrix(df)
    clf = _fit_classifier(X.loc[train_mask], y.loc[train_mask], df.loc[train_mask, "date"], cut_date)

    df_te = df[test_mask].copy()
    raw_te = clf.predict_proba(X.loc[test_mask, FEATURES])[:, 1]
    market_te, source_te = market_probabilities(df_te)
    won_te = df_te["won"].astype(int).to_numpy()
    race_te = df_te["race_id"].astype(str).to_numpy()

    dates = df_te["date"]
    mid = dates.sort_values().iloc[len(dates) // 2]
    first = (dates < mid).to_numpy()
    if first.sum() < 20 or (~first).sum() < 20:
        first = np.arange(len(df_te)) < len(df_te) // 2
    second = ~first

    blend_eval = fit_blend(raw_te[first], market_te[first], race_te[first], won_te[first])
    codes_b, n_b = _race_codes(race_te[second])
    p_blend_b = blend_probabilities(raw_te[second], market_te[second], codes_b, n_b, blend_eval)
    p_fund_b = blend_probabilities(
        raw_te[second], np.full(second.sum(), np.nan), codes_b, n_b, blend_eval
    )
    mk_b = np.where(np.isfinite(market_te[second]), market_te[second], 0.0)
    won_b = won_te[second]
    eval_model = evaluate_races(p_blend_b, won_b, race_te[second])
    eval_market = evaluate_races(mk_b, won_b, race_te[second])
    eval_fund = evaluate_races(p_fund_b, won_b, race_te[second])

    blend_live = fit_blend(raw_te, market_te, race_te, won_te)
    codes_all, n_all = _race_codes(race_te)
    p_te = blend_probabilities(raw_te, market_te, codes_all, n_all, blend_live)
    p_fund_te = blend_probabilities(raw_te, np.full(len(raw_te), np.nan), codes_all, n_all, blend_live)
    calibration_curve, calibration_ece = calibration_curve_ece(p_blend_b, won_b)

    metrics: dict[str, Any] = {
        "model": "HistGradientBoosting (grund) + Benter-blandning med marknaden",
        "log_loss": float(log_loss(won_b, np.clip(p_blend_b, 1e-6, 1 - 1e-6), labels=[0, 1])),
        "brier": float(brier_score_loss(won_b, p_blend_b)),
        "accuracy_0_5": float(accuracy_score(won_b, (p_blend_b >= 0.5).astype(int))),
        "calibration_ece": float(calibration_ece),
        "race_logloss_model": eval_model["race_logloss"],
        "race_logloss_market": eval_market["race_logloss"],
        "race_logloss_fundamental": eval_fund["race_logloss"],
        "n_total": int(len(df)),
        "n_train": int(train_mask.sum()),
        "n_test": int(test_mask.sum()),
        "n_eval": int(second.sum()),
        "cut_date": str(pd.Timestamp(cut_date).date()),
        "eval_from": str(pd.Timestamp(mid).date()),
        "data_path": str(data_path),
        "data_through": str(df["date"].max().date()),
        "trained_at": pd.Timestamp.now(tz="Europe/Stockholm").isoformat(timespec="seconds"),
        "blend": blend_live.as_dict(),
        "blend_eval": blend_eval.as_dict(),
        "market_source_share": {
            str(k): float(v) for k, v in pd.Series(source_te).value_counts(normalize=True).items()
        },
    }
    # Äldre nycklar som rapport, GUI och drifthistorik läser.
    metrics["calibrated_log_loss"] = metrics["log_loss"]
    metrics["calibrated_brier"] = metrics["brier"]
    try:
        metrics["roc_auc"] = float(roc_auc_score(won_b, p_blend_b))
    except ValueError:
        metrics["roc_auc"] = None
    metrics["n_races"] = eval_model["n_races"]
    metrics["top1_model"] = eval_model["top1"]
    metrics["top1_model_count"] = eval_model["top1_count"]
    metrics["top1_market"] = eval_market["top1"]
    metrics["top1_market_count"] = eval_market["top1_count"]
    metrics["top1_no_odds"] = eval_fund["top1"]
    metrics["top1_no_odds_count"] = eval_fund["top1_count"]

    if "prior_starts" in df.columns:
        prior = pd.to_numeric(df["prior_starts"], errors="coerce").fillna(0)
        metrics["prior_start_rate"] = float((prior > 0).mean())
        metrics["rows_with_prior"] = int((prior > 0).sum())
    if "distance_form_source" in df.columns:
        metrics["distance_form_starts_rate"] = float((df["distance_form_source"] == "starts").mean())
    if "trainer_change" in df.columns:
        changed = pd.to_numeric(df["trainer_change"], errors="coerce").fillna(0)
        metrics["trainer_change_rate"] = float((changed == 1).mean())

    eval_frame = df_te.loc[second].copy()
    eval_frame["p"] = p_blend_b
    backtest = backtest_holdout(eval_frame)

    df_te["model_p"] = p_te
    df_te["model_p_raw"] = raw_te
    df_te["model_p_no_odds"] = p_fund_te
    df_te["market_p"] = market_te
    df_te["value"] = df_te["model_p"] / pd.Series(market_te, index=df_te.index).replace(0, np.nan)
    df_te["eval_half"] = second

    pick_rows = []
    for rid, g in df_te.groupby("race_id", sort=False):
        model_pick = g["model_p"].idxmax()
        market_pick = g["market_p"].astype(float).idxmax()
        pick_rows.append(
            {
                "race_id": rid,
                "date": g["date"].iloc[0],
                "track_name": g["track_name"].iloc[0],
                "game_type": g["game_type"].iloc[0] if "game_type" in g else "",
                "distance": g["distance"].iloc[0],
                "field_size": int(g["field_size"].iloc[0]),
                "model_pick": df_te.loc[model_pick, "horse_name"],
                "model_start": int(df_te.loc[model_pick, "start_number"]),
                "model_p": float(g.loc[model_pick, "model_p"]),
                "model_won": int(df_te.loc[model_pick, "won"] == 1),
                "market_pick": df_te.loc[market_pick, "horse_name"],
                "market_start": int(df_te.loc[market_pick, "start_number"]),
                "market_p": float(g.loc[market_pick, "market_p"]),
                "market_won": int(df_te.loc[market_pick, "won"] == 1),
                "eval_half": bool(g["eval_half"].iloc[0]),
            }
        )
    race_picks = pd.DataFrame(pick_rows)
    if not race_picks.empty:
        race_picks = race_picks.sort_values("date").reset_index(drop=True)

    fitted = fit_full(df, blend=blend_live)
    importance = _permutation_importance(clf, X.loc[test_mask], y.loc[test_mask])

    return MvpResult(
        df=df,
        df_te=df_te,
        proba=p_te,
        yte=y[test_mask],
        cut_date=cut_date,
        n_train=int(train_mask.sum()),
        n_test=int(test_mask.sum()),
        metrics=metrics,
        feature_importance=importance,
        race_picks=race_picks,
        calibration_curve=calibration_curve,
        calibrator=None,
        fitted=fitted,
        fitted_no_odds=fitted,
        backtest=backtest,
    )


def _permutation_importance(clf, X: pd.DataFrame, y: pd.Series, max_rows: int = 6000) -> pd.DataFrame:
    """Hur mycket log-loss försämras när en feature blandas om (snabb variant)."""
    rng = np.random.default_rng(42)
    if len(X) > max_rows:
        take = rng.choice(len(X), size=max_rows, replace=False)
        X = X.iloc[take]
        y = y.iloc[take]
    base = log_loss(y, clf.predict_proba(X[FEATURES])[:, 1], labels=[0, 1])
    rows = []
    for col in FEATURES:
        shuffled = X[FEATURES].copy()
        shuffled[col] = rng.permutation(shuffled[col].to_numpy())
        loss = log_loss(y, clf.predict_proba(shuffled)[:, 1], labels=[0, 1])
        rows.append({"feature": col, "importance": float(loss - base)})
    return pd.DataFrame(rows).sort_values("importance", ascending=False).reset_index(drop=True)


def score_starters(fitted: FittedMvp, df: pd.DataFrame) -> pd.DataFrame:
    """Lägg på sannolikheter, marknad och value för en startlista.

    model_p_raw       grundmodellens råa predict_proba
    model_p_no_odds   grundmodellen normaliserad per lopp (utan marknad)
    market_p          normaliserad marknad (odds, annars V-poolens andel)
    market_source     "odds", "pool" eller "none" per lopp
    model_p           Benter-blandningen, summerar till 1 per lopp
    value             model_p / market_p
    pool_share        V-spelets streckandel (betDistribution), om den finns
    pool_value        model_p / pool_share. Över 1 = mindre spelad än chansen.
    """
    out = df.copy().reset_index(drop=True)
    X, _medians = feature_matrix(out, fitted.medians)
    raw = fitted.clf.predict_proba(X[FEATURES])[:, 1]
    codes, n_groups = _race_codes(out["race_id"])
    market, source = market_probabilities(out)
    out["model_p_raw"] = raw
    out["model_p_no_odds_raw"] = raw
    out["model_p_no_odds"] = blend_probabilities(raw, np.full(len(raw), np.nan), codes, n_groups, fitted.blend)
    out["model_p"] = blend_probabilities(raw, market, codes, n_groups, fitted.blend)
    out["market_p"] = market
    out["market_source"] = source
    out["value"] = out["model_p"] / pd.Series(market).replace(0, np.nan)
    if "market_share_pool" in out.columns:
        pool = pd.to_numeric(out["market_share_pool"], errors="coerce")
    else:
        pool = pd.Series(np.nan, index=out.index)
    out["pool_share"] = pool
    out["pool_value"] = out["model_p"] / pool.where(pool > 0)
    return out


def race_detail(result: MvpResult, race_id: str) -> pd.DataFrame:
    g = result.df_te[result.df_te["race_id"] == race_id].copy()
    cols = [
        c
        for c in [
            "start_number",
            "horse_name",
            "driver_name",
            "trainer_name",
            "recent_form",
            "distance_form",
            "days_since_last",
            "market_p",
            "model_p_no_odds",
            "model_p",
            "value",
            "place",
            "final_odds",
            "won",
        ]
        if c in g.columns
    ]
    return g[cols].sort_values("model_p", ascending=False).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Cache: samma CSV och samma modellversion ger samma modell
# ---------------------------------------------------------------------------

MODEL_VERSION = "2026-11-benter-1"
CACHE_DIR = ROOT / "data" / "model_cache"


def _cache_key(data_path: Path) -> str:
    stat = data_path.stat()
    return f"{MODEL_VERSION}-{data_path.name}-{stat.st_size}-{int(stat.st_mtime)}"


def load_or_train(path: Path | None = None, use_cache: bool = True) -> MvpResult:
    """run_mvp() med en pickle-cache under data/model_cache/ (gitignorerad).

    Cachen gäller bara för exakt samma CSV (storlek + ändringstid) och
    MODEL_VERSION. En ändrad CSV tränar om automatiskt.
    """
    import pickle

    data_path = Path(path) if path else DATA
    key = _cache_key(data_path)
    cache_file = CACHE_DIR / f"{key}.pkl"
    if use_cache and cache_file.exists():
        try:
            with cache_file.open("rb") as handle:
                return pickle.load(handle)
        except Exception:  # trasig eller inkompatibel cache: träna om
            pass
    result = run_mvp(data_path)
    if use_cache:
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            for old in CACHE_DIR.glob("*.pkl"):
                old.unlink(missing_ok=True)
            tmp = cache_file.with_suffix(".tmp")
            with tmp.open("wb") as handle:
                pickle.dump(result, handle, protocol=pickle.HIGHEST_PROTOCOL)
            tmp.replace(cache_file)
        except OSError:
            pass
    return result
