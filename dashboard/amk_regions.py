"""
Regionkonfigurasjon per AMK-sentral: dekningsområde, vær-stasjoner og geografisk filter for veidata.

Hver region er isolert — prognosekall bruker kun den valgte regionens koordinater og eventuelle lokale datafiler.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple


@dataclass(frozen=True)
class WeatherSite:
    """Representativt punkt innenfor dekningsområdet (vektes i regional snitt)."""

    label: str
    lat: float
    lon: float
    weight: float


@dataclass(frozen=True)
class AMKRegion:
    """Beskriver ett AMK-område for vær- og vei-eksterne variabler."""

    id: str
    title: str
    coverage_nb: str
    sites: Tuple[WeatherSite, ...]
    # Grovt rektangel for å filtrere veihendelser (min_lat, max_lat, min_lon, max_lon) i WGS84
    road_bbox: Tuple[float, float, float, float]
    optional_road_csv_relative: str = "data/regional/amk_oslo/road_incidents_hourly.csv"
    # Fylkesnummer for Trafikkdata-API (Statens vegvesen) — filtreres i tillegg til road_bbox
    vegvesen_county_numbers: Tuple[int, ...] = ()


# Vekter summerer til 1.0 — dekker sentrale østlandsområder (flere vektepunkter)
_AMK_OSLO_SITES: Tuple[WeatherSite, ...] = (
    WeatherSite("Sentralt vektet punkt (hovedstadsregion)", 59.9139, 10.7522, 0.25),
    WeatherSite("Lillestrøm (Akershus)", 59.9559, 11.0504, 0.18),
    WeatherSite("Kongsvinger (Kongsvingerregionen)", 60.1967, 11.9980, 0.12),
    WeatherSite("Sarpsborg (Østfold)", 59.2839, 11.1097, 0.18),
    WeatherSite("Asker (Asker og Bærum)", 59.8333, 10.4333, 0.12),
    WeatherSite("Sandvika Bærum (Asker og Bærum)", 59.8939, 10.5231, 0.10),
    WeatherSite("Sætre (Sætre–Hurum / Vestre Viken-koordinering)", 59.6067, 10.5236, 0.05),
)

AMK_OSLO_COVERAGE_TEXT = (
    "Hovedstadsregionen med høy befolkningstetthet og et stort volum av akutte hendelser; "
    "Akershus – bynære og rurale områder med pendling; Kongsvingerregionen – spredt bosetting og lange avstander; "
    "Østfold – vekstregion med flere tettsteder; Asker og Bærum – tett befolkning og trafikkbelastning; "
    "Sætre–Hurum – geografisk Vestre Viken, koordinert innenfor samme 113-dekningsområde."
)

# Oppslagsordbok: region_id -> AMKRegion. Utvid her for nye sentraler.
REGIONS: Dict[str, AMKRegion] = {
    "amk_oslo": AMKRegion(
        id="amk_oslo",
        title="Regionalt dekningsområde (113) — østlandet",
        coverage_nb=AMK_OSLO_COVERAGE_TEXT,
        sites=_AMK_OSLO_SITES,
        # Omtrentlig felles dekningsområde for veihendelser (Østlandet sør/øst)
        road_bbox=(59.35, 60.55, 10.25, 11.95),
        optional_road_csv_relative="data/regional/amk_oslo/road_incidents_hourly.csv",
        # Fylkesnummer 3, 30 (bl.a. Akershus, Østfold, Asker/Bærum), 34 (Kongsvinger)
        vegvesen_county_numbers=(3, 30, 34),
    ),
}


# Henter en AMKRegion fra REGIONS, kaster KeyError ved ukjent id
def get_region(region_id: str) -> AMKRegion:
    if region_id not in REGIONS:
        raise KeyError(f"Ukjent region_id={region_id!r}. Tilgjengelig: {list(REGIONS.keys())}")
    return REGIONS[region_id]


# Returnerer liste over alle registrerte region-id-er.
def list_region_ids() -> List[str]:
    return list(REGIONS.keys())
