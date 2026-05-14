"""
Sammenligner MAE (4 t) med og uten regionale eksogener
(vær + trafikk) etter introduksjon av ``fetch_met_weather`` / wx_*.

Kjøres fra prosjektrot::

    .venv/bin/python dashboard/tools/backtest_exog_weather.py

Krever ``dashboard/data/sample_data/`` med sample-filer.
Resultat skrives til ``backtest_exog_compare.json`` i prosjektrot.
"""
from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent.parent
DASH = ROOT / "dashboard"
sys.path.insert(0, str(DASH))

warnings.filterwarnings("ignore")

from data_loader import DEFAULT_CENTRAL_PREFIX, load_amk_data_from_directory
from forecast_model import fit_arima_hourly_short_term, prepare_forecast_data
from regional_exogenous import hourly_exog_columns_for_arima

# Prognosehorisont i timer, antall test-opprinnelser, og treningsvindu
H = 4
N = 12
TRAIN_DAYS = 365


def _mae(a: np.ndarray, b: np.ndarray) -> float:
    """Gjennomsnittlig absolutt feil mellom to arrays."""
    return float(np.mean(np.abs(a - b)))


def _one_origin(
    hourly_ts: pd.DataFrame,
    origin: pd.Timestamp,
    use_regional: bool,
) -> float | None:
    # Hent treningsvinduet: siste TRAIN_DAYS dager frem til og med origin
    train = hourly_ts.loc[
        (hourly_ts.index >= origin - pd.Timedelta(days=TRAIN_DAYS))
        & (hourly_ts.index <= origin)
    ]
    if len(train) < 24 * 30:
        return None
    # Testvindu: H timer etter origin
    test_start = origin + pd.Timedelta(hours=1)
    test_end = test_start + pd.Timedelta(hours=H - 1)
    actual = hourly_ts.loc[
        (hourly_ts.index >= test_start) & (hourly_ts.index <= test_end), "count"
    ]
    if len(actual) < H:
        return None
    y = actual.values[:H]
    exog_cols = hourly_exog_columns_for_arima(train)
    # Fjern regionale eksogener (vær/trafikk) for baseline-kjøringen
    if not use_regional and exog_cols:
        exog_cols = [
            c
            for c in exog_cols
            if c
            not in (
                "wx_temp_c",
                "wx_precip_mm",
                "wx_wind_ms",
                "wx_wind_kmh",
                "wx_slippery",
                "wx_driving_stress",
                "road_incidents_h",
                "tv_flow_idx",
            )
        ]
    # Enkel sti: bruk fit + forecast
    try:
        m = fit_arima_hourly_short_term(train, exog_cols=exog_cols)
        fc = m.get_forecast(steps=H)
        pred = np.maximum(0.0, fc.predicted_mean.values[:H])
    except Exception:
        return None
    return _mae(y, pred)


def main() -> None:
    data_dir = DASH / "data" / "sample_data"
    if not data_dir.exists():
        print("Mangler sample_data — avbryter.")
        return
    print(f"Laster sample data ({DEFAULT_CENTRAL_PREFIX}) …")
    df = load_amk_data_from_directory(data_dir, central_prefix=DEFAULT_CENTRAL_PREFIX)
    df["RingingDateTimeUtc"] = pd.to_datetime(
        df["RingingDateTimeUtc"], utc=True, errors="coerce"
    )
    df = df.dropna(subset=["RingingDateTimeUtc"])

    # Bygg to separate tidsserier: én med og én uten regionale eksogener
    print("Forbereder timevis serie med regionale eksogener (dette kan ta noen min)…")
    ts_wx = prepare_forecast_data(
        df,
        freq="h",
        exclude_covid=False,
        add_covid_exog=True,
        training_days=None,
        region_id="amk_oslo",
        use_regional_exogenous=True,
    )
    ts_base = prepare_forecast_data(
        df,
        freq="h",
        exclude_covid=False,
        add_covid_exog=True,
        training_days=None,
        region_id=None,
        use_regional_exogenous=False,
    )
    if ts_wx.empty or ts_base.empty:
        print("Tom tidsserie.")
        return

    # Velg N tilfeldige test-opprinnelser i siste 45 dager av dataene
    data_end = ts_wx.index.max().floor("h")
    test_end = data_end - pd.Timedelta(hours=H + 1)
    test_start = test_end - pd.Timedelta(days=45)
    rng = np.random.default_rng(43)
    days = pd.date_range(test_start, test_end, freq="D")
    pick = sorted(rng.choice(days, size=min(N, len(days)), replace=False))
    origins = [
        pd.Timestamp(d).replace(hour=10, minute=0, second=0, microsecond=0, tzinfo=pd.UTC)
        for d in pick
    ]

    # Samle MAE-resultater for de to betingelsene
    res_wx: list[float] = []
    res_base: list[float] = []
    for o in origins:
        a = _one_origin(ts_wx, o, use_regional=True)
        b = _one_origin(ts_base, o, use_regional=False)
        if a is not None:
            res_wx.append(a)
        if b is not None:
            res_base.append(b)
        print(f"  origin {o}  MAE med wx={a}  uten={b}")

    out = {
        "n": len(res_wx),
        "mae_4h_with_regional_exog": float(np.mean(res_wx)) if res_wx else None,
        "mae_4h_baseline_exog_only": float(np.mean(res_base)) if res_base else None,
        "std_with": float(np.std(res_wx, ddof=1)) if len(res_wx) > 1 else None,
        "std_without": float(np.std(res_base, ddof=1)) if len(res_base) > 1 else None,
    }
    # Skriv resultat til JSON i prosjektrot
    outp = ROOT / "backtest_exog_compare.json"
    outp.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nLagret {outp}")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()