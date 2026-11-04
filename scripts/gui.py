#!/usr/bin/env python3
"""Trav MVP – grafiskt gränssnitt (Streamlit).

Kör: streamlit run scripts/gui.py

Flikar:
  Omgång     hämta eller öppna en omgång, justera systemet, exportera till ATG
  Modell     ärliga mått på osedda lopp, spik- och value-backtest
  Data       historikens färskhet och täckning
  Hjälp      så lämnar du in filen på ATG och installerar tillägget
"""
from __future__ import annotations

import json
import math
import sys
import urllib.error
from datetime import date
from pathlib import Path

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import atg_export  # noqa: E402
import notify as notifier  # noqa: E402
from fetch_atg_sample import (  # noqa: E402
    GAME_TYPES,
    HISTORY_CSV,
    LIVE_DIR,
    discover_vgame,
    fetch_game,
    history_last_date,
    stockholm_today,
)
from mvp_core import load_or_train  # noqa: E402
from predict_live import DISCLAIMER, analyze_game, build_reduction, load_game_file  # noqa: E402
import reduction  # noqa: E402
import single_race as sr  # noqa: E402
from tips import ROW_PRICE, correct_distribution  # noqa: E402

st.set_page_config(page_title="Trav MVP", page_icon="🐎", layout="wide", initial_sidebar_state="auto")

CSS = """
<style>
.block-container { padding-top: 3.2rem; max-width: 1280px; }
h1, h2, h3 { letter-spacing: -0.02em; }
.tm-hero { display:flex; flex-wrap:wrap; align-items:baseline; gap:.75rem 1.25rem; margin-bottom:.4rem; }
.tm-hero .t { font-size: 1.9rem; font-weight: 750; }
.tm-hero .s { opacity: .72; }
.tm-pill { display:inline-block; padding:.12rem .55rem; border-radius:999px; font-size:.78rem; font-weight:650;
           border:1px solid rgba(127,127,127,.35); margin-right:.3rem; white-space:nowrap; }
.tm-pill.spik { background: rgba(14,143,122,.16); border-color: rgba(14,143,122,.55); }
.tm-pill.stark { background: rgba(14,143,122,.85); color:#fff; border-color: transparent; }
.tm-pill.warn { background: rgba(245,165,36,.18); border-color: rgba(245,165,36,.6); }
.tm-pill.value { background: rgba(70,120,230,.16); border-color: rgba(70,120,230,.55); }
.tm-fine { opacity:.65; font-size:.82rem; }
div[data-testid="stMetric"] { border:1px solid rgba(127,127,127,.22); border-radius:12px; padding:.55rem .8rem; }
</style>
"""


# ---------------------------------------------------------------------------
# Data och modell
# ---------------------------------------------------------------------------


@st.cache_resource(show_spinner="Laddar modellen (första gången tränas den, ~30 s)…")
def model(data_key: str):
    return load_or_train(Path(data_key.split("|")[0]))


def model_for(path: Path):
    stat = path.stat()
    return model(f"{path}|{stat.st_size}|{int(stat.st_mtime)}")


@st.cache_data(ttl=300, show_spinner="Söker omgång hos ATG…")
def find_game(game_type: str, start: str, days: int):
    found = discover_vgame(date.fromisoformat(start), days=days, game_types=(game_type,))
    if found.hit is None:
        return None, found.errors
    hit = found.hit
    game = fetch_game(hit.game_id)
    return (hit.__dict__, game), []


