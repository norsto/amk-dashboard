"""
Reproduserbar evaluering for figurer 9–11 (timevis 113-serie).

- **Figur 10 / tabell:** rolling-origin med flere test-opprinnelser; MAE og
  standardavvik over opprinnelser per horisont (2/4/8/24 t) for naive,
  sesong-naive, klimatologi og SARIMAX — samme byggeklosser som
  ``forecast_model`` (365 t siste treningstimer før hver opprinnelse).
- **Figur 11:** samme 4-timers SARIMAX-feil gruppert etter time på døgnet
  når testen *starter* (dag / natt / kveld).
- **Figur 9:** for ulike treningsvinduer (dager) tas gjennomsnittlig 4-t MAE
  (SARIMAX) over de samme opprinnelsene + gjennomsnittlig fit-tid.

Resultat caches som JSON (standard: ``figures/eval_results.json``).
Kjør: ``python dashboard/tools/run_figure_eval.py`` fra prosjektrot.

Empirisk **dekningsgrad** for 80 %-intervallet (samme rolling-oppsett):
``python dashboard/tools/run_interval_coverage_backtest.py``.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

# Prognosehorisonter (timer) som evalueres — tilsvarer figur 10 i rapporten
HORIZONS = (2, 4, 8, 24)
# Modellnavn i visningsrekkefølge (brukes som radindeks i resultat-DataFrames)
MODEL_ROWS_NO = [
    "Siste time gjentatt",
    "Samme tid forrige uke",
    "Snitt for ukedag og time",
    "Vår modell (SARIMAX)",
]
# Tidssegmenter for MAE-analyse etter tidspunkt (figur 11)
SEGMENTS = (
    ("Dag (6–17)", lambda h: 6 <= h <= 17),
    ("Natt (0–5)", lambda h: 0 <= h <= 5),
    ("Kveld (18–23)", lambda h: 18 <= h <= 23),
)


def _ensure_utc(ts: pd.Timestamp) -> pd.Timestamp:
    t = pd.Timestamp(ts)
    if t.tzinfo is None:
        return t.tz_localize("UTC")
    return t.tz_convert("UTC")


def _pick_origins(
    idx: pd.DatetimeIndex,
    *,
    n_origins: int,
    last_days: int,
    cycle_hours: tuple[int, ...] = (4, 10, 16, 22),
    test_hours: int = 24,
) -> list[pd.Timestamp]:
    """Siste treningstidspunkt T per opprinnelse; test er T+1h … T+test_hours."""
    # Finn alle hele timer i testvinduet og velg n_origins jevnt fordelt
    ix = pd.DatetimeIndex(sorted(idx.unique())).sort_values()
    hi = ix.max() - pd.Timedelta(hours=test_hours)
    lo = hi - pd.Timedelta(days=last_days)
    cand = [t for t in ix if lo <= t <= hi and t.hour in cycle_hours and t.minute == 0]
    if len(cand) < n_origins:
        cand = [t for t in ix if lo <= t <= hi and t.minute == 0]
    cand = sorted(set(cand))
    if not cand:
        return []
    if len(cand) <= n_origins:
        return [_ensure_utc(t) for t in cand]
    step = len(cand) / n_origins
    out = [cand[int((i + 0.5) * step)] for i in range(n_origins)]
    return [_ensure_utc(t) for t in out]


def _train_tail(hourly_ts: pd.DataFrame, T: pd.Timestamp, train_hours: int) -> pd.DataFrame:
    """Henter de siste train_hours timene av historikken opp til og med T."""
    sub = hourly_ts.loc[:T]
    return sub.tail(train_hours).copy()


def _test_index(T: pd.Timestamp, test_hours: int) -> pd.DatetimeIndex:
    """Returnerer tidsindeksen for testperioden: T+1h … T+test_hours."""
    return pd.date_range(T + pd.Timedelta(hours=1), periods=test_hours, freq="h", tz="UTC")


# Basislinje-modeller

def _baselines(train: pd.DataFrame, test_idx: pd.DatetimeIndex) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    # Naiv: gjenta siste observerte verdi
    naive = np.full(len(test_idx), float(train["count"].iloc[-1]), dtype=float)
    # Sesongnaiv: verdi fra tilsvarende time forrige uke
    seas = np.empty(len(test_idx), dtype=float)
    for i, t in enumerate(test_idx):
        past = t - pd.Timedelta(days=7)
        if past in train.index:
            seas[i] = float(train.loc[past, "count"])
        else:
            sl = train.loc[:past]
            seas[i] = float(sl["count"].iloc[-1]) if len(sl) else float(train["count"].mean())
    # Klimatologi: historisk gjennomsnitt per (ukedag, time)
    th = train.copy()
    th["wd"] = th.index.weekday
    th["hr"] = th.index.hour
    prof = th.groupby(["wd", "hr"], observed=False)["count"].mean()
    clim_list: list[float] = []
    for t in test_idx:
        key = (int(t.dayofweek), int(t.hour))
        try:
            clim_list.append(float(prof.loc[key]))
        except (KeyError, TypeError):
            clim_list.append(float(train["count"].mean()))
    clim = np.array(clim_list, dtype=float)
    return naive, seas, clim


# SARIMAX-prognose (intern)

def _sarimax_forecast(
    train: pd.DataFrame,
    test_idx: pd.DatetimeIndex,
    *,
    region_id: Optional[str],
    use_regional: bool,
) -> Optional[np.ndarray]:
    from forecast_model import (
        _build_hourly_future_exog_frame,
        _finalize_hourly_exog_for_forecast,
        _training_hourly_exog_column_list,
        fit_arima_hourly_short_term,
    )

    try:
        exog_cols = _training_hourly_exog_column_list(train)
        model = fit_arima_hourly_short_term(train, exog_cols=exog_cols)
        future_df = _build_hourly_future_exog_frame(
            test_idx, train, exog_cols, region_id, use_regional
        )
        exog_f = _finalize_hourly_exog_for_forecast(future_df, train, exog_cols)
        pred = model.get_forecast(steps=len(test_idx), exog=exog_f)
        return np.maximum(0.0, pred.predicted_mean.values.astype(float))
    except Exception:
        return None


def _mae_by_horizon(actual: np.ndarray, pred: np.ndarray) -> dict[int, float]:
    """Beregner MAE for hvert av de definerte horisontene (HORIZONS)."""
    out = {}
    for h in HORIZONS:
        if len(actual) >= h:
            out[h] = float(np.mean(np.abs(actual[:h] - pred[:h])))
    return out


# Rolling-origin evaluering

def run_rolling_eval(
    hourly_ts: pd.DataFrame,
    *,
    n_origins: int = 30,
    last_days: int = 60,
    train_hours: int = 365 * 24,
    test_hours: int = 24,
    region_id: Optional[str] = None,
    use_regional: bool = False,
) -> dict[str, Any]:
    """
    Kjør rolling-origin-aktig evaluering (én SARIMAX-fit per opprinnelse).

    Returns
    -------
    dict
        Nøkler ``horizon_mae_mean``, ``horizon_mae_std`` (modell x horisont),
        ``time_of_day`` (liste dicts), ``meta``.
    """
    if hourly_ts is None or len(hourly_ts) < train_hours + test_hours + 48:
        raise ValueError("For lite timevis data til evaluering.")

    origins = _pick_origins(
        hourly_ts.index,
        n_origins=n_origins,
        last_days=last_days,
        test_hours=test_hours,
    )
    if len(origins) < 5:
        raise ValueError(f"For få gyldige test-opprinnelser ({len(origins)}).")

    # Samle MAE-verdier per (horisont, modell) og per tidssegment
    per_h: dict[int, dict[str, list[float]]] = {h: {m: [] for m in MODEL_ROWS_NO} for h in HORIZONS}
    mae4_by_segment: dict[str, list[float]] = {s[0]: [] for s in SEGMENTS}

    used = 0
    # Hovedløkke: én SARIMAX-fit per opprinnelse
    for T in origins:
        train = _train_tail(hourly_ts, T, train_hours)
        if len(train) < 168:
            continue
        test_idx = _test_index(T, test_hours)
        if not test_idx.isin(hourly_ts.index).all():
            continue
        actual = hourly_ts.reindex(test_idx)["count"].astype(float).values
        naive, seas, clim = _baselines(train, test_idx)
        sar = _sarimax_forecast(train, test_idx, region_id=region_id, use_regional=use_regional)
        if sar is None:
            continue
        preds = {
            MODEL_ROWS_NO[0]: naive,
            MODEL_ROWS_NO[1]: seas,
            MODEL_ROWS_NO[2]: clim,
            MODEL_ROWS_NO[3]: sar,
        }
        for name, pr in preds.items():
            mh = _mae_by_horizon(actual, pr)
            for h, v in mh.items():
                per_h[h][name].append(v)
        mae4 = float(np.mean(np.abs(actual[:4] - sar[:4])))
        start_h = int((T + pd.Timedelta(hours=1)).hour)
        for seg_name, pred_h in SEGMENTS:
            if pred_h(start_h):
                mae4_by_segment[seg_name].append(mae4)
                break
        used += 1

    if used < 5:
        raise ValueError(f"For få vellykkede opprinnelser ({used}).")

    mean_rows = []
    std_rows = []
    for name in MODEL_ROWS_NO:
        mr = [float(np.mean(per_h[h][name])) if per_h[h][name] else float("nan") for h in HORIZONS]
        sr = [float(np.std(per_h[h][name], ddof=1)) if len(per_h[h][name]) > 1 else 0.0 for h in HORIZONS]
        mean_rows.append(mr)
        std_rows.append(sr)

    order_names = [s[0] for s in SEGMENTS]
    tod_out: list[dict[str, Any]] = []
    for seg_name in order_names:
        vals = mae4_by_segment.get(seg_name, [])
        if vals:
            tod_out.append({"segment": seg_name, "mae": float(np.mean(vals)), "n": len(vals)})

    return {
        "horizon_mae_mean": {
            name: {str(h): mean_rows[i][j] for j, h in enumerate(HORIZONS)}
            for i, name in enumerate(MODEL_ROWS_NO)
        },
        "horizon_mae_std": {
            name: {str(h): std_rows[i][j] for j, h in enumerate(HORIZONS)}
            for i, name in enumerate(MODEL_ROWS_NO)
        },
        "time_of_day": tod_out,
        "meta": {
            "origins_requested": len(origins),
            "origins_used": used,
            "train_hours": train_hours,
            "test_hours": test_hours,
            "last_days": last_days,
            "use_regional": use_regional,
        },
    }


# Dekningsgrad-evaluering

def run_rolling_interval_coverage(
    hourly_ts: pd.DataFrame,
    *,
    n_origins: int = 30,
    last_days: int = 60,
    train_hours: int = 365 * 24,
    test_hours: int = 24,
    region_id: Optional[str] = None,
    use_regional: bool = False,
    lower_q: float = 0.10,
    upper_q: float = 0.90,
    progress: bool = False,
) -> dict[str, Any]:
    """
    Empirisk dekningsgrad for det implementerte 80 %-intervallet (10–90-persentiler
    per ukedag/time fra *treningssnittet*, lagt rundt SARIMAX-punktprognosen —
    samme som ``_empirical_interval_per_weekday_hour`` i produksjon).

    Samme opprinnelser og rullerende oppsett som ``run_rolling_eval`` (én ny fit
    per opprinnelse, test på neste ``test_hours``).

    Parameters
    ----------
    progress
        Hvis True: skriv én linje per opprinnelse (før/etter SARIMAX) til stdout.
    """
    from forecast_model import _empirical_interval_per_weekday_hour

    if hourly_ts is None or len(hourly_ts) < train_hours + test_hours + 48:
        raise ValueError("For lite timevis data til evaluering.")

    origins = _pick_origins(
        hourly_ts.index,
        n_origins=n_origins,
        last_days=last_days,
        test_hours=test_hours,
    )
    if len(origins) < 5:
        raise ValueError(f"For få gyldige test-opprinnelser ({len(origins)}).")

    # Samle inn/utenfor-booleans på tvers av alle opprinnelser og timer
    inside_all: list[bool] = []
    inside_4: list[bool] = []
    inside_8: list[bool] = []
    per_origin_cov: list[float] = []
    used = 0

    for k, T in enumerate(origins, start=1):
        train = _train_tail(hourly_ts, T, train_hours)
        if len(train) < 168:
            continue
        test_idx = _test_index(T, test_hours)
        if not test_idx.isin(hourly_ts.index).all():
            continue
        actual = hourly_ts.reindex(test_idx)["count"].astype(float).values
        if progress:
            t0 = time.perf_counter()
            print(
                f"  [{k}/{len(origins)}] SARIMAX-fit (trening slutt {T}) …",
                flush=True,
            )
        sar = _sarimax_forecast(train, test_idx, region_id=region_id, use_regional=use_regional)
        if sar is None or len(sar) < test_hours:
            if progress:
                print("    → hoppet over (ingen prognose)", flush=True)
            continue
        lower, upper = _empirical_interval_per_weekday_hour(
            train, test_idx, sar, lower_q=lower_q, upper_q=upper_q
        )
        inside = (actual >= lower) & (actual <= upper)
        inside_all.extend(bool(x) for x in inside)
        if len(inside) >= 4:
            inside_4.extend(bool(x) for x in inside[:4])
        if len(inside) >= 8:
            inside_8.extend(bool(x) for x in inside[:8])
        per_origin_cov.append(float(np.mean(inside)))
        used += 1
        if progress:
            dt = time.perf_counter() - t0
            cov_here = 100.0 * float(np.mean(inside))
            print(
                f"    → ferdig på {dt:.0f} s | dekn. denne oppr.: {cov_here:.1f} % ({used}. vellykkede)",
                flush=True,
            )

    if used < 5:
        raise ValueError(f"For få vellykkede opprinnelser ({used}).")

    def _pct(x: list[bool]) -> float:
        return float(np.mean(x)) if x else float("nan")

    return {
        "nominal_level": upper_q - lower_q,
        "lower_q": lower_q,
        "upper_q": upper_q,
        "pooled_coverage_all_test_hours": _pct(inside_all),
        "pooled_coverage_first_4h": _pct(inside_4),
        "pooled_coverage_first_8h": _pct(inside_8),
        "mean_per_origin_coverage_24h": float(np.mean(per_origin_cov)),
        "n_forecast_hours_pooled": len(inside_all),
        "n_origins_used": used,
        "meta": {
            "origins_requested": len(origins),
            "train_hours": train_hours,
            "test_hours": test_hours,
            "last_days": last_days,
            "use_regional": use_regional,
        },
    }


# Treningsvindu-sensitivitet

def run_training_window_sensitivity(
    hourly_ts: pd.DataFrame,
    origins: list[pd.Timestamp],
    *,
    day_grid: tuple[int, ...] = (180, 365, 730, 1095),
    test_hours: int = 4,
    region_id: Optional[str] = None,
    use_regional: bool = False,
) -> list[dict[str, Any]]:
    """Gjennomsnitt 4-t MAE (SARIMAX) per treningsvindu (timer) over ``origins``."""
    max_days = int(len(hourly_ts) // 24) - 2
    days_list = sorted(set(d for d in day_grid if d <= max_days))
    if max_days not in days_list and max_days >= 180:
        days_list.append(max_days)
    days_list = sorted(set(days_list))

    rows: list[dict[str, Any]] = []
    for days in days_list:
        th = days * 24
        maes: list[float] = []
        fit_secs: list[float] = []
        for T in origins:
            train = _train_tail(hourly_ts, T, th)
            if len(train) < 168:
                continue
            test_idx = _test_index(T, test_hours)
            if not test_idx.isin(hourly_ts.index).all():
                continue
            actual = hourly_ts.reindex(test_idx)["count"].astype(float).values
            t0 = time.perf_counter()
            sar = _sarimax_forecast(train, test_idx, region_id=region_id, use_regional=use_regional)
            elapsed = time.perf_counter() - t0
            if sar is None or len(sar) < test_hours:
                continue
            fit_secs.append(elapsed)
            maes.append(float(np.mean(np.abs(actual[:test_hours] - sar[:test_hours]))))
        if maes:
            rows.append(
                {
                    "days": days,
                    "hours": th,
                    "mae": float(np.mean(maes)),
                    "fit_sec": float(np.mean(fit_secs)) if fit_secs else 0.0,
                    "n": len(maes),
                }
            )
    return rows


# Hoved-bundle (kjøres fra run_figure_eval.py)

def compute_full_bundle(
    df: pd.DataFrame,
    *,
    n_origins: int = 30,
    region_id: Optional[str] = None,
    use_regional: bool = False,
) -> dict[str, Any]:
    """Last rådata → timevis serie (som dashboard) → eval + sensitivitet."""
    from forecast_model import prepare_forecast_data

    hourly_ts = prepare_forecast_data(
        df,
        freq="h",
        exclude_covid=True,
        add_covid_exog=False,
        region_id=region_id if use_regional else None,
        use_regional_exogenous=use_regional,
    )
    if hourly_ts is None or len(hourly_ts) < 365 * 24 + 48:
        raise ValueError("For lite timevis historikk etter prepare_forecast_data.")

    roll = run_rolling_eval(
        hourly_ts,
        n_origins=n_origins,
        last_days=60,
        train_hours=365 * 24,
        test_hours=24,
        region_id=region_id,
        use_regional=use_regional,
    )
    origins = _pick_origins(
        hourly_ts.index,
        n_origins=n_origins,
        last_days=60,
        test_hours=24,
    )
    sens = run_training_window_sensitivity(
        hourly_ts,
        origins,
        test_hours=4,
        region_id=region_id,
        use_regional=use_regional,
    )
    out: dict[str, Any] = {
        "horizons": list(HORIZONS),
        "model_rows": MODEL_ROWS_NO,
        "horizon_mae_mean": roll["horizon_mae_mean"],
        "horizon_mae_std": roll["horizon_mae_std"],
        "time_of_day": roll["time_of_day"],
        "training_window_sensitivity": sens,
        "meta": roll["meta"],
    }
    out["generated_utc"] = datetime.now(timezone.utc).isoformat()
    return out


def default_eval_json_path(root: Path) -> Path:
    return root / "figures" / "eval_results.json"


# Serialisering og konvertering 

def bundle_to_horizon_frames(bundle: dict[str, Any]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Konverter JSON-bundle til DataFrames som figurer forventer."""
    hs = [int(x) for x in bundle["horizons"]]
    mean_d = {h: [] for h in hs}
    std_d = {h: [] for h in hs}
    for name in bundle["model_rows"]:
        for h in hs:
            mean_d[h].append(bundle["horizon_mae_mean"][name][str(h)])
            std_d[h].append(bundle["horizon_mae_std"][name][str(h)])
    mean_df = pd.DataFrame(mean_d, index=bundle["model_rows"])
    mean_df.columns = hs
    std_df = pd.DataFrame(std_d, index=bundle["model_rows"])
    std_df.columns = hs
    return mean_df, std_df


def save_bundle(path: Path, bundle: dict[str, Any]) -> None:
    """Lagrer bundle-dict til JSON med numpy-type-konvertering."""
    path.parent.mkdir(parents=True, exist_ok=True)

    def _conv(o: Any) -> Any:
        if isinstance(o, (np.floating, np.integer)):
            return float(o) if isinstance(o, np.floating) else int(o)
        if isinstance(o, dict):
            return {k: _conv(v) for k, v in o.items()}
        if isinstance(o, list):
            return [_conv(v) for v in o]
        return o

    path.write_text(json.dumps(_conv(bundle), indent=2), encoding="utf-8")


def load_bundle(path: Path) -> dict[str, Any]:
    """Laster bundle fra JSON-fil."""
    return json.loads(path.read_text(encoding="utf-8"))