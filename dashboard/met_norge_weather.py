"""
Timevis vær for SARIMAX-eksogener med MET Norway (api.met.no) for kortsiktig
prognose, Parquet/Pickle-cache for reproduserbarhet, og vektet dekningsområde
(``amk_regions``).

**Frem i tid:** ``Locationforecast/2.0/complete`` (api.met.no) — se
`exogenous_features.fetch_met_norway_regional_forecast`.
**Bak i tid:** Open-Meteo archive per site (ERA5-typisk) med ``wind_speed_unit=ms``;
full MET-historikk for flere stasjoner krever Frost (``FROST_CLIENT_ID``) og er
valgfri utvidelse.

Kolonner: ``wx_temp_c``, ``wx_precip_mm``, ``wx_wind_ms``, ``wx_wind_kmh`` (avledet),
``wx_weather_code``, ``wx_snowfall_cm``, ``wx_slippery``.
"""
from __future__ import annotations

import warnings
from pathlib import Path
from typing import Union, Optional

import numpy as np
import pandas as pd

try:
    import requests
except ImportError:
    requests = None

from amk_regions import get_region

__all__ = ["fetch_met_weather"]


# Returnerer (og oppretter) katalogen for lokal Parquet/Pickle-cache.
def _cache_dir() -> Path:
    d = Path(__file__).resolve().parent / "data" / "weather_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


# Lagrer DataFrame med datetime-indeks som Parquet (fallback: Pickle).
def _save_indexed_df(df: pd.DataFrame, path: Path) -> None:
    path = path.with_suffix(".parquet")
    try:
        df.to_parquet(path, index=True)
    except Exception:
        df.to_pickle(path.with_suffix(".pkl"))


# Laster DataFrame fra Parquet eller Pickle; returnerer None hvis ikke funnet.
def _load_indexed_df(path: Path) -> Optional[pd.DataFrame]:
    p = path
    if not p.exists() and p.with_suffix(".pkl").exists():
        p = p.with_suffix(".pkl")
    if not p.exists():
        return None
    try:
        return pd.read_parquet(p)
    except Exception:
        try:
            return pd.read_pickle(p)
        except Exception:
            return None


# Beregner binær glatte-vegbane-indikator fra temperatur og nedbør.
def _compute_wx_slippery(df: pd.DataFrame) -> np.ndarray:
    t = np.asarray(df["wx_temp_c"], dtype=float)
    p = np.asarray(df.get("wx_precip_mm", np.zeros(len(df))), dtype=float)
    s = None
    if "wx_snowfall_cm" in df.columns:
        s = np.asarray(df["wx_snowfall_cm"], dtype=float)
    w = None
    if "wx_weather_code" in df.columns:
        w = np.asarray(df["wx_weather_code"], dtype=float)
    slip = (t < 2.0) & (p > 0.05)
    if s is not None:
        slip = slip | ((t < 4.0) & (s > 0.0))
    if w is not None:
        snow_ish = ((w >= 71) & (w <= 86)) | (w >= 95)
        slip = slip | (snow_ish & (t < 4.0))
    return slip.astype(np.float64)


# Harmoniserer kolonnennavn og -enheter, og beregner wx_slippery.
def _standardize_weather_columns(d: pd.DataFrame) -> pd.DataFrame:
    if d.empty:
        return d
    out = d.copy()
    if "wx_wind_kmh" in out.columns and "wx_wind_ms" not in out.columns:
        out["wx_wind_ms"] = pd.to_numeric(out["wx_wind_kmh"], errors="coerce") / 3.6
    if "wx_wind_ms" in out.columns and "wx_wind_kmh" not in out.columns:
        out["wx_wind_kmh"] = pd.to_numeric(out["wx_wind_ms"], errors="coerce") * 3.6
    out["wx_wind_ms"] = pd.to_numeric(
        out.get("wx_wind_ms", 0.0), errors="coerce"
    ).fillna(0.0)
    out["wx_wind_kmh"] = out["wx_wind_ms"] * 3.6
    for c in ("wx_temp_c", "wx_precip_mm"):
        if c in out.columns:
            out[c] = pd.to_numeric(out[c], errors="coerce").ffill().bfill()
    out["wx_slippery"] = _compute_wx_slippery(out)
    return out


def fetch_met_weather(
    start: Union[pd.Timestamp, str],
    end: Union[pd.Timestamp, str],
    region_id: str = "amk_oslo",
) -> pd.DataFrame:
    """
    Hent timevis vær for [start, end] (inclusive, time-start, UTC), med
    sammenslåing mot lokal Parquet/Pickle-cache.

    Parameters
    ----------
    start, end : timestamp
        UTC eller naive (tolkes som UTC).
    region_id : str
        Nøkkel i ``amk_regions.REGIONS`` (standard ``amk_oslo`` = vektet østlandsområde).

    Returns
    -------
    DataFrame
        Indeks: UTC per time, kolonner bl.a. ``wx_temp_c``, ``wx_precip_mm``,
        ``wx_wind_ms``, ``wx_slippery``.

    Notes
    -----
    Krever `requests` og satt `MET_USER_AGENT` for fremtidsdeler mot api.met.no.
    Historisk del bruker Open-Meteo archive dersom Frost ikke brukes;
    dermed står faktisk tilsynelatende tydelig i koden og i oppgavteksten.
    """
    if requests is None:
        return pd.DataFrame()

    start = pd.Timestamp(start)
    end = pd.Timestamp(end)
    if start.tzinfo is None:
        start = start.tz_localize("UTC")
    else:
        start = start.tz_convert("UTC")
    if end.tzinfo is None:
        end = end.tz_localize("UTC")
    else:
        end = end.tz_convert("UTC")

    get_region(region_id)  # validate
    need = pd.date_range(start.floor("h"), end.floor("h"), freq="h", tz="UTC")
    if need.empty:
        return pd.DataFrame()

    cache_path = _cache_dir() / f"met_weather_{region_id}.parquet"
    cached = _load_indexed_df(cache_path)
    if cached is not None and not cached.empty:
        if "index" in cached.columns and not isinstance(
            cached.index, pd.DatetimeIndex
        ):
            cached = cached.set_index("index")
        cached.index = pd.to_datetime(cached.index, utc=True)
    else:
        cached = pd.DataFrame()

    if not cached.empty and all(c in cached.columns for c in ("wx_temp_c",)):
        out = cached.reindex(need)
    else:
        out = pd.DataFrame(index=need)
    for c in (
        "wx_temp_c",
        "wx_precip_mm",
        "wx_wind_ms",
        "wx_wind_kmh",
        "wx_weather_code",
        "wx_snowfall_cm",
    ):
        if c not in out.columns:
            out[c] = np.nan
    miss = out.index[out["wx_temp_c"].isna()]
    if len(miss) == 0 and not out["wx_temp_c"].empty:
        out = _standardize_weather_columns(out)
        return out

    t0, t1 = (miss.min(), miss.max()) if len(miss) else (need[0], need[-1])
    now = pd.Timestamp.now(tz="UTC")

    # 1) Historie
    if t0 < now:
        from regional_exogenous import _weighted_om_historic_for_met

        hist_end = min(t1, now.floor("h") - pd.Timedelta(hours=0))
        if t0 < hist_end:
            hdf = _weighted_om_historic_for_met(
                get_region(region_id), t0.floor("h"), hist_end
            )
            if hdf is not None and not hdf.empty:
                hdf = _standardize_weather_columns(hdf)
                out = out.combine_first(hdf)

    # 2) MET (api.met.no) frem / nylig
    still = out.index[out["wx_temp_c"].isna()]
    if len(still) > 0:
        from exogenous_features import fetch_met_norway_regional_forecast

        idx = pd.DatetimeIndex(still, tz="UTC")
        fut = fetch_met_norway_regional_forecast(region_id, idx)
        if not fut.empty:
            fut = fut.reindex(still)
            for c in (
                "wx_temp_c",
                "wx_precip_mm",
                "wx_wind_kmh",
                "wx_wind_ms",
                "wx_weather_code",
                "wx_snowfall_cm",
            ):
                if c in fut.columns:
                    out.loc[still, c] = np.asarray(fut[c], dtype=float)
    out = out.reindex(need)
    out = _standardize_weather_columns(out.ffill().bfill().fillna(0.0))
    if out["wx_temp_c"].isna().any():
        out = out.fillna(0.0)
        warnings.warn("Noe vær mangler; fylt med 0.", RuntimeWarning, stacklevel=2)

    # Oppdater lokal cache med nye data
    try:
        to_save = pd.concat([cached, out]).sort_index()
        to_save = to_save[~to_save.index.duplicated(keep="last")]
        _save_indexed_df(to_save, cache_path)
    except Exception:
        pass
    return out
