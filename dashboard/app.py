"""
AMK Sentral - Live Dashboard
Sanntidsstatistikk og ARIMA-prognose for AMK-trafikk
Inspirert av aksje/investor-programmer

Tidsmal: Daglige tall følger UTC-kalenderdøgn [00:00, neste dag 00:00).
Se ``dashboard/calendar_conventions.py``.
"""
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional
import time

# Visning av tid i dashboard (data og modell er fortsatt UTC internt)
OSLO_TZ = "Europe/Oslo"

from data_loader import (
    DEFAULT_CENTRAL_PREFIX,
    load_amk_data,
    load_amk_data_from_directory,
    find_amk_data_files,
    filter_by_period,
    get_inbound_outbound_stats,
    get_answer_time_stats,
    get_calltype_stats,
    get_calltype_inbound_outbound,
    aggregate_by_hour,
    aggregate_by_day,
    aggregate_by_interval,
)
from amk_regions import REGIONS
from calendar_conventions import CALENDAR_DAY_CAPTION_NO
from forecast_model import (
    forecast_inbound,
    prepare_forecast_data,
    evaluate_hourly_backtest,
    evaluate_month_holdout_hourly,
)

# Sidebar konfigurasjon - start alltid ekspandert
if "sidebar_expanded" not in st.session_state:
    st.session_state.sidebar_expanded = True

st.set_page_config(
    page_title="AMK Sentral Dashboard",
    page_icon=None,
    layout="wide",
    initial_sidebar_state="expanded" if st.session_state.sidebar_expanded else "collapsed",
)

# Aksje-inspirert fargepalett
COLORS = {
    "bg_dark": "#0e1117",
    "bg_card": "#1a1d24",
    "accent_green": "#00d26a",
    "accent_red": "#ff4757",
    "accent_blue": "#3498db",
    "accent_orange": "#f39c12",
    "text_primary": "#ffffff",
    "text_secondary": "#8b949e",
    "grid": "#2d333b",
}

# Custom CSS - kompakt for stor skjerm uten scrolling
st.markdown(
    f"""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;600&family=Inter:wght@400;600;700&display=swap');
    
    .stApp {{
        background: {COLORS["bg_dark"]};
    }}
    
    .main .block-container {{
        padding: 0.25rem 0.75rem;
        max-width: 100%;
    }}
    
    [data-testid="stVerticalBlock"] > div {{
        gap: 0.1rem;
    }}
    
    footer {{ visibility: hidden; }}
    
    [data-testid="stMetric"] {{
        padding: 0.1rem 0;
    }}
    
    @media (min-height: 900px) {{
        .main .block-container {{
            padding-top: 0.5rem;
        }}
    }}
    
    .metric-card {{
        background: {COLORS["bg_card"]};
        border-radius: 12px;
        padding: 1.5rem;
        border: 1px solid {COLORS["grid"]};
        margin-bottom: 1rem;
        font-family: 'Inter', sans-serif;
    }}
    
    .metric-value {{
        font-size: 2rem;
        font-weight: 700;
        color: {COLORS["text_primary"]};
    }}
    
    .metric-label {{
        font-size: 0.85rem;
        color: {COLORS["text_secondary"]};
        text-transform: uppercase;
        letter-spacing: 0.5px;
    }}
    
    .inbound {{ color: {COLORS["accent_green"]}; }}
    .outbound {{ color: {COLORS["accent_orange"]}; }}
    
    h1 {{
        font-family: 'Inter', sans-serif;
        font-weight: 700;
        color: {COLORS["text_primary"]};
        margin: 0 0 0.1rem 0;
        font-size: 1.25rem;
    }}
    
    h2, h3 {{
        font-family: 'Inter', sans-serif;
        color: {COLORS["text_secondary"]};
        font-weight: 600;
        margin: 0.25rem 0;
        font-size: 1rem;
    }}
    
    [data-testid="stMetricValue"] {{
        font-size: 1.1rem;
    }}
    
    .stSidebar {{
        background: {COLORS["bg_card"]};
    }}
    
    div[data-testid="stMetricValue"] {{
        font-family: 'JetBrains Mono', monospace;
    }}
    
    .live-indicator {{
        display: inline-flex;
        align-items: center;
        gap: 6px;
        font-size: 0.75rem;
        color: {COLORS["accent_green"]};
        padding: 4px 10px;
        border-radius: 20px;
        background: rgba(0, 210, 106, 0.15);
        border: 1px solid rgba(0, 210, 106, 0.3);
    }}
    
    .live-dot {{
        width: 6px;
        height: 6px;
        border-radius: 50%;
        background: {COLORS["accent_green"]};
        animation: pulse 1.5s ease-in-out infinite;
    }}
    
    @keyframes pulse {{
        0%, 100% {{ opacity: 1; }}
        50% {{ opacity: 0.4; }}
    }}
    
    .kpi-ok {{ color: {COLORS["accent_green"]}; font-weight: 700; }}
    .kpi-under {{ color: {COLORS["accent_red"]}; font-weight: 700; }}
    </style>
    """,
    unsafe_allow_html=True,
)


def to_oslo_wall_time(ts) -> pd.Timestamp:
    """Konverter tidsstempel til Europe/Oslo for visning og lokale time-bøtter."""
    t = pd.Timestamp(ts)
    if t.tzinfo is None:
        t = t.tz_localize("UTC")
    else:
        t = t.tz_convert("UTC")
    return t.tz_convert(OSLO_TZ)


def compute_hourly_baseline(df: pd.DataFrame) -> pd.DataFrame:
    """
    Beregner historisk basislinje per (ukedag, time) fra inbound-anrop.

    Returnerer en DataFrame indeksert på (weekday, hour) med kolonnene
    `mean`, `p60`, `p85`. Disse brukes til å klassifisere om en prognose
    representerer normalt trykk (grønn), forhøyet trykk (gul) eller høyt
    trykk (rød) sammenlignet med tilsvarende tidspunkter tidligere.
    """
    if df.empty or "RingingDateTimeUtc" not in df.columns:
        return pd.DataFrame()

    inbound = df.copy()
    if "is_inbound" in inbound.columns:
        inbound = inbound[inbound["is_inbound"]]
    inbound = inbound.dropna(subset=["RingingDateTimeUtc"])
    if inbound.empty:
        return pd.DataFrame()

    hourly = (
        inbound.set_index("RingingDateTimeUtc")
        .assign(_one=1)["_one"]
        .resample("h")
        .sum()
        .to_frame("count")
    )
    # Lokal veggklokke (Europe/Oslo): sammenlign prognose med historikk for samme lokale time
    idx = hourly.index
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    idx_oslo = idx.tz_convert(OSLO_TZ)
    hourly["weekday"] = idx_oslo.dayofweek
    hourly["hour"] = idx_oslo.hour

    baseline = (
        hourly.groupby(["weekday", "hour"])["count"]
        .agg(mean="mean", p60=lambda s: s.quantile(0.60), p85=lambda s: s.quantile(0.85))
        .reset_index()
    )
    return baseline


def classify_forecast_level(
    forecast_value: float,
    timestamp: pd.Timestamp,
    baseline: pd.DataFrame,
) -> tuple[str, str]:
    """
    Klassifiserer en prognoseverdi som normal/forhøyet/høy.

    Sammenligner mot historisk fordeling for samme (ukedag, time).
    Returnerer (css_klasse, etikett).
    """
    if baseline.empty:
        return "fc-normal", "Normal"

    ts = to_oslo_wall_time(timestamp)
    row = baseline[(baseline["weekday"] == ts.dayofweek) & (baseline["hour"] == ts.hour)]
    if row.empty:
        return "fc-normal", "Normal"

    p60 = float(row["p60"].iloc[0])
    p85 = float(row["p85"].iloc[0])

    if forecast_value > p85:
        return "fc-high", "Høyt trykk"
    if forecast_value > p60:
        return "fc-elevated", "Forhøyet"
    return "fc-normal", "Normalt"


def load_data():
    """
    Laster AMK-data for prognose-sentralen.

    Leser alle filer for valgt sentral (default sd — se
    `data_loader.DEFAULT_CENTRAL_PREFIX`) fra mappen `dashboard`.
    Hvis mappen eller filene mangler, faller funksjonen tilbake til gammel
    standardplassering `data/` slik at dashboardet fortsatt fungerer ved
    bytte av sentral.
    """
    base_data_dir = Path(__file__).parent / "data"
    student_dir = base_data_dir / "sample_data"

    if student_dir.exists():
        data_dir = student_dir
        central_prefix: Optional[str] = DEFAULT_CENTRAL_PREFIX
    else:
        data_dir = base_data_dir
        central_prefix = None
    data_dir.mkdir(exist_ok=True)

    df = load_amk_data_from_directory(data_dir, central_prefix=central_prefix)
    if not df.empty:
        files = find_amk_data_files(data_dir, central_prefix=central_prefix)
        filenames = ", ".join(f.name for f in files)
        return df, filenames
    return None, None


def create_candlestick_style_chart(
    df: pd.DataFrame,
    title: str,
    color: str,
    yaxis_fixed_max: Optional[float] = None,
) -> go.Figure:
    """
    Lager område-diagram.
    yaxis_fixed_max: Fast y-akse for konsistent visning (tydelig høy/lav pågang).
    """
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=df.iloc[:, 0],
            y=df.iloc[:, 1],
            fill="tozeroy",
            line=dict(color=color, width=2),
            name=title,
        )
    )
    yaxis_config = dict(
        gridcolor=COLORS["grid"],
        showgrid=True,
        zeroline=False,
    )
    if yaxis_fixed_max is not None:
        yaxis_config["range"] = [0, yaxis_fixed_max]
        yaxis_config["fixedrange"] = True
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=44, r=12, t=8, b=28),
        font=dict(family="Inter", color=COLORS["text_primary"], size=11),
        xaxis=dict(
            gridcolor=COLORS["grid"],
            showgrid=True,
            zeroline=False,
            title=dict(text="Tid", standoff=4),
        ),
        yaxis={
            **yaxis_config,
            "title": dict(text="Anrop", standoff=2),
        },
        showlegend=False,
        height=200,
        hovermode="x unified",
    )
    return fig


def main():
    # Sidebar - må være først for at auto-refresh skal fungere
    with st.sidebar:
        if st.button("Lukk", help="Lukk sidebar"):
            st.session_state.sidebar_expanded = False
            st.rerun()
        st.header("Innstillinger")
        period = st.radio(
            "Tidsperiode",
            ["15m", "30m", "1h", "2h", "today", "7d", "30d"],
            format_func=lambda x: {
                "15m": "Siste 15 min",
                "30m": "Siste 30 min",
                "1h": "Siste 1 time",
                "2h": "Siste 2 timer",
                "today": "I dag",
                "7d": "Siste 7 dager",
                "30d": "Siste 30 dager",
            }[x],
            index=1,
        )
        st.divider()
        st.subheader("Live-oppdatering")
        refresh_options = {"Av": 0, "30 sekunder": 30, "1 minutt": 60, "2 minutter": 120}
        refresh_label = st.radio(
            "Auto-oppdater",
            list(refresh_options.keys()),
            help="Dashboardet oppdateres automatisk og henter ny data",
        )
        refresh_seconds = refresh_options[refresh_label]
        if st.button("Oppdater nå", use_container_width=True):
            st.rerun()
        st.divider()
        st.subheader("Kvalitetsindikator")
        target_seconds = st.number_input("Tidskrav (sekunder)", min_value=5, max_value=60, value=10, help="Mål: andel besvart innen X sek")
        target_pct = st.number_input("Mål svarprosent (%)", min_value=70, max_value=100, value=90, help="F.eks. 90% skal besvares innen tidskravet")
        st.divider()
        use_demo = st.checkbox("Bruk demodata (hvis ingen fil)", value=True)
        st.divider()
        st.subheader("Prognose (kortsiktig)")
        st.caption("Modell: SARIMAX (statsmodels) med kalender- og valgfrie regionale eksogener.")
        forecast_hours = 4
        st.caption(
            "**Horisont:** 4 timer frem. Grafen viser også 4 timer tilbake i "
            "tid for kontekst (observerte 113-anrop)."
        )
        exclude_covid = st.checkbox(
            "Ekskluder COVID-perioden (mars 2020–des 2021)",
            value=False,
            help=(
                "Av: All data brukes i trening, og en COVID-dummy lar modellen eksplisitt "
                "lære regimeforskjellen (anbefalt – gir mest data og robust sesongestimering). "
                "På: COVID-perioden kastes bort, og modellen trenes kun på post-COVID data."
            ),
        )
        add_covid_exog = not exclude_covid
        training_period = st.selectbox(
            "Treningsperiode",
            ["all", "730", "1095", "1825"],
            format_func=lambda x: {
                "all": "Alt tilgjengelig data (anbefalt)",
                "730": "Siste 2 år",
                "1095": "Siste 3 år",
                "1825": "Siste 5 år",
            }[x],
            help="Bruk mer historisk data for bedre prognose. 'Alt' bruker all data du har.",
        )
        training_days = None if training_period == "all" else int(training_period)
        st.divider()
        use_regional_exog = st.checkbox(
            "Regionalt vær og vei (valgt region)",
            value=True,
            help=(
                "Værprognose: MET Norway (Open-Meteo som reserve). Historikk: Open-Meteo med cache. "
                "Trafikk: Statens vegvesen Trafikkdata (GraphQL) som indeks tv_flow_idx i dekningsområdet. "
                "Valgfri CSV data/regional/amk_oslo/road_incidents_hourly.csv. "
                "Sett MET_USER_AGENT og ev. FROST_CLIENT_ID i miljø for API-krav."
            ),
        )
        if use_regional_exog:
            st.caption(REGIONS["amk_oslo"].title)
        st.divider()
        st.caption(
            "Data: `dashboard/data/student_data/` (alle matchende filer for valgt sentral "
            f"{DEFAULT_CENTRAL_PREFIX} slås sammen — inkl. nye eksporter til prognosen)."
        )

    # Header med knapp for å åpne sidebar (hvis den er lukket)
    col_title, col_btn, col_live = st.columns([3, 1, 1])
    with col_title:
        st.title("AMK Sentral Dashboard")
    with col_btn:
        if st.button("Innstillinger", help="Åpne sidebar med tidsperiode og innstillinger"):
            st.session_state.sidebar_expanded = True
            st.rerun()
    with col_live:
        if refresh_seconds > 0:
            st.markdown(
                '<span class="live-indicator"><span class="live-dot"></span> LIVE</span>',
                unsafe_allow_html=True,
            )

    st.caption(CALENDAR_DAY_CAPTION_NO)

    # Last data
    df, filename = load_data()
    if df is None and use_demo:
        from generate_sample_data import generate_sample_amk_data
        df = generate_sample_amk_data(days=730)
        filename = "demodata (generert, 2 år)"
    elif df is None:
        st.warning("Ingen data funnet. Plasser Excel-fil i `data/` eller aktiver demodata.")
        return

    df_filtered = filter_by_period(df, period)
    stats = get_inbound_outbound_stats(df_filtered)
    answer_stats = get_answer_time_stats(df_filtered, target_seconds=target_seconds, target_pct=target_pct)

    # Rad 1: Sanntids + Kvalitet (prioritert: K "hvor langt unda tidskravet", "totalt inn og ut")
    row1 = st.columns([2, 2])
    with row1[0]:
        st.markdown("**Sanntids**")
        r1a, r1b, r1c, r1d = st.columns(4)
        with r1a: st.metric("Totalt", stats["total"])
        with r1b: st.metric("Inbound", stats["inbound"])
        with r1c: st.metric("Outbound", stats["outbound"])
        with r1d: st.metric("In %", f"{(stats['inbound']/stats['total']*100) if stats['total'] else 0:.1f}%")
    with row1[1]:
        st.markdown("**Kvalitetsindikator**")
        k1, k2 = st.columns(2)
        with k1:
            pct = answer_stats["answer_rate_pct"]
            if answer_stats["status"] == "under":
                st.metric("Svarprosent", f"{pct}%", delta="Under mål", delta_color="inverse")
            else:
                st.metric("Svarprosent", f"{pct}%")
        with k2:
            dev = answer_stats.get("deviation_seconds")
            st.metric("Avvik fra mål", f"+{dev:.0f}s" if dev and answer_stats["status"] == "under" else "OK")

    # Fordeling per funksjon: inn/ut (f.eks. Emergency: 100 inn, 20 ut)
    ct_io = get_calltype_inbound_outbound(df_filtered)
    if not ct_io.empty:
        parts = []
        for ct_name in ct_io.index:
            label = str(ct_name) if pd.notna(ct_name) else "Ukjent"
            inn = int(ct_io.loc[ct_name, True]) if True in ct_io.columns else 0
            ut = int(ct_io.loc[ct_name, False]) if False in ct_io.columns else 0
            parts.append(f"**{label}:** {inn} inn, {ut} ut")
        st.markdown("**Fordeling per funksjon:** " + "  |  ".join(parts))

    # Rad 2: Én kombineret graf Inbound + Outbound (K: "inn mot ut sammen", sparer plass)
    st.markdown("**Trafikk over tid (Inbound vs Outbound)**")
    inbound_df = df_filtered[df_filtered["is_inbound"]]
    outbound_df = df_filtered[~df_filtered["is_inbound"]]
    interval_min = 15 if period in ["15m", "30m", "1h", "2h"] else 60
    if interval_min == 15:
        agg_in = aggregate_by_interval(inbound_df, minutes=15) if not inbound_df.empty else pd.DataFrame()
        agg_out = aggregate_by_interval(outbound_df, minutes=15) if not outbound_df.empty else pd.DataFrame()
        if not agg_in.empty:
            agg_in = agg_in.rename(columns={"interval": "hour"})
        if not agg_out.empty:
            agg_out = agg_out.rename(columns={"interval": "hour"})
    else:
        agg_in = aggregate_by_hour(inbound_df) if not inbound_df.empty else pd.DataFrame()
        agg_out = aggregate_by_hour(outbound_df) if not outbound_df.empty else pd.DataFrame()

    fig_combined = go.Figure()
    if not agg_in.empty:
        fig_combined.add_trace(
            go.Scatter(
                x=agg_in.iloc[:, 0],
                y=agg_in.iloc[:, 1],
                fill="tozeroy",
                name="Inbound",
                line=dict(color=COLORS["accent_green"], width=2),
            )
        )
    if not agg_out.empty:
        fig_combined.add_trace(
            go.Scatter(
                x=agg_out.iloc[:, 0],
                y=agg_out.iloc[:, 1],
                name="Outbound",
                line=dict(color=COLORS["accent_orange"], width=2),
            )
        )
    max_val = 1
    if not agg_in.empty and "count" in agg_in.columns:
        max_val = max(max_val, agg_in["count"].max())
    if not agg_out.empty and "count" in agg_out.columns:
        max_val = max(max_val, agg_out["count"].max())
    yaxis_max = max(max_val * 1.2, 10)
    fig_combined.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=48, r=12, t=4, b=32),
        font=dict(family="Inter", color=COLORS["text_primary"], size=11),
        xaxis=dict(
            gridcolor=COLORS["grid"],
            showgrid=True,
            zeroline=False,
            title=dict(text="Tid", standoff=4),
        ),
        yaxis=dict(
            range=[0, yaxis_max],
            gridcolor=COLORS["grid"],
            fixedrange=True,
            title=dict(text="Anrop (per intervall)", standoff=2),
        ),
        legend=dict(orientation="h", yanchor="bottom", y=1.04, x=0, xanchor="left", font=dict(size=10)),
        height=200,
        hovermode="x unified",
    )
    st.plotly_chart(fig_combined, use_container_width=True)

    HOURLY_FORECAST_HOURS = int(forecast_hours)

    # Rad 3: Prognose - neste N timer (timevis), ingen daglig/langsiktig prognose
    with st.spinner("Kjører prognosemodell..."):
        daily_fc, hourly_fc, training_days_used, hourly_insample_tail = forecast_inbound(
            df, horizon_hours=HOURLY_FORECAST_HOURS, horizon_days=7,
            exclude_covid=exclude_covid,
            add_covid_exog=add_covid_exog,
            training_days=training_days,
            hourly_horizon_hours=HOURLY_FORECAST_HOURS,
            skip_daily_forecast=True,
            region_id="amk_oslo" if use_regional_exog else None,
            use_regional_exogenous=use_regional_exog,
        )

    if not hourly_fc.empty:
        st.markdown(f"**Prognose neste {HOURLY_FORECAST_HOURS} timer**")
        st.caption(
            f"Modellen trener på omtrent {training_days_used} dager med data. "
            "Tid vises i **Europe/Oslo** (norsk vinter-/sommertid). "
            "Bakgrunnsfarge i grafen: grønn = normalt trykk, gul = forhøyet, "
            "rød = høyt trykk sammenlignet med historisk fordeling for samme "
            "ukedag og time (lokal tid)."
        )

        hourly_fc_local = hourly_fc.copy()
        hourly_fc_local["datetime_oslo"] = pd.to_datetime(
            hourly_fc_local["datetime"], utc=True
        ).dt.tz_convert(OSLO_TZ)

        baseline = compute_hourly_baseline(df)
        fc_rows = list(hourly_fc_local.iterrows())[:HOURLY_FORECAST_HOURS]

        fc_cols = st.columns(HOURLY_FORECAST_HOURS + 1)
        for i, (_, row) in enumerate(fc_rows):
            ts_oslo = row["datetime_oslo"]
            time_str = ts_oslo.strftime("%a %H:%M")
            value = float(row["forecast"])
            with fc_cols[i]:
                st.metric(time_str, f"{value:.0f}")
        with fc_cols[HOURLY_FORECAST_HOURS]:
            st.metric("Totalt", f"{hourly_fc['forecast'].sum():.0f}")

        fig_hourly_fc = go.Figure()

        # Design (jf. Prognose.svg): mørk blå bakgrunn, cyan faktisk, gul stiplet modell/prognose,
        # lilla 80 %-bånd kun fremover i tid, hvit vertikal avgrensning ved prognosestart.
        CHART_BG = "#01266A"
        HIST_LINE = "#27D7FF"
        FC_LINE = "#F5FF2E"
        BAND_FILL = "rgba(171, 169, 206, 0.55)"
        DIVIDER = "#FFFFFF"

        LOOKBACK_H = 4
        first_fc_ts = pd.to_datetime(hourly_fc["datetime"].iloc[0], utc=True)

        hourly_ts_chart = prepare_forecast_data(
            df,
            freq="h",
            exclude_covid=exclude_covid,
            add_covid_exog=add_covid_exog,
            training_days=training_days,
            region_id="amk_oslo" if use_regional_exog else None,
            use_regional_exogenous=use_regional_exog,
        )

        hist_x_oslo: list[pd.Timestamp] = []
        hist_y_actual: list[float] = []
        hist_y_model: list[float] = []

        if (
            hourly_insample_tail is not None
            and len(hourly_insample_tail) >= LOOKBACK_H
            and not hourly_ts_chart.empty
        ):
            tail = hourly_insample_tail.iloc[-LOOKBACK_H:]
            ix = tail.index
            if ix.tz is None:
                ix = ix.tz_localize("UTC")
            else:
                ix = ix.tz_convert("UTC")
            act = hourly_ts_chart.reindex(ix)["count"]
            hist_x_oslo = list(ix.tz_convert(OSLO_TZ))
            hist_y_actual = [float(v) if pd.notna(v) else 0.0 for v in act.values]
            hist_y_model = [float(v) for v in tail.values]
        else:
            inbound_113 = df[df["is_inbound"]].copy()
            if "CallTypeText" in inbound_113.columns:
                ct = inbound_113["CallTypeText"].astype(str).str.strip()
                inbound_113 = inbound_113[ct.str.startswith("113")]
            inbound_113["RingingDateTimeUtc"] = pd.to_datetime(
                inbound_113["RingingDateTimeUtc"], utc=True, errors="coerce"
            )
            inbound_113 = inbound_113.dropna(subset=["RingingDateTimeUtc"])
            hist_series = (
                inbound_113.set_index("RingingDateTimeUtc").sort_index().resample("h").size()
            )
            hist_start = first_fc_ts - pd.Timedelta(hours=LOOKBACK_H)
            hist_end = first_fc_ts - pd.Timedelta(hours=1)
            hist_window = hist_series.loc[hist_start:hist_end]
            if not hist_window.empty:
                hix = hist_window.index
                if hix.tz is None:
                    hix = hix.tz_localize("UTC")
                else:
                    hix = hix.tz_convert("UTC")
                hist_x_oslo = list(hix.tz_convert(OSLO_TZ))
                hist_y_actual = [float(v) for v in hist_window.values.astype(float)]

        band_colors = {
            "fc-normal": "rgba(0, 210, 106, 0.18)",
            "fc-elevated": "rgba(243, 156, 18, 0.22)",
            "fc-high": "rgba(255, 71, 87, 0.22)",
        }
        for _, row in fc_rows:
            ts_oslo = row["datetime_oslo"]
            value = float(row["forecast"])
            css_class, _ = classify_forecast_level(value, ts_oslo, baseline)
            fig_hourly_fc.add_vrect(
                x0=ts_oslo - pd.Timedelta(minutes=30),
                x1=ts_oslo + pd.Timedelta(minutes=30),
                fillcolor=band_colors[css_class],
                line_width=0,
                layer="below",
            )

        # 80 %-intervall kun for prognosetimene (ikke historikk-vinduet)
        fig_hourly_fc.add_trace(
            go.Scatter(
                x=pd.concat([hourly_fc_local["datetime_oslo"], hourly_fc_local["datetime_oslo"][::-1]]),
                y=pd.concat([hourly_fc["upper"], hourly_fc["lower"][::-1]]),
                fill="toself",
                fillcolor=BAND_FILL,
                line=dict(color="rgba(0,0,0,0)"),
                name="80 % empirisk intervall",
                legendgroup="band",
            )
        )

        if hist_x_oslo and hist_y_actual:
            hx_a = list(hist_x_oslo)
            hy_a = list(hist_y_actual)
            # Strekk siste observerte verdi horisontalt til «Nå» (prognose starter ved første FC-time).
            if hx_a and t0 > hx_a[-1]:
                hx_a.append(t0)
                hy_a.append(hy_a[-1])
            fig_hourly_fc.add_trace(
                go.Scatter(
                    x=hx_a,
                    y=hy_a,
                    mode="lines+markers",
                    name="Observert (113)",
                    line=dict(color=HIST_LINE, width=3),
                    marker=dict(size=5, color=HIST_LINE),
                )
            )
        if hist_x_oslo and hist_y_model:
            hx_m = list(hist_x_oslo)
            hy_m = list(hist_y_model)
            if hx_m and t0 > hx_m[-1]:
                hx_m.append(t0)
                hy_m.append(hy_m[-1])
            fig_hourly_fc.add_trace(
                go.Scatter(
                    x=hx_m,
                    y=hy_m,
                    mode="lines+markers",
                    name="Modell (in-sample, siste 4 t)",
                    line=dict(color=FC_LINE, width=3, dash="dash"),
                    marker=dict(size=4, color=FC_LINE),
                )
            )

        fig_hourly_fc.add_trace(
            go.Scatter(
                x=list(hourly_fc_local["datetime_oslo"]),
                y=list(hourly_fc["forecast"]),
                mode="lines+markers",
                name=f"Prognose (neste {HOURLY_FORECAST_HOURS} t)",
                line=dict(color=FC_LINE, width=3, dash="dash"),
                marker=dict(size=5, color=FC_LINE),
            )
        )

        t0 = to_oslo_wall_time(first_fc_ts)
        fig_hourly_fc.add_shape(
            type="line",
            x0=t0,
            x1=t0,
            y0=0,
            y1=1,
            yref="paper",
            xref="x",
            line=dict(color=DIVIDER, width=4),
            layer="above",
        )

        fig_hourly_fc.update_layout(
            template="plotly_dark",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor=CHART_BG,
            height=300,
            margin=dict(l=48, r=12, t=40, b=40),
            font=dict(family="Inter", color=COLORS["text_primary"], size=11),
            xaxis=dict(
                gridcolor="rgba(255,255,255,0.12)",
                showgrid=True,
                tickformat="%H:%M",
                title=dict(text="Tid (Europe/Oslo)", standoff=6),
                showspikes=True,
                spikemode="across",
                spikesnap="cursor",
                spikedash="dot",
                spikethickness=1,
                spikecolor="rgba(255,255,255,0.35)",
            ),
            yaxis=dict(
                gridcolor="rgba(255,255,255,0.12)",
                showgrid=True,
                title=dict(text="Anrop/time", standoff=4),
                rangemode="tozero",
                showspikes=False,
            ),
            legend=dict(
                orientation="h", yanchor="bottom", y=1.14, x=0, xanchor="left", font=dict(size=10)
            ),
            hovermode="x unified",
        )
        st.plotly_chart(fig_hourly_fc, use_container_width=True)
        st.caption(
            "Til venstre for den **hvite streken**: observert 113-trafikk (cyan) og modellens "
            "in-sample punkt for samme timer (gul stiplet). Til høyre: SARIMAX-prognose med "
            "**80 % empirisk intervall** (lilla) — kun for fremtidige timer. "
            "Bakgrunnsstripe per prognosetime: grønn/gul/rød sammenlignet med historisk fordeling "
            "for samme lokale ukedag/time. MAE-referanse: **≈ 6,9 anrop/time** på 4 t (sd)."
        )

        with st.expander("Prognose-tabell"):
            hourly_fc_display = hourly_fc_local[
                ["datetime_oslo", "forecast", "lower", "upper"]
            ].copy()
            hourly_fc_display["datetime_oslo"] = hourly_fc_display["datetime_oslo"].dt.strftime(
                "%Y-%m-%d %H:%M"
            )
            hourly_fc_display.columns = ["Tidspunkt (lokal)", "Prognose", "Nedre grense", "Øvre grense"]
            st.dataframe(hourly_fc_display, use_container_width=True, hide_index=True)

        # Modellkvalitet: backtest (valgt horisont)
        with st.expander(f"Modellkvalitet (backtest {HOURLY_FORECAST_HOURS} timer)"):
            hourly_bt = evaluate_hourly_backtest(
                df,
                test_hours=HOURLY_FORECAST_HOURS,
                exclude_covid=exclude_covid,
                region_id="amk_oslo" if use_regional_exog else None,
                use_regional_exogenous=use_regional_exog,
            )
            if hourly_bt.get("model_scores"):
                st.caption(f"SARIMAX — testsett: siste {HOURLY_FORECAST_HOURS} timer av timevis serie")
                for name, scores in hourly_bt["model_scores"].items():
                    mae_s = scores.get("mae", "—")
                    st.text(f"  {name}: MAE {mae_s} (per time)")
                if hourly_bt.get("mae") is not None:
                    st.metric("MAE (SARIMAX)", f"{hourly_bt['mae']:.2f}", help="Gjennomsnittlig absolutt feil per time")
            else:
                st.info("Trenger minst ~4 dager timevis data for backtest.")

        # Måneds-holdout test: N-timers prognose for hver dag i måneden
        with st.expander(f"Måneds-holdout test ({HOURLY_FORECAST_HOURS} timer)"):
            st.caption(
                f"Velg en måned: for hver dag trener modellen på data før, "
                f"prognoserer neste {HOURLY_FORECAST_HOURS} timer, sammenlignes med faktisk."
            )
            df_inbound = df[df["is_inbound"]] if "is_inbound" in df.columns else df
            if not df_inbound.empty and "RingingDateTimeUtc" in df_inbound.columns:
                df_inbound = df_inbound.copy()
                df_inbound["RingingDateTimeUtc"] = pd.to_datetime(df_inbound["RingingDateTimeUtc"], utc=True)
                dt = df_inbound["RingingDateTimeUtc"]
                years = [y for y in sorted(dt.dt.year.unique())
                        if dt[dt.dt.year == y].dt.date.nunique() >= 7]
                if years:
                    col_y, col_m, col_btn = st.columns([1, 1, 2])
                    with col_y:
                        holdout_year = st.selectbox("År", years, key="holdout_year")
                    with col_m:
                        month_names = ["jan", "feb", "mar", "apr", "mai", "jun", "jul", "aug", "sep", "okt", "nov", "des"]
                        holdout_month = st.selectbox("Måned", list(range(1, 13)), format_func=lambda x: month_names[x - 1], key="holdout_month")
                    with col_btn:
                        st.write("")
                        run_holdout = st.button("Kjør holdout-test", key="run_holdout")
                    if run_holdout:
                        with st.spinner(f"Kjører måneds-holdout ({HOURLY_FORECAST_HOURS} timer)..."):
                            holdout = evaluate_month_holdout_hourly(
                                df,
                                year=holdout_year,
                                month=holdout_month,
                                horizon_hours=HOURLY_FORECAST_HOURS,
                                exclude_covid=exclude_covid,
                                region_id="amk_oslo" if use_regional_exog else None,
                                use_regional_exogenous=use_regional_exog,
                            )
                        if holdout.get("error"):
                            st.warning(holdout["error"])
                        elif holdout["mae"] is not None:
                            if holdout.get("model_scores"):
                                st.caption(
                                    f"Holdout: {holdout['month_label']} — SARIMAX, "
                                    f"{HOURLY_FORECAST_HOURS}-timers prognose per UTC-kalenderdøgn (test for hver dag)"
                                )
                                for name, scores in holdout["model_scores"].items():
                                    mae_s = scores.get("mae", "—")
                                    st.text(f"  {name}: MAE {mae_s} (per time)")
                                st.divider()
                            m1, m2 = st.columns(2)
                            with m1:
                                st.metric("MAE (SARIMAX)", f"{holdout['mae']:.2f}", help="Gjennomsnittlig absolutt feil per time")
                            with m2:
                                st.metric("Dager testet", holdout.get("days_tested", "—"))
                else:
                    st.caption("Ingen datoer i data for å velge måned.")
            else:
                st.caption("Trenger inbound-data med RingingDateTimeUtc.")
    else:
        st.info("Trenger minst ~2 dager timevis data for timevis prognose (timevis aggregert).")

    now_str = datetime.now().strftime("%H:%M:%S")
    st.caption(f"Data: {filename} | Oppdatert: {now_str}")

    # Auto-refresh: vent og last siden på nytt
    if refresh_seconds > 0:
        time.sleep(refresh_seconds)
        st.rerun()


if __name__ == "__main__":
    main()