def saved_games() -> list[Path]:
    files = sorted(LIVE_DIR.glob("game_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    files += sorted((ROOT / "data").glob("game_*.json"))
    return files


def pct(x, digits: int = 0) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "–"
    return f"{100 * x:.{digits}f}%"


# ---------------------------------------------------------------------------
# Omgång
# ---------------------------------------------------------------------------


def sidebar_source():
    st.sidebar.markdown("### Omgång")
    source = st.sidebar.radio("Källa", ["Hämta från ATG", "Sparad fil", "Ladda upp JSON"], label_visibility="collapsed")
    game_type = st.sidebar.selectbox("Spel", list(GAME_TYPES), index=list(GAME_TYPES).index("V85"))
    picked = None
    if source == "Hämta från ATG":
        start = st.sidebar.date_input("Från datum", value=stockholm_today())
        days = st.sidebar.slider("Dagar framåt", 1, 14, 7)
        if st.sidebar.button("Hämta omgång", type="primary", width="stretch"):
            try:
                result, errors = find_game(game_type, start.isoformat(), days)
            except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
                st.sidebar.error(f"ATG svarar inte: {exc}")
                result, errors = None, []
            if result is None:
                st.sidebar.warning("Ingen spelbar omgång hittades." + (f" {errors[0]}" if errors else ""))
            else:
                st.session_state["game"] = result
    elif source == "Sparad fil":
        files = saved_games()
        if not files:
            st.sidebar.info("Inga sparade omgångar. Kör predict_live.py en gång eller hämta från ATG.")
        else:
            choice = st.sidebar.selectbox("Fil", files, format_func=lambda p: p.name)
            if st.sidebar.button("Öppna", type="primary", width="stretch"):
                hit, game = load_game_file(choice, None)
                st.session_state["game"] = (hit.__dict__, game)
    else:
        upload = st.sidebar.file_uploader("games/{id}-JSON från ATG", type=["json"])
        if upload is not None:
            game = json.loads(upload.getvalue().decode("utf-8"))
            tmp = LIVE_DIR / f"upload_{game.get('id', 'spel')}.json"
            LIVE_DIR.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(game), encoding="utf-8")
            hit, game = load_game_file(tmp, None)
            st.session_state["game"] = (hit.__dict__, game)

    st.sidebar.markdown("### System")
    default_budget = {"V3": 40, "V4": 48, "DD": 20, "LD": 20}.get(game_type, 100)
    budget = st.sidebar.number_input("Budget (kr)", min_value=5, max_value=20000, value=default_budget, step=10)
    mode = st.sidebar.radio(
        "Strategi",
        ["prob", "value"],
        format_func=lambda m: "Högst chans" if m == "prob" else "Bättre utdelning (understreckade)",
    )
    return budget, mode


def leg_table(leg: dict, scored: pd.DataFrame, chosen: list[int]) -> pd.DataFrame:
    g = scored[scored["leg"] == leg["leg"]].sort_values("model_p", ascending=False)
    out = pd.DataFrame(
        {
            "Val": g["start_number"].astype(int).isin(chosen),
            "Nr": g["start_number"].astype(int),
            "Häst": g["horse_name"],
            "Kusk": g.get("driver_name", ""),
            "Chans": g["model_p"],
            "Marknad": g["market_p"],
            "Streck": g["pool_share"],
            "Odds": 1 / g["market_p"].replace(0, np.nan),
            "Värde (streck)": g["pool_value"],
            "Form": pd.to_numeric(g.get("recent_form"), errors="coerce"),
            "Starter": pd.to_numeric(g.get("life_starts"), errors="coerce"),
            "Vila (d)": pd.to_numeric(g.get("days_since_last"), errors="coerce"),
        }
    )
    for col in ("Chans", "Marknad", "Streck", "Odds", "Värde (streck)"):
        out[col] = pd.to_numeric(out[col], errors="coerce")
    return out.reset_index(drop=True)


def render_game(budget: float, mode: str):
    if "game" not in st.session_state:
        st.info("Välj en omgång i sidopanelen: hämta från ATG, öppna en sparad fil eller ladda upp JSON.")
        return
    hit_dict, game = st.session_state["game"]
    from fetch_atg_sample import VGameHit

    hit = VGameHit(**hit_dict)
    evaluation = model_for(HISTORY_CSV)
    analysis = analyze_game(hit, game, evaluation, budget=float(budget), mode=mode)
    if not analysis["ok"]:
        st.error(analysis["message"])
        return
    scored, tips = analysis["scored"], analysis["tips"]
    system = tips["system"]

    st.markdown(
        f"<div class='tm-hero'><span class='t'>{hit.game_type} · {analysis['track'] or ''}</span>"
        f"<span class='s'>{hit.date} · start {str(hit.start_time or '–')[11:16]} · {hit.game_id}</span></div>",
        unsafe_allow_html=True,
    )
    for warning in analysis["warnings"]:
        st.warning(warning)

    # Manuella ändringar per avdelning sparas per omgång och budget.
    key = f"sel::{hit.game_id}::{budget}::{mode}"
    if key not in st.session_state:
        st.session_state[key] = {leg["leg"]: list(leg["numbers"]) for leg in system["legs"]}
    selection: dict[int, list[int]] = st.session_state[key]

    price = ROW_PRICE.get(hit.game_type, 1.0)
    covered = []
    for leg in tips["legs"]:
        g = scored[scored["leg"] == leg["leg"]]
        covered.append(float(g[g["start_number"].astype(int).isin(selection[leg["leg"]])]["model_p"].sum()))
    n_rows = int(np.prod([max(len(v), 1) for v in selection.values()]))
    dist = correct_distribution(covered)
    n_legs = len(covered)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Rader · kostnad", f"{n_rows:,}".replace(",", " ") + f" · {n_rows * price:.0f} kr")
    c2.metric("Chans alla rätt", pct(dist[n_legs], 1))
    c3.metric(f"Minst {n_legs - 1} rätt", pct(dist[n_legs] + dist[n_legs - 1], 1))
    c4.metric("Spikar · value", f"{len(tips['spikes'])} · {len(tips['value_horses'])}")
    if n_rows * price > budget:
        st.caption(f"Dina ändringar kostar {n_rows * price:.2f} kr, mer än budgeten {budget} kr.")

    notation = "-".join(f"{leg}:{'/'.join(map(str, sorted(nums)))}" for leg, nums in sorted(selection.items()))
    legs_for_export = [(leg, sorted(nums)) for leg, nums in sorted(selection.items())]
    reserves = {leg["leg"]: [n for n in leg["reserves"] if n not in selection[leg["leg"]]] for leg in system["legs"]}

    left, right = st.columns((1.5, 1))
    with left:
        st.subheader("Kupong")
        st.code(f"{hit.game_type} {notation}", language=None)
        st.caption("Kopiera raden ovan, eller använd filen/tillägget nedan.")
    with right:
        st.subheader("Till ATG")
        try:
            xml = atg_export.to_atg_xml(
                [atg_export.Coupon(legs_for_export, reserves)],
                game_type=hit.game_type,
                date=hit.date,
                trackcode=analysis["trackcode"],
            )
            st.download_button(
                "⬇ ATG-fil (XML) för Filinlämning",
                xml,
                on_click="ignore", file_name=atg_export.atg_filename(xml, hit.game_type, hit.date),
                mime="application/xml",
                width="stretch",
                type="primary",
            )
        except atg_export.ExportError as exc:
            st.caption(f"Ingen ATG-fil: {exc}")
        race_ids = {int(k): str(v) for k, v in scored.groupby("leg")["race_id"].first().items()}
        payload = atg_export.extension_payload(
            legs_for_export, game_type=hit.game_type, game_id=hit.game_id, date=hit.date,
            reserves=reserves, race_ids=race_ids, trackcode=analysis["trackcode"],
        )
        st.download_button(
            "⬇ JSON till webbläsartillägget",
            json.dumps(payload, ensure_ascii=False, indent=2),
            on_click="ignore", file_name=f"coupon_{hit.game_id}.json",
            mime="application/json",
            width="stretch",
        )
        st.download_button(
            "⬇ Textlista",
            atg_export.to_paste_text(legs_for_export, hit.game_type),
            on_click="ignore", file_name=f"coupon_{hit.game_id}.txt",
            width="stretch",
        )
        channels = notifier.configured_channels()
        if any(channels.values()):
            if st.button("Skicka till " + " och ".join(k.title() for k, v in channels.items() if v), width="stretch"):
                summary = {
                    "found": True, "game_type": hit.game_type, "date": hit.date, "track_name": analysis["track"],
                    "enkelrad": "-".join(f"{l['leg']}:{l['ranked'][0]['start_number']}" for l in tips["legs"]),
                    "system": {"notation": notation, "n_rows": n_rows, "cost_sek": n_rows * price},
                    "spikes": tips["spikes"], "value_horses": tips["value_horses"], "warnings": analysis["warnings"],
                }
                for res in notifier.notify("\n".join(notifier.summary_lines(summary)), **channels):
                    (st.success if res.ok else st.error)(f"{res.channel}: {res.detail}")
        else:
            st.caption("Telegram/Slack: sätt TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID eller SLACK_WEBHOOK_URL.")

    if tips["spikes"] or tips["value_horses"]:
        a, b = st.columns(2)
        with a:
            st.markdown("**Spikar**")
            for s in tips["spikes"]:
                cls = "stark" if s["level"] == "stark" else "spik"
                st.markdown(
                    f"<span class='tm-pill {cls}'>{'STARK SPIK' if cls == 'stark' else 'SPIK'}</span> "
                    f"Avd {s['leg']} · #{s['start_number']} {s['horse_name']} — {pct(s['p'])} "
                    f"<span class='tm-fine'>({s['note']})</span>",
                    unsafe_allow_html=True,
                )
            if not tips["spikes"]:
                st.caption("Ingen avdelning har en tillräckligt klar favorit.")
        with b:
            st.markdown("**Value**")
            for v in tips["value_horses"]:
                st.markdown(
                    f"<span class='tm-pill value'>VALUE</span> Avd {v['leg']} · #{v['start_number']} "
                    f"{v['horse_name']} <span class='tm-fine'>{v['reason']}</span>",
                    unsafe_allow_html=True,
                )
            if not tips["value_horses"]:
                st.caption("Inga tydliga value-hästar.")

    st.subheader("Avdelningar")
    st.caption("Bocka i/ur hästar i kolumnen Val. Kostnad, chans och export uppdateras direkt.")
    for leg in tips["legs"]:
        g = scored[scored["leg"] == leg["leg"]]
        head = g.iloc[0]
        badge = {"stark": "STARK SPIK", "spik": "SPIK"}.get(leg["spike_level"], "")
        title = (
            f"Avd {leg['leg']} · {head.get('track_name', '')} {int(head['distance']) if pd.notna(head.get('distance')) else ''} m "
            f"{head.get('start_method') or ''} · {len(g)} startande · valda: {', '.join(map(str, sorted(selection[leg['leg']])))}"
            + (f" · {badge}" if badge else "")
        )
        with st.expander(title, expanded=leg["leg"] == 1):
            source = str(g["market_source"].iloc[0])
            if source != "odds":
                st.markdown(
                    f"<span class='tm-pill warn'>marknad: {'streck' if source == 'pool' else 'saknas'}</span>",
                    unsafe_allow_html=True,
                )
            table = leg_table(leg, scored, selection[leg["leg"]])
            edited = st.data_editor(
                table,
                key=f"ed::{key}::{leg['leg']}",
                hide_index=True,
                width="stretch",
                disabled=[c for c in table.columns if c != "Val"],
                column_config={
                    "Val": st.column_config.CheckboxColumn("Val", width="small"),
                    "Nr": st.column_config.NumberColumn(width="small"),
                    "Chans": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
                    "Marknad": st.column_config.NumberColumn(format="percent"),
                    "Streck": st.column_config.NumberColumn(format="percent"),
                    "Odds": st.column_config.NumberColumn(format="%.2f"),
                    "Värde (streck)": st.column_config.NumberColumn(format="%.2f", help="Chans / streck. Över 1 = mindre spelad än chansen."),
                    "Form": st.column_config.NumberColumn(format="%.2f", help="Snitt 1/placering senaste 5, oplacerad = 0"),
                    "Starter": st.column_config.NumberColumn(format="%d"),
                    "Vila (d)": st.column_config.NumberColumn(format="%d"),
                },
            )
            picked = edited.loc[edited["Val"], "Nr"].astype(int).tolist()
            if picked and sorted(picked) != sorted(selection[leg["leg"]]):
                selection[leg["leg"]] = sorted(picked)
                st.rerun()
            chart = alt.Chart(
                table.melt(id_vars=["Nr", "Häst"], value_vars=["Chans", "Marknad", "Streck"], var_name="Mått", value_name="Andel")
            ).mark_bar().encode(
                x=alt.X("Nr:O", title="Startnummer"),
                xOffset="Mått:N",
                y=alt.Y("Andel:Q", axis=alt.Axis(format="%"), title=None),
                color=alt.Color("Mått:N", legend=alt.Legend(orient="top", title=None)),
                tooltip=["Nr", "Häst", "Mått", alt.Tooltip("Andel:Q", format=".1%")],
            ).properties(height=190)
            st.altair_chart(chart, width="stretch")

    if st.button("Återställ till modellens förslag"):
        st.session_state.pop(key, None)
        st.rerun()

    render_reduction_section(hit, analysis, budget, mode)
    render_single_race_section(hit, analysis)


def render_reduction_section(hit, analysis: dict, budget: float, mode: str) -> None:
    st.subheader("Reducera")
    st.caption(
        "Bygg ett större system och behåll bara raderna som uppfyller villkoren. Billigare, men du kan "
        "missa vinnarraden även om alla vinnare finns med. A = avdelningens etta och hästar nära den, "
        "B = rimliga, C = chansbud."
    )
    if hit.game_type in ("DD", "LD"):
        st.caption("Reducering gäller V-spel, inte dubbel.")
        return
    c1, c2 = st.columns(2)
    auto = c1.toggle("Välj villkor automatiskt inom budget", value=True)
    rules = None
    full_budget = None
    if not auto:
        abc = c1.text_input("ABC-villkor", value="A>=5,C<=1", help="Exempel: A>=5,C<=1 eller B=2")
        min_base = c1.number_input("Minst antal utgångshästar (0 = av)", min_value=0, max_value=8, value=0)
        points = c2.text_input("Poängintervall (tomt = av)", value="", help="Poäng = chans i procent. Exempel 250-400")
        payout = c2.text_input("Streckindex (tomt = av)", value="", help="1/∏streck. Låga = favoritrader")
        full_budget = c2.number_input("Grundsystemets budget (kr)", min_value=10, max_value=100000, value=int(budget * 4), step=10)
        try:
            rules = reduction.Rules(
                abc=reduction.parse_abc(abc),
                min_base=int(min_base) or None,
                points=reduction.parse_interval(points),
                payout=reduction.parse_interval(payout),
            )
        except ValueError as exc:
            st.error(str(exc))
            return
    state_key = f"red::{hit.game_id}::{budget}::{mode}::{auto}::{rules.describe() if rules else ''}::{full_budget}"
    if st.button("Reducera", type="secondary"):
        try:
            st.session_state[state_key] = build_reduction(
                analysis["scored"], analysis["tips"], game_type=hit.game_type, budget=float(budget),
                mode=mode, rules=rules, full_budget=full_budget,
            )
        except ValueError as exc:
            st.error(str(exc))
            return
    if state_key not in st.session_state:
        return
    red = st.session_state[state_key]
    if not red or not red["n_rows"]:
        st.warning("Inget reducerat system fick plats i budgeten med de villkoren.")
        return
    a, b, c = st.columns(3)
    a.metric("Rader · kostnad", f"{red['n_rows']} · {red['cost_sek']:.0f} kr", f"från {red['n_full']} rader", delta_color="off")
    b.metric("Chans alla rätt", pct(red["p_all_correct"], 2), f"vanligt system: {pct(red['plain_p_all_correct'], 2)}", delta_color="off")
    c.metric("Kuponger i filen", red["n_coupons"])
    st.caption(f"Villkor: {red['rules']}")
    if red.get("over_budget"):
        st.warning("Kostar mer än budgeten.")
    if not red.get("better_than_plain"):
        st.info("Reduceringen ger inte högre chans än ett vanligt system för samma pengar här.")
    reserves = {leg["leg"]: leg["reserves"] for leg in analysis["tips"]["system"]["legs"]}
    try:
        xml = atg_export.to_atg_xml(
            [atg_export.Coupon(cp, reserves) for cp in red["coupons"]],
            game_type=hit.game_type, date=hit.date, trackcode=analysis["trackcode"],
        )
        st.download_button(
            "⬇ Reducerad ATG-fil (XML)", xml, type="primary",
            on_click="ignore", file_name=atg_export.atg_filename(xml, hit.game_type, hit.date, prefix="trav-mvp-reducerat"),
            mime="application/xml",
        )
    except atg_export.ExportError as exc:
        st.caption(f"Ingen ATG-fil: {exc}")


def render_single_race_section(hit, analysis: dict) -> None:
    st.subheader("Enskilt lopp")
    st.caption("Vinnare, Plats, Tvilling, Komb, Trio och Top 7 för en avdelning i omgången.")
    scored = analysis["scored"]
    legs = sorted(int(x) for x in scored["leg"].unique())
    c1, c2, c3, c4 = st.columns(4)
    leg = c1.selectbox("Avdelning", legs, format_func=lambda n: f"Avd {n}")
    bet = c2.selectbox("Spelform", sr.SINGLE_RACE_TYPES, format_func=lambda b: b.title() if b != "TOP7" else "Top 7")
    race_budget = c3.number_input("Budget (kr)", min_value=2, max_value=10000, value=60, step=10, key="race_budget")
    stakes = sr.ALLOWED_STAKES.get(bet, (sr.DEFAULT_STAKE[bet],))
    stake = c4.selectbox("Insats per kombination", stakes, index=0)
    group = scored[scored["leg"] == leg]
    try:
        tips = sr.race_tips(sr.runners_from_scored(group), bet, budget=float(race_budget), stake=float(stake))
    except ValueError as exc:
        st.error(str(exc))
        return
    st.code("\n".join(sr.render(tips, f"avd {leg}")), language=None)
    if bet in ("KOMB", "TRIO", "TVILLING"):
        race_id = str(group["race_id"].iloc[0])
        raceno = int(race_id.split("_")[-1]) if race_id.split("_")[-1].isdigit() else None
        track = group["track_id"].iloc[0] if "track_id" in group else None
        try:
            xml = sr.to_atg_xml(tips, date=hit.date, trackcode=int(track), raceno=int(raceno))
            st.download_button(
                f"⬇ ATG-fil för {bet.title()}", xml,
                on_click="ignore", file_name=atg_export.atg_filename(xml, bet, f"{hit.date}_lopp{raceno}"), mime="application/xml",
            )
        except (TypeError, ValueError) as exc:
            st.caption(f"Ingen ATG-fil: {exc}")


# ---------------------------------------------------------------------------
# Modell, data, hjälp
# ---------------------------------------------------------------------------


def render_model():
    result = model_for(HISTORY_CSV)
    m = result.metrics
    st.markdown(
        f"Grundmodellen tränas på starter före **{m['cut_date']}**. Blandningen med marknaden skattas på "
        f"lopp därefter, och alla mått nedan gäller lopp från **{m['eval_from']}** som modellen aldrig sett "
        f"({m['n_races']} lopp). Live-modellen tränas sedan om på all historik t.o.m. {m['data_through']}."
    )
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Fel per lopp, modell", f"{m['race_logloss_model']:.4f}",
              f"{m['race_logloss_model'] - m['race_logloss_market']:+.4f} mot marknaden", delta_color="inverse")
    c2.metric("Fel per lopp, marknad", f"{m['race_logloss_market']:.4f}")
    c3.metric("Vinnare som etta, modell", pct(m["top1_model"], 1), f"{m['top1_model_count']}/{m['n_races']}")
    c4.metric("Vinnare som etta, marknad", pct(m["top1_market"], 1), f"{m['top1_market_count']}/{m['n_races']}")

    bt = result.backtest
    a, b = st.columns(2)
    with a:
        st.markdown("**Modellens favorit per chansnivå** (osedda lopp, vinnarspel 1 kr på stängningsodds)")
        spikes = pd.DataFrame(bt["spikes"])
        spikes = spikes.rename(columns={"bucket": "Chans", "n": "Lopp", "mean_p": "Snitt chans", "hit_rate": "Vann", "mean_odds": "Snittodds", "roi": "Avkastning"})
        st.dataframe(
            spikes[["Chans", "Lopp", "Snitt chans", "Vann", "Snittodds", "Avkastning"]],
            hide_index=True, width="stretch",
            column_config={c: st.column_config.NumberColumn(format="percent") for c in ("Snitt chans", "Vann", "Avkastning")}
            | {"Snittodds": st.column_config.NumberColumn(format="%.2f")},
        )
        st.caption("Stämmer 'Snitt chans' med 'Vann' är modellen välkalibrerad för favoriter.")
    with b:
        st.markdown("**Value-spel** (chans × odds över gränsen)")
        value = pd.DataFrame(bt["value"] + [{"min_edge": "odds ≤ 4", **bt["low_odds_value"]}])
        value = value.rename(columns={"min_edge": "Gräns", "n": "Spel", "hit_rate": "Vann", "mean_odds": "Snittodds", "roi": "Avkastning"})
        value["Gräns"] = value["Gräns"].astype(str)
        st.dataframe(
            value[["Gräns", "Spel", "Vann", "Snittodds", "Avkastning"]], hide_index=True, width="stretch",
            column_config={"Vann": st.column_config.NumberColumn(format="percent"),
                           "Avkastning": st.column_config.NumberColumn(format="percent"),
                           "Snittodds": st.column_config.NumberColumn(format="%.2f")},
        )
        st.caption("Stängningsodds och små pooler: verklig avkastning blir lägre. Inte en garanti.")

    a, b = st.columns(2)
    with a:
        st.markdown("**Kalibrering**")
        curve = pd.DataFrame(result.calibration_curve)
        if not curve.empty:
            line = alt.Chart(pd.DataFrame({"x": [0, curve["mean_predicted"].max()], "y": [0, curve["mean_predicted"].max()]})).mark_line(strokeDash=[4, 4], opacity=0.5).encode(x="x", y="y")
            pts = alt.Chart(curve).mark_line(point=True).encode(
                x=alt.X("mean_predicted:Q", title="Förutsagd chans", axis=alt.Axis(format="%")),
                y=alt.Y("mean_actual:Q", title="Faktisk vinstandel", axis=alt.Axis(format="%")),
                tooltip=[alt.Tooltip("mean_predicted:Q", format=".1%"), alt.Tooltip("mean_actual:Q", format=".1%"), "n"],
            )
            st.altair_chart((line + pts).properties(height=260), width="stretch")
    with b:
        st.markdown("**Viktigaste faktorer** (försämring när faktorn blandas om)")
        fi = result.feature_importance.head(12)
        st.altair_chart(
            alt.Chart(fi).mark_bar().encode(x=alt.X("importance:Q", title=None), y=alt.Y("feature:N", sort="-x", title=None, axis=alt.Axis(labelLimit=180))).properties(height=360),
            width="stretch",
        )

    with st.expander("Bläddra bland testlopp"):
        picks = result.race_picks.copy()
        picks["datum"] = pd.to_datetime(picks["date"]).dt.date
        st.dataframe(
            picks[["datum", "track_name", "model_start", "model_pick", "model_p", "model_won", "market_start", "market_pick", "market_p", "market_won"]],
            hide_index=True, width="stretch", height=320,
        )


def render_data():
    last = history_last_date()
    m = model_for(HISTORY_CSV).metrics
    age = (stockholm_today() - last).days if last else None
    c1, c2, c3 = st.columns(3)
    c1.metric("Historik t.o.m.", str(last or "–"), f"{age} dagar sedan" if age is not None else None, delta_color="off")
    c2.metric("Starter", f"{m['n_total']:,}".replace(",", " "))
    c3.metric("Med tidigare start", pct(m.get("prior_start_rate"), 1))
    if age is not None and age > 7:
        st.warning("Historiken är gammal. Uppdatera: `python scripts/fetch_atg_sample.py --update`")
    st.markdown("**Blandningens vikter** (a = modell, b = marknad, c = modell utan marknad)")
    st.json(m.get("blend", {}))
    hist = LIVE_DIR.parent / "calibration_history.jsonl"
    if hist.exists():
        rows = [json.loads(line) for line in hist.read_text(encoding="utf-8").splitlines() if line.strip()]
        if rows:
            frame = pd.DataFrame(rows)
            st.markdown("**Mått per träning**")
            st.line_chart(frame.set_index("timestamp")[["calibrated_log_loss", "brier"]].dropna(how="all"), height=200)


def render_help():
    st.markdown(
        f"""
### Lämna in på ATG
1. Ladda ner **ATG-filen (XML)** under fliken Omgång.
2. Logga in på atg.se och gå till **atg.se/spel/reducerat → lämna fil** (Filinlämning).
3. Ladda upp filen, kontrollera kupongen och betala själv.

Filen följer ATG:s officiella schema (ATG File Betting XSD). Filnamnet slutar med en kontrollsumma.

### Webbläsartillägget
1. Chrome/Edge: `chrome://extensions` → slå på *Utvecklarläge* → **Läs in okomprimerat** → välj mappen `browser-extension/`.
   Firefox: `about:debugging` → *Den här Firefox* → **Läs in tillfälligt tillägg** → välj `browser-extension/manifest.json`.
2. Öppna spelet på atg.se, klicka på tilläggsikonen och klistra in JSON-filen (eller raden).
3. **Visa checklista** markerar hästarna i den öppna avdelningen. **Klicka i markerade** väljer dem åt dig.
   Tillägget kontrollerar loppets id innan något markeras och lämnar aldrig in.

### Telegram och Slack
Sätt miljövariabler innan start: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` och/eller `SLACK_WEBHOOK_URL`.
Testa: `python scripts/notify.py --test`.

---
{DISCLAIMER}
"""
    )


def main():
    st.markdown(CSS, unsafe_allow_html=True)
    budget, mode = sidebar_source()
    st.sidebar.markdown("---")
    st.sidebar.caption(DISCLAIMER)
    if not HISTORY_CSV.exists():
        st.error(f"Saknar historik: {HISTORY_CSV}")
        st.stop()
    tab_game, tab_model, tab_data, tab_help = st.tabs(["🏁 Omgång", "📈 Modell", "🗂 Data", "❓ Hjälp"])
    with tab_game:
        render_game(budget, mode)
    with tab_model:
        render_model()
    with tab_data:
        render_data()
    with tab_help:
        render_help()


if __name__ == "__main__":
    main()
