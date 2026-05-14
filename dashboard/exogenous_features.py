"""
Eksterne features for SARIMAX: MET Norway (prognose), valgfri Frost (historikk),
Statens vegvesen Trafikkdata (GraphQL), med geo-filter (amk_regions).

Trafikkprofil ``tv_flow_idx``: nøkler er (ukedag, time) i **Europe/Oslo** (ikke UTC-time),
slik at rush-hour matcher norsk lokaltid. Cache-prefix ``tv_profile_oslo_local`` erstatter
eldre UTC-indekserte profiler.

Alle kall har try/except og fallbacks slik at trening/prognose ikke stopper ved API-feil.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

try:
    import requests
except ImportError:
    requests = None

from amk_regions import AMKRegion, get_region

# MET Norway krever identifiserbar User-Agent (https://api.met.no/doc/TermsOfService)
MET_LOCATIONFORECAST = "https://api.met.no/weatherapi/locationforecast/2.0/complete"
DEFAULT_MET_USER_AGENT = os.environ.get(
    "MET_USER_AGENT",
    "AMKDashboard/1.0 (https://github.com/; contact=local@example.invalid)",
)

# Frost (historiske observasjoner) — krever FROST_CLIENT_ID fra https://frost.met.no/auth/requestCredentials
FROST_OBSERVATIONS = "https://frost.met.no/observations/v0.jsonld"
# Representativ Frost-stasjon (kan utvides med flere kilder per site)
FROST_DEFAULT_SOURCE = "SN18700"  # referansestasjon (Frost)

# Statens vegvesen — åpent GraphQL Trafikkdata-API
SVV_TRAFIKKDATA_GRAPHQL = "https://trafikkdata-api.atlas.vegvesen.no/"

# Trafikkprofil: ukedag/time skal matche Vegvesen (lokal norsk tid), ikke UTC-time på indeksen
LOCAL_TZ_TRAFFIC = "Europe/Oslo"

DEFAULT_HEADERS = {"User-Agent": DEFAULT_MET_USER_AGENT}


# Hjelpere

def _traffic_profile_key(ts: pd.Timestamp) -> Tuple[int, int]:
    """(weekday, hour) i Europe/Oslo — samme semantikk som timevis trafikkmønster i Norge."""
    t = pd.Timestamp(ts)
    if t.tzinfo is None:
        t = t.tz_localize("UTC")
    loc = t.tz_convert(LOCAL_TZ_TRAFFIC)
    return int(loc.dayofweek), int(loc.hour)


# Bygger sti til disk-cache for eksogene data (SHA256-hash av nøkkel).
def _cache_path(key: str) -> Path:
    d = Path(__file__).resolve().parent / "data" / "regional_cache"
    d.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256(key.encode()).hexdigest()[:24]
    return d / f"exog_{h}.json"


# Sjekker om et koordinatpunkt er innenfor et rektangulært geografisk område.
def _point_in_bbox(lat: float, lon: float, bbox: Tuple[float, float, float, float]) -> bool:
    min_lat, max_lat, min_lon, max_lon = bbox
    return min_lat <= lat <= max_lat and min_lon <= lon <= max_lon


def parse_met_norway_locationforecast(data: dict) -> pd.DataFrame:
    """
    Konverterer Locationforecast 2.0 JSON til timevis DataFrame (UTC-indeks).
    Bruker air_temperature fra instant og precipitation_amount fra next_1_hours der tilgjengelig.
    """
    series = data.get("properties", {}).get("timeseries") or []
    rows = []
    for block in series:
        t = block.get("time")
        if not t:
            continue
        inst = (block.get("data") or {}).get("instant", {}).get("details") or {}
        n1 = (block.get("data") or {}).get("next_1_hours", {}).get("details") or {}
        temp = inst.get("air_temperature")
        wind_ms = inst.get("wind_speed") or 0.0
        precip = n1.get("precipitation_amount")
        if precip is None:
            precip = 0.0
        rows.append(
            {
                "time": pd.Timestamp(t),
                "air_temperature": temp,
                "wind_speed_ms": wind_ms,
                "precipitation_amount": float(precip) if precip is not None else 0.0,
            }
        )
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    df["time"] = pd.to_datetime(df["time"], utc=True)
    df = df.set_index("time").sort_index()
    # Én rad per time — MET gir typisk time-start allerede
    df = df[~df.index.duplicated(keep="last")]
    return df


# MET Norway
def fetch_met_norway_complete(lat: float, lon: float, timeout: float = 45.0) -> pd.DataFrame:
    """Henter MET Norway Locationforecast for ett punkt."""
    if requests is None:
        return pd.DataFrame()
    try:
        r = requests.get(
            MET_LOCATIONFORECAST,
            params={"lat": lat, "lon": lon},
            headers={"User-Agent": DEFAULT_MET_USER_AGENT},
            timeout=timeout,
        )
        r.raise_for_status()
        return parse_met_norway_locationforecast(r.json())
    except Exception:
        return pd.DataFrame()


def fetch_met_norway_regional_forecast(
    region_id: str,
    future_hours: pd.DatetimeIndex,
) -> pd.DataFrame:
    """
    Vektet snitt av MET Norway-prognose over alle vær-punkter i regionen.
    API-tidsserier tolkes som UTC; resultatet reindexes til ``future_hours.floor('h')`` i UTC,
    i tråd med intern timevis tidsserie (RingingDateTimeUtc → UTC).
    """
    if future_hours.empty or requests is None:
        return pd.DataFrame()
    region = get_region(region_id)
    wsum = sum(s.weight for s in region.sites)
    acc: Optional[pd.DataFrame] = None
    for site in region.sites:
        raw = fetch_met_norway_complete(site.lat, site.lon)
        if raw.empty:
            continue
        part = raw.copy()
        if "wind_speed_ms" not in part.columns:
            part["wind_speed_ms"] = 0.0
        part["wx_wind_ms"] = pd.to_numeric(part["wind_speed_ms"], errors="coerce").fillna(0.0)
        part["wx_wind_kmh"] = part["wx_wind_ms"] * 3.6
        part = part.rename(
            columns={"air_temperature": "wx_temp_c", "precipitation_amount": "wx_precip_mm"}
        ).drop(columns=["wind_speed_ms"], errors="ignore")
        part = part * (site.weight / wsum)
        acc = part if acc is None else acc.add(part, fill_value=0.0)
    if acc is None or acc.empty:
        return pd.DataFrame()
    if "wx_weather_code" not in acc.columns:
        acc["wx_weather_code"] = 0.0
    if "wx_snowfall_cm" not in acc.columns:
        acc["wx_snowfall_cm"] = 0.0

    fh = pd.DatetimeIndex(future_hours).tz_convert("UTC") if future_hours.tz else pd.DatetimeIndex(future_hours, tz="UTC")
    acc = acc.reindex(acc.index.union(fh)).sort_index()
    acc = acc.interpolate(limit_direction="both").ffill().bfill()
    aligned = acc.reindex(fh.floor("h"))
    aligned = aligned.ffill().bfill()
    t = np.asarray(aligned["wx_temp_c"], dtype=float)
    p = np.asarray(aligned["wx_precip_mm"], dtype=float)
    aligned["wx_slippery"] = ((t < 2.0) & (p > 0.05)).astype(np.float64)
    return aligned


# Frost (historiske observasjoner)
def fetch_frost_hourly_single_station(
    referencetime_iso: str,
    source: str = FROST_DEFAULT_SOURCE,
    client_id: Optional[str] = None,
    timeout: float = 60.0,
) -> pd.DataFrame:
    """
    Henter timeobservasjoner fra Frost for én stasjon (referencetime som intervall, f.eks. '2024-01-01/2024-01-07').
    Krever FROST_CLIENT_ID i miljø eller parameter.
    """
    cid = client_id or os.environ.get("FROST_CLIENT_ID")
    if not cid or requests is None:
        return pd.DataFrame()
    params = {
        "sources": source,
        "elements": "air_temperature,sum(precipitation_amount PT1H)",
        "referencetime": referencetime_iso,
        "timeoffsets": "PT0H",
    }
    try:
        r = requests.get(
            FROST_OBSERVATIONS,
            params=params,
            auth=(cid, ""),
            headers={"User-Agent": DEFAULT_MET_USER_AGENT},
            timeout=timeout,
        )
        r.raise_for_status()
        payload = r.json()
    except Exception:
        return pd.DataFrame()

    data = payload.get("data") or []
    rows = []
    for item in data:
        ref_time = item.get("referenceTime")
        obs = item.get("observations") or []
        if not ref_time:
            continue
        t_air = next((o["value"] for o in obs if o.get("elementId") == "air_temperature"), np.nan)
        t_pr = next(
            (o["value"] for o in obs if "precipitation" in str(o.get("elementId", ""))),
            np.nan,
        )
        rows.append({"time": ref_time, "air_temperature": t_air, "precipitation": t_pr})
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    df["time"] = pd.to_datetime(df["time"], utc=True)
    df = df.set_index("time").sort_index()
    df = df.rename(columns={"air_temperature": "wx_temp_c", "precipitation": "wx_precip_mm"})
    return df


# Statens vegvesen trafikkdata
def _graphql(query: str, variables: Optional[dict] = None, timeout: float = 45.0) -> Optional[dict]:
    if requests is None:
        return None
    try:
        body = {"query": query}
        if variables:
            body["variables"] = variables
        r = requests.post(
            SVV_TRAFIKKDATA_GRAPHQL,
            json=body,
            headers={"Content-Type": "application/json", "User-Agent": DEFAULT_MET_USER_AGENT},
            timeout=timeout,
        )
        r.raise_for_status()
        out = r.json()
        if out.get("errors"):
            return None
        return out.get("data")
    except Exception:
        return None


# Henter målepunkter (TRP) innenfor regionens fylke og bounding box.
def list_traffic_registration_points(region: AMKRegion, max_points: int = 8) -> List[dict]:
    """TRP innenfor fylke-filter og road_bbox."""
    if not region.vegvesen_county_numbers:
        return []
    nums = ", ".join(str(n) for n in region.vegvesen_county_numbers)
    q = (
        "{ trafficRegistrationPoints(searchQuery: { countyNumbers: [%s], isOperational: true }) { "
        "id location { coordinates { latLon { lat lon } } } } }" % nums
    )
    data = _graphql(q)
    if not data:
        return []
    trps = data.get("trafficRegistrationPoints") or []
    out = []
    for t in trps:
        try:
            ll = t["location"]["coordinates"]["latLon"]
            lat, lon = float(ll["lat"]), float(ll["lon"])
        except (KeyError, TypeError):
            continue
        if _point_in_bbox(lat, lon, region.road_bbox):
            out.append({"id": t["id"], "lat": lat, "lon": lon})
        if len(out) >= max_points:
            break
    return out


def _format_zoned_oslo(ts: pd.Timestamp) -> str:
    s = ts.strftime("%Y-%m-%dT%H:%M:%S%z")
    if len(s) > 5 and s[-5] in "+-" and s[-3] != ":":
        s = s[:-2] + ":" + s[-2:]
    return s


# Henter ett tidsvindu (maks 48 t) med timevis volum for ett målepunkt.
def _fetch_traffic_hourly_chunk(trp_id: str, f_s: str, t_s: str) -> pd.Series:
    q = (
        '{ trafficData(trafficRegistrationPointId: "%s") { volume { byHour(from: "%s", to: "%s", first: 48) '
        '{ edges { node { from to total { volume } } } } } } }' % (trp_id, f_s, t_s)
    )
    data = _graphql(q)
    if not data:
        return pd.Series(dtype=float)
    edges = (
        data.get("trafficData", {})
        .get("volume", {})
        .get("byHour", {})
        .get("edges")
        or []
    )
    idx = []
    vals = []
    for e in edges:
        node = e.get("node") or {}
        ts = node.get("from")
        vol = (node.get("total") or {}).get("volume")
        if ts is None or vol is None:
            continue
        idx.append(pd.Timestamp(ts))
        vals.append(float(vol))
    if not idx:
        return pd.Series(dtype=float)
    s = pd.Series(vals, index=pd.DatetimeIndex(idx))
    s.index = s.index.tz_convert("UTC")
    return s.sort_index().groupby(level=0).mean()


# Henter timevis trafikkvolum over et lengre intervall ved å sende dag-for-dag-kall.
def fetch_traffic_hourly_volumes(
    trp_id: str,
    t_from: pd.Timestamp,
    t_to: pd.Timestamp,
) -> pd.Series:
    """Timevis trafikkvolum (kjøretøy) for ett målepunkt — Europe/Oslo i API."""
    tz = "Europe/Oslo"
    f = pd.Timestamp(t_from).tz_convert(tz) if t_from.tzinfo else t_from.tz_localize("UTC").tz_convert(tz)
    t = pd.Timestamp(t_to).tz_convert(tz) if t_to.tzinfo else t_to.tz_localize("UTC").tz_convert(tz)
    if t <= f:
        return pd.Series(dtype=float)

    # API feiler ofte på lange intervaller — hent dag-for-dag (maks ~48 t per kall)
    chunks: List[pd.Series] = []
    day_start = f.normalize()
    end_day = t.normalize()
    while day_start <= end_day:
        chunk_from = max(f, day_start)
        day_end = (day_start + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)).replace(hour=23, minute=59, second=59)
        chunk_to = min(t, day_end)
        if chunk_to > chunk_from:
            f_s = _format_zoned_oslo(chunk_from.floor("h"))
            t_s = _format_zoned_oslo(chunk_to)
            part = _fetch_traffic_hourly_chunk(trp_id, f_s, t_s)
            if len(part):
                chunks.append(part)
        day_start = day_start + pd.Timedelta(days=1)

    if not chunks:
        return pd.Series(dtype=float)
    out = pd.concat(chunks).sort_index()
    return out[~out.index.duplicated(keep="last")]


# Trafikkprofil

def build_traffic_flow_profile(
    region_id: str,
    lookback_days: int = 14,
    max_trp: int = 6,
) -> Tuple[Dict[Tuple[int, int], float], float]:
    """
    Bygger mapping (ukedag 0–6, time 0–23) → gjennomsnittlig normalisert trafikk (0–1)
    fra siste ``lookback_days`` via Statens vegvesen Trafikkdata.

    Nøkler beregnes i **Europe/Oslo** (``_traffic_profile_key``), ikke UTC-time på tidsstemplene,
    for å matche lokale rush-mønstre. Diskcache bruker prefix ``tv_profile_oslo_local`` (ugyldiggjør
    eldre UTC-profiler). Returnerer også ``scale`` (max råvolum) for ev. debugging.
    """
    region = get_region(region_id)
    cache_file = _cache_path(f"tv_profile_oslo_local|{region_id}|{lookback_days}|{max_trp}")
    try:
        if cache_file.exists():
            raw = json.loads(cache_file.read_text(encoding="utf-8"))
            prof = {tuple(map(int, k.split(","))): float(v) for k, v in raw["profile"].items()}
            return prof, float(raw.get("scale", 1.0))
    except Exception:
        pass

    trps = list_traffic_registration_points(region, max_points=max_trp)
    if not trps:
        return {}, 1.0

    now = pd.Timestamp.now(tz="UTC")
    start = now - pd.Timedelta(days=lookback_days)
    series_list = []
    for trp in trps:
        s = fetch_traffic_hourly_volumes(trp["id"], start, now)
        if len(s) > 0:
            series_list.append(s)

    if not series_list:
        return {}, 1.0

    combined = pd.concat(series_list, axis=1).mean(axis=1)
    combined = combined.sort_index()
    buckets: Dict[Tuple[int, int], List[float]] = {}
    for ts, val in combined.items():
        k = _traffic_profile_key(ts)
        buckets.setdefault(k, []).append(val)

    prof_raw = {k: float(np.mean(v)) for k, v in buckets.items()}
    mx = max(prof_raw.values()) if prof_raw else 1.0
    prof = {k: (v / mx if mx > 0 else 0.0) for k, v in prof_raw.items()}

    try:
        cache_file.write_text(
            json.dumps({"profile": {f"{a},{b}": c for (a, b), c in prof.items()}, "scale": mx}),
            encoding="utf-8",
        )
    except Exception:
        pass

    return prof, mx


# Mapper UTC-indeks til normalisert trafikkprofilverdi (0–1) via lokal Oslo-tid.
def map_traffic_profile_to_index(
    index: pd.DatetimeIndex,
    profile: Dict[Tuple[int, int], float],
    fill: float = 0.5,
) -> np.ndarray:
    """
    Mapper time-UTC-indeks til profilverdi. Nøkkel er (ukedag, time) i **Europe/Oslo**,
    i tråd med Vegvesen-tall og norsk rush-hour (CET/CEST håndteres av tz_convert).
    Indeks kan være UTC; vi slår opp etter lokal tid, ikke UTC-time alene.
    """
    idx = index.tz_convert("UTC") if index.tz else pd.DatetimeIndex(index, tz="UTC")
    out = np.empty(len(idx), dtype=float)
    for i, ts in enumerate(idx):
        k = _traffic_profile_key(ts)
        out[i] = profile.get(k, fill)
    return out


# Frost regional historikk

def fetch_frost_regional_history(
    region_id: str,
    index: pd.DatetimeIndex,
) -> pd.DataFrame:
    """
    Frost-observasjoner (én stasjon) interpolert til index. Tom hvis ikke FROST_CLIENT_ID.
    """
    if index.empty:
        return pd.DataFrame()
    start = pd.Timestamp(index.min()).tz_convert("UTC")
    end = pd.Timestamp(index.max()).tz_convert("UTC")
    ref = f"{start.strftime('%Y-%m-%dT%H:%M:%SZ')}/{end.strftime('%Y-%m-%dT%H:%M:%SZ')}"
    df = fetch_frost_hourly_single_station(ref, source=FROST_DEFAULT_SOURCE)
    if df.empty:
        return pd.DataFrame()
    tgt = pd.DatetimeIndex(index).tz_convert("UTC") if index.tz else pd.DatetimeIndex(index, tz="UTC")
    df = df.reindex(pd.date_range(start.floor("h"), end.ceil("h"), freq="h", tz="UTC"))
    df = df.interpolate(limit_direction="both").ffill().bfill()
    aligned = df.reindex(tgt.floor("h"))
    aligned = aligned.ffill().bfill()
    return aligned
