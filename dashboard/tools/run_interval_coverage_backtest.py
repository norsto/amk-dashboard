#!/usr/bin/env python3
"""
Empirisk dekningsgrad for det implementerte 80 %-prognoseintervallet (dashboard).

Intervallet bygges som i produksjon: ``_empirical_interval_per_weekday_hour`` —
historiske 10.–90.-persentiler per (ukedag, time) fra treningssnittet, asymmetrisk
spredning rundt SARIMAX-punktprognosen (se ``forecast_model.py``).

Evalueringen følger samme rolling-origin-oppsett som figur-evalueringen
(``run_rolling_eval`` i ``evaluation/figure_metrics.py``): flere
test-opprinnelser, 365 dager trening før hver, 24 timers test per opprinnelse.

Kjør fra prosjektrot (tung — mange SARIMAX-fit; **30 opprinnelser kan lett ta
45–120+ minutter** på vanlig laptop, uten feil — det kommer bare lite utskrift
underveis med mindre du bruker nyere versjon av scriptet med fremdrift):

  python dashboard/tools/run_interval_coverage_backtest.py

Raskere (færre opprinnelser):

  AMK_EVAL_N_ORIGINS=8 python dashboard/tools/run_interval_coverage_backtest.py

JSON (maskinlesbart):

  INTERVAL_COV_JSON=figures/interval_coverage_80.json python dashboard/tools/run_interval_coverage_backtest.py
"""
from __future__ import annotations

import json
import os
import sys
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DASH = ROOT / "dashboard"
DATA_DIR = DASH / "data" / "sample_data"

sys.path.insert(0, str(DASH))
warnings.filterwarnings("ignore", category=UserWarning)

from data_loader import DEFAULT_CENTRAL_PREFIX, load_amk_data_from_directory
from evaluation.figure_metrics import run_rolling_interval_coverage
from forecast_model import prepare_forecast_data


def _json_ready(o: Any) -> Any:
    if isinstance(o, dict):
        return {k: _json_ready(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_json_ready(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return float(o)
    if isinstance(o, (np.integer, int)):
        return int(o)
    return o


def main() -> None:
    n_origins = int(os.environ.get("AMK_EVAL_N_ORIGINS", "30"))
    json_out = os.environ.get("INTERVAL_COV_JSON", "").strip()

    if not DATA_DIR.is_dir():
        print(f"Feil: finner ikke datamappe {DATA_DIR}")
        sys.exit(1)

    print(f"Laster sample data fra {DATA_DIR} …", flush=True)
    df = load_amk_data_from_directory(DATA_DIR, central_prefix=DEFAULT_CENTRAL_PREFIX)
    if df.empty:
        print("Ingen rader lastet.")
        sys.exit(1)
    df["RingingDateTimeUtc"] = pd.to_datetime(df["RingingDateTimeUtc"], utc=True, errors="coerce")
    df = df.dropna(subset=["RingingDateTimeUtc"])

    hourly_ts = prepare_forecast_data(
        df,
        freq="h",
        exclude_covid=True,
        add_covid_exog=False,
        region_id=None,
        use_regional_exogenous=False,
    )

    print(
        f"Kjører dekningsanalyse (n_origins={n_origins}) — forvent lang kjøring "
        f"(typisk ~1–4 min per opprinnelse på laptop; {n_origins} opprinnelser → mange minutter totalt).\n"
        f"Fremdrift per opprinnelse vises under …",
        flush=True,
    )
    cov = run_rolling_interval_coverage(
        hourly_ts,
        n_origins=n_origins,
        last_days=60,
        train_hours=365 * 24,
        test_hours=24,
        region_id=None,
        use_regional=False,
        progress=True,
    )

    p24 = cov["pooled_coverage_all_test_hours"]
    p4 = cov["pooled_coverage_first_4h"]
    n_h = cov["n_forecast_hours_pooled"]
    n_o = cov["n_origins_used"]

    print("\n=== Empirisk dekningsgrad, 80 %-intervall (rolling-origin) ===\n")
    print(
        f"  Opprinnelser med full 24 t test: {n_o}  |  Poolede timeprognoser: {n_h}\n"
        f"  Poolede andel innenfor [nedre, øvre] (alle testtimer):  {100 * p24:.1f} %\n"
        f"  Poolede andel (kun første 4 prognosetimer):            {100 * p4:.1f} %\n"
        f"  Snitt av per-opprinnelse dekningsgrad (24 t):         {100 * cov['mean_per_origin_coverage_24h']:.1f} %\n"
        f"  Nominelt nivå (øvre q − nedre q):                     {100 * cov['nominal_level']:.0f} %\n"
    )
    print(
        "Tekstforslag (lim inn og rund av tall om ønskelig):\n\n"
        "Empirisk dekningsanalyse av det implementerte 80-prosentintervallet over "
        "rolling-origin-backtesten viser en faktisk dekningsgrad på ca. "
        f"{100 * p24:.0f} prosent (poolede observasjoner over {n_o} opprinnelser og {n_h} timeprognoser). "
        f"For de første fire timene er tilsvarende tall ca. {100 * p4:.0f} prosent. "
        "Intervallet er bygd som empiriske persentiler per ukedag og time rundt SARIMAX-punktprognosen, "
        "jf. forecast_model._empirical_interval_per_weekday_hour.\n"
    )

    if json_out:
        outp = Path(json_out)
        outp.parent.mkdir(parents=True, exist_ok=True)
        outp.write_text(json.dumps(_json_ready(cov), indent=2), encoding="utf-8")
        print(f"Skrev {outp.resolve()}", flush=True)


if __name__ == "__main__":
    main()