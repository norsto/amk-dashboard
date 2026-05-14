"""
Regionavgrenset vær- og vei-data for SARIMAX/ARIMA.

- Vær prognose: MET Norway Locationforecast (vektet snitt), ellers Open-Meteo forecast.
- Vær historikk: Open-Meteo archive (cache). Valgfri Frost (FROST_CLIENT_ID) via exogenous_features.
- Trafikk: Statens vegvesen Trafikkdata (GraphQL), normalisert indeks tv_flow_idx innen road_bbox + fylke.
- Vei: valgfri CSV road_incidents_h + kjøreforhold-proxy (wx_driving_stress).

Sett MET_USER_AGENT og eventuelt FROST_CLIENT_ID i miljøvariabler for API-vilkår.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import List, Optional

import numpy as np
import pandas as pd

try:
    import requests
except ImportError:
    requests = None

from amk_regions import AMKRegion, get_region

OPEN_METEO_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
OPEN_METEO_FORECAST = "https://api.open-meteo.com/v1/forecast"
DEFAULT_HEADERS = {
    "User-Agent": "AMKDashboard/1.0 (student prototype; regional weather)",
}

HOURLY_VARS = "temperature_2m,precipitation,wind_speed_10m,weather_code,snowfall"


# Returnerer (og oppretter) katalogen for regional cache.
def _cache_dir() -> Path:
    dashboard = Path(__file__).resolve().parent
    d = dashboard / "data" / "regional_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


# Kjøreforholds-indeks

def _wmo_driving_stress(
    weather_code: np.ndarray,
    precip_mm: np.ndarray,
    snowfall_cm: np.ndarray,
) -> np.ndarray:
    """
    Enkel 0–1 indeks for vanskelige kjøreforhold fra vær (ikke trafikkulykker).
    WMO weather_code: https://open-meteo.com/en/docs
    """
    wc = np.asarray(weather_code, dtype=float)
    pr = np.asarray(precip_mm, dtype=float)
    sn = np.asarray(snowfall_cm, dtype=float)
    stress = np.zeros_like(wc, dtype=float)
    rainish = (wc >= 51) & (wc <= 67)
    stress += np.where(rainish, 0.25, 0.0)
    stress += np.clip(pr / 5.0, 0, 0.35)
    snowish = ((wc >= 71) & (wc <= 77)) | (wc == 85) | (wc == 86) | (wc >= 95)
    stress += np.where(snowish, 0.35, 0.0)
    stress += np.clip(sn / 3.0, 0, 0.35)
    stress += np.where(wc >= 95, 0.2, 0.0)
    return np.clip(stress, 0.0, 1.0)


# Parser Open-Meteo hourly-svar til en tidsindeksert DataFrame
def _parse_hourly_response(data: dict) -> pd.DataFrame:
    h = data.get("hourly") or {}
    times = h.get("time")
    if not times:
        return pd.DataFrame()
    idx = pd.to_datetime(times, utc=True)
    df = pd.DataFrame(index=idx)
    df["temperature_2m"] = h.get("temperature_2m", [np.nan] * len(idx))
    df["precipitation"] = h.get("precipitation", [0.0] * len(idx))
    df["wind_speed_10m"] = h.get("wind_speed_10m", [0.0] * len(idx))
    df["weather_code"] = h.get("weather_code", [0.0] * len(idx))
    sf = h.get("snowfall", [0.0] * len(idx))
    df["snowfall"] = sf
    return df.sort_index()


# Henter ett kalenderår (eller del av det) fra Open-Meteo archive-API.
def _fetch_archive_chunk(lat: float, lon: float, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    if requests is None:
        return pd.DataFrame()
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start.strftime("%Y-%m-%d"),
        "end_date": end.strftime("%Y-%m-%d"),
        "hourly": HOURLY_VARS,
        "timezone": "UTC",
        "wind_speed_unit": "ms",  # m/s (konsistens med wx_wind_ms for MET)
    }
    try:
        r = requests.get(OPEN_METEO_ARCHIVE, params=params, headers=DEFAULT_HEADERS, timeout=60)
        r.raise_for_status()
        return _parse_hourly_response(r.json())
    except Exception:
        return pd.DataFrame()


# Open-Meteo vekted regionalt vær

def _weighted_regional_weather(region: AMKRegion, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """Vektet snitt over alle vær-stasjoner i regionen."""
    if not region.sites:
        return pd.DataFrame()

    wsum = sum(s.weight for s in region.sites)
    acc: Optional[pd.DataFrame] = None
    for site in region.sites:
        # Chunk år for å unngå for store svar
        chunks = []
        y0, y1 = start.year, end.year
        for year in range(y0, y1 + 1):
            chunk_start = max(start, pd.Timestamp(year=year, month=1, day=1, tz="UTC"))
            chunk_end = min(end, pd.Timestamp(year=year, month=12, day=31, hour=23, tz="UTC"))
            if chunk_start > chunk_end:
                continue
            df = _fetch_archive_chunk(site.lat, site.lon, chunk_start, chunk_end)
            if not df.empty:
                chunks.append(df)
        if not chunks:
            continue
        site_df = pd.concat(chunks).sort_index()
        site_df = site_df * (site.weight / wsum)
        acc = site_df if acc is None else acc.add(site_df, fill_value=0.0)

    return acc if acc is not None else pd.DataFrame()


# Alias av _weighted_regional_weather med wx_*-kolonnenavn for MET-integrasjon
def _weighted_om_historic_for_met(region: AMKRegion, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """
    Samme vektede Open-Meteo-arkiv som _weighted_regional_weather, men omdøpt til
    wx_* med vind i m/s (for SARIMAX og ``met_norge_weather``).
    """
    raw = _weighted_regional_weather(region, start, end)
    if raw.empty:
        return raw
    wx = raw.rename(
        columns={
            "temperature_2m": "wx_temp_c",
            "precipitation": "wx_precip_mm",
            "wind_speed_10m": "wx_wind_ms",
            "weather_code": "wx_weather_code",
            "snowfall": "wx_snowfall_cm",
        }
    )
    wx["wx_wind_kmh"] = wx["wx_wind_ms"] * 3.6
    wx["wx_driving_stress"] = _wmo_driving_stress(
        np.asarray(wx["wx_weather_code"], dtype=float),
        np.asarray(wx["wx_precip_mm"], dtype=float),
        np.asarray(wx["wx_snowfall_cm"], dtype=float),
    )
    return wx


# Laster regional cache fra CSV; returnerer None hvis ikke funnet
def _load_cache(path: Path) -> Optional[pd.DataFrame]:
    if not path.exists():
        return None
    try:
        raw = pd.read_csv(path, parse_dates=["index"])
        raw = raw.set_index("index")
        raw.index = pd.to_datetime(raw.index, utc=True)
        return raw
    except Exception:
        return None


# Lagrer regional DataFrame til CSV med datetime-indeks
def _save_cache(path: Path, df: pd.DataFrame) -> None:
    out = df.copy()
    out.insert(0, "index", pd.DatetimeIndex(df.index))
    out.to_csv(path, index=False)


# Beregner px_slippery som en pandas Series for en wx-DataFrame
def _wx_slippery_series(wx: pd.DataFrame) -> pd.Series:
    t = np.asarray(wx["wx_temp_c"], dtype=float) if "wx_temp_c" in wx.columns else np.zeros(len(wx))
    p = (
        np.asarray(wx["wx_precip_mm"], dtype=float)
        if "wx_precip_mm" in wx.columns
        else np.zeros(len(wx))
    )
    s = (
        np.asarray(wx["wx_snowfall_cm"], dtype=float)
        if "wx_snowfall_cm" in wx.columns
        else None
    )
    w = (
        np.asarray(wx["wx_weather_code"], dtype=float)
        if "wx_weather_code" in wx.columns
        else None
    )
    slip = (t < 2.0) & (p > 0.05)
    if s is not None:
        slip = slip | ((t < 4.0) & (s > 0.0))
    if w is not None:
        snow_ish = ((w >= 71) & (w <= 86)) | (w >= 95)
        slip = slip | (snow_ish & (t < 4.0))
    return pd.Series(np.asarray(slip, dtype=np.float64), index=wx.index, name="wx_slippery")


# Historisk vær

def fetch_regional_weather_history(region_id: str, index: pd.DatetimeIndex) -> pd.DataFrame:
    """
    Henter historisk timevær for regionen, alignet med index (UTC).

    Prioritet: ``met_norge_weather.fetch_met_weather`` (Parquet + MET/OME),
    deretter eldre CSV-cache / Open-Meteo vektet snitt.
    """
    if index.empty:
        return pd.DataFrame()
    region = get_region(region_id)
    start = (
        pd.Timestamp(index.min()).tz_convert("UTC")
        if index.tz
        else pd.Timestamp(index.min(), tz="UTC")
    )
    end = (
        pd.Timestamp(index.max()).tz_convert("UTC")
        if index.tz
        else pd.Timestamp(index.max(), tz="UTC")
    )
    start_d = start.strftime("%Y-%m-%d")
    end_d = end.strftime("%Y-%m-%d")
    key = hashlib.sha256(f"{region_id}|{start_d}|{end_d}".encode()).hexdigest()[:20]
    cache_path = _cache_dir() / f"{region_id}_weather_{start_d}_{end_d}_{key}.csv"
    target = (
        pd.DatetimeIndex(index).tz_convert("UTC")
        if index.tz
        else pd.DatetimeIndex(index, tz="UTC")
    )
    t_floor = target.floor("h")

    # 1) Hovedløp: met_norge_weather (reproduserbar Parquet-cache)
    try:
        from met_norge_weather import fetch_met_weather

        wx = fetch_met_weather(start, end, region_id=region_id)
    except Exception:
        wx = pd.DataFrame()
    if not wx.empty and "wx_temp_c" in wx.columns and wx["wx_temp_c"].notna().any():
        if "wx_driving_stress" not in wx.columns and "wx_weather_code" in wx.columns:
            wx = wx.copy()
            wx["wx_driving_stress"] = _wmo_driving_stress(
                np.asarray(wx["wx_weather_code"], dtype=float),
                np.asarray(wx["wx_precip_mm"], dtype=float),
                np.asarray(wx.get("wx_snowfall_cm", 0.0), dtype=float),
            )
        if "wx_slippery" not in wx.columns:
            wx = wx.copy()
            wx["wx_slippery"] = _wx_slippery_series(wx)
        return wx.reindex(t_floor).ffill().bfill()

    # 2) Etablert CSV / Open-Meteo-lesing (bakoverkompat)
    cached = _load_cache(cache_path)
    if cached is not None and len(cached) > 0:
        wx = cached
        if wx.index.tz is None:
            wx.index = pd.to_datetime(wx.index, utc=True)
    else:
        wx = _weighted_om_historic_for_met(region, start, end)
        if wx.empty:
            return pd.DataFrame()
        try:
            _save_cache(cache_path, wx)
        except Exception:
            pass
    if "wx_slippery" not in wx.columns:
        wx = wx.copy()
        wx["wx_slippery"] = _wx_slippery_series(wx)
    if "wx_wind_kmh" not in wx.columns and "wx_wind_ms" in wx.columns:
        wx = wx.copy()
        wx["wx_wind_kmh"] = wx["wx_wind_ms"] * 3.6
    if "wx_temp_c" not in wx.columns and "temperature_2m" in wx.columns:
        wx = wx.rename(
            columns={
                "temperature_2m": "wx_temp_c",
                "precipitation": "wx_precip_mm",
                "wind_speed_10m": "wx_wind_ms",
                "weather_code": "wx_weather_code",
                "snowfall": "wx_snowfall_cm",
            }
        )
        if "wx_wind_ms" in wx.columns:
            wx["wx_wind_kmh"] = wx["wx_wind_ms"] * 3.6
    if "wx_driving_stress" not in wx.columns and "wx_weather_code" in wx.columns:
        wx = wx.copy()
        wx["wx_driving_stress"] = _wmo_driving_stress(
            np.asarray(wx["wx_weather_code"], dtype=float),
            np.asarray(wx["wx_precip_mm"], dtype=float),
            np.asarray(wx.get("wx_snowfall_cm", 0.0), dtype=float),
        )

    wx = wx.reindex(
        pd.date_range(start=start.floor("h"), end=end.floor("h"), freq="h", tz="UTC")
    )
    wx = wx.interpolate(limit_direction="both")
    wx = wx.ffill().bfill()
    aligned = wx.reindex(t_floor)
    return aligned.ffill().bfill()


# Prognose-vær

def fetch_regional_weather_forecast(region_id: str, future_hours: pd.DatetimeIndex) -> pd.DataFrame:
    """Prognose timevær (vektet snitt) for kommende timer — primært MET Norway, ellers Open-Meteo."""
    if future_hours.empty or requests is None:
        return pd.DataFrame()
    fh = pd.DatetimeIndex(future_hours).tz_convert("UTC") if future_hours.tz else pd.DatetimeIndex(future_hours, tz="UTC")

    try:
        from exogenous_features import fetch_met_norway_regional_forecast

        met = fetch_met_norway_regional_forecast(region_id, fh)
    except Exception:
        met = pd.DataFrame()

    if not met.empty and "wx_temp_c" in met.columns:
        met = met.copy()
        met["wx_weather_code"] = met.get("wx_weather_code", 0.0)
        met["wx_snowfall_cm"] = met.get("wx_snowfall_cm", 0.0)
        if "wx_wind_kmh" not in met.columns:
            met["wx_wind_kmh"] = 0.0
        if "wx_wind_ms" not in met.columns:
            met["wx_wind_ms"] = pd.to_numeric(met["wx_wind_kmh"], errors="coerce").fillna(0.0) / 3.6
        if "wx_slippery" not in met.columns:
            met["wx_slippery"] = _wx_slippery_series(met)
        met["wx_driving_stress"] = _wmo_driving_stress(
            np.asarray(met["wx_weather_code"], dtype=float),
            np.asarray(met["wx_precip_mm"], dtype=float),
            np.asarray(met["wx_snowfall_cm"], dtype=float),
        )
        met = met.reindex(fh.floor("h"))
        return met.ffill().bfill()

    region = get_region(region_id)
    days = max(1, int(np.ceil((future_hours.max() - future_hours.min()).total_seconds() / 86400.0)) + 1)
    days = min(days, 16)

    wsum = sum(s.weight for s in region.sites)
    acc: Optional[pd.DataFrame] = None
    for site in region.sites:
        params = {
            "latitude": site.lat,
            "longitude": site.lon,
            "hourly": HOURLY_VARS,
            "forecast_days": days,
            "timezone": "UTC",
            "wind_speed_unit": "ms",
        }
        try:
            r = requests.get(OPEN_METEO_FORECAST, params=params, headers=DEFAULT_HEADERS, timeout=45)
            r.raise_for_status()
            raw = _parse_hourly_response(r.json())
        except Exception:
            continue
        raw = raw * (site.weight / wsum)
        acc = raw if acc is None else acc.add(raw, fill_value=0.0)

    if acc is None or acc.empty:
        return pd.DataFrame()

    wx = acc.rename(
        columns={
            "temperature_2m": "wx_temp_c",
            "precipitation": "wx_precip_mm",
            "wind_speed_10m": "wx_wind_ms",
            "weather_code": "wx_weather_code",
            "snowfall": "wx_snowfall_cm",
        }
    )
    wx["wx_wind_kmh"] = wx["wx_wind_ms"] * 3.6
    wx["wx_driving_stress"] = _wmo_driving_stress(
        wx["wx_weather_code"].values,
        wx["wx_precip_mm"].values,
        wx["wx_snowfall_cm"].values,
    )
    if "wx_slippery" not in wx.columns:
        wx = wx.copy()
        wx["wx_slippery"] = _wx_slippery_series(wx)
    wx = wx.reindex(fh.floor("h"))
    wx = wx.ffill().bfill()
    return wx


# Veihendelser (CSV)

def _load_optional_road_csv(region: AMKRegion, index: pd.DatetimeIndex) -> pd.Series:
    """Valgfri timevis hendelsestall fra CSV (kolonne road_incidents_h), indeks UTC."""
    dashboard = Path(__file__).resolve().parent
    path = dashboard / region.optional_road_csv_relative
    if not path.exists():
        return pd.Series(0.0, index=index)
    try:
        df = pd.read_csv(path)
        if "datetime" not in df.columns or "road_incidents_h" not in df.columns:
            return pd.Series(0.0, index=index)
        t = pd.to_datetime(df["datetime"], utc=True)
        s = pd.Series(df["road_incidents_h"].values, index=t)
        s = s.sort_index().groupby(level=0).last()
        tgt = pd.DatetimeIndex(index).tz_convert("UTC") if index.tz else pd.DatetimeIndex(index, tz="UTC")
        return s.reindex(tgt.floor("h")).fillna(0.0).astype(float)
    except Exception:
        return pd.Series(0.0, index=index)


# Sammenslåing for SARIMAX

def merge_regional_exogenous_hourly(ts: pd.DataFrame, region_id: str) -> pd.DataFrame:
    """
    Legger til kolonner wx_* og road_incidents_h på timevis tidsserie (index UTC).
    """
    if ts.empty:
        return ts
    out = ts.copy()
    idx = pd.DatetimeIndex(out.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    else:
        idx = idx.tz_convert("UTC")
    out.index = idx

    try:
        wx = fetch_regional_weather_history(region_id, idx)
    except Exception:
        wx = pd.DataFrame(index=idx)

    if not wx.empty:
        for col in (
            "wx_temp_c",
            "wx_precip_mm",
            "wx_wind_ms",
            "wx_wind_kmh",
            "wx_slippery",
            "wx_driving_stress",
        ):
            if col in wx.columns:
                out[col] = wx[col].values
    region = get_region(region_id)
    road = _load_optional_road_csv(region, idx)
    out["road_incidents_h"] = road.values

    try:
        from exogenous_features import build_traffic_flow_profile, map_traffic_profile_to_index

        prof, _ = build_traffic_flow_profile(region_id, lookback_days=14, max_trp=6)
        if prof:
            out["tv_flow_idx"] = map_traffic_profile_to_index(idx, prof, fill=0.5)
        else:
            out["tv_flow_idx"] = 0.5
    except Exception:
        out["tv_flow_idx"] = 0.5

    return out


# Bygger fremtidig eksogen DataFrame (vær + vei + trafikk) for prognosesteget.
def build_future_exog_regional(
    future_hours: pd.DatetimeIndex,
    region_id: str,
    base_exog_df: pd.DataFrame,
) -> pd.DataFrame:
    """
    Utvider future exog-DataFrame med vær + vei for ARIMA-prognosesteg.
    base_exog_df: allerede med kalender-features (vinter, helg, helligdag, ...).
    """
    df = base_exog_df.copy()
    try:
        wx = fetch_regional_weather_forecast(region_id, future_hours)
    except Exception:
        wx = pd.DataFrame()

    if not wx.empty:
        for col in (
            "wx_temp_c",
            "wx_precip_mm",
            "wx_wind_ms",
            "wx_wind_kmh",
            "wx_slippery",
            "wx_driving_stress",
        ):
            if col in wx.columns:
                df[col] = wx[col].values
    region = get_region(region_id)
    road = _load_optional_road_csv(region, future_hours)
    df["road_incidents_h"] = road.values

    try:
        from exogenous_features import build_traffic_flow_profile, map_traffic_profile_to_index

        prof, _ = build_traffic_flow_profile(region_id, lookback_days=14, max_trp=6)
        fh = pd.DatetimeIndex(future_hours).tz_convert("UTC") if future_hours.tz else pd.DatetimeIndex(future_hours, tz="UTC")
        df["tv_flow_idx"] = (
            map_traffic_profile_to_index(fh, prof, fill=0.5) if prof else np.full(len(df), 0.5)
        )
    except Exception:
        df["tv_flow_idx"] = 0.5

    return df


# Returnerer sortert liste over eksogene kolonner til timevis ARIMA
def hourly_exog_columns_for_arima(hourly_ts: pd.DataFrame) -> Optional[List[str]]:
    """Liste over eksogene kolonner for kortsiktig ARIMA (kalender + regional + regime)."""
    if "weekend" not in hourly_ts.columns:
        return None
    base = ["winter_season", "weekend"]
    if "holiday" in hourly_ts.columns:
        base.append("holiday")
    if "covid_period" in hourly_ts.columns:
        base.append("covid_period")
    for c in (
        "wx_temp_c",
        "wx_precip_mm",
        "wx_wind_ms",
        "wx_slippery",
        "wx_driving_stress",
        "road_incidents_h",
        "tv_flow_idx",
    ):
        if c in hourly_ts.columns:
            base.append(c)
    for c in (
        "holiday_prev", "holiday_next", "holiday_bridge", "christmas_period",
        "easter_period", "nasjonaldag",
        "fw_sin_1", "fw_cos_1", "fw_sin_2", "fw_cos_2", "fw_sin_3", "fw_cos_3",
    ):
        if c in hourly_ts.columns and c not in base:
            base.append(c)
    return base
