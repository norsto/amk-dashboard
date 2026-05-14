"""
Delte test-fixtures og sti-oppsett.

Legger `dashboard/` på sys.path slik at modulene kan importeres flatt
(f.eks. `import forecast_model`), tilsvarende hvordan Streamlit-appen
kjører dem.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
DASHBOARD = ROOT / "dashboard"
if str(DASHBOARD) not in sys.path:
    sys.path.insert(0, str(DASHBOARD))


@pytest.fixture
def synthetic_amk_df() -> pd.DataFrame:
    """
    Syntetisk AMK-datasett med realistisk døgnsyklus, ukestruktur og
    kalendereffekter. Brukes i stedet for ekte AMK-data i testene for å
    unngå at sensitiv informasjon havner i testsuiten.
    """
    rng = np.random.default_rng(42)
    start = pd.Timestamp("2023-01-01", tz="UTC")
    end = pd.Timestamp("2024-12-31 23:00", tz="UTC")
    hours = pd.date_range(start, end, freq="h")

    hour_profile = np.array([
        3, 3, 2, 2, 2, 3, 4, 6, 9, 12, 14, 15,
        16, 16, 15, 14, 13, 12, 11, 10, 8, 6, 5, 4,
    ], dtype=float)

    base = hour_profile[hours.hour]
    weekend_bump = np.where(hours.weekday >= 5, 1.15, 1.0)
    noise = rng.normal(0, 1.5, size=len(hours))
    counts = np.maximum(0, np.round(base * weekend_bump + noise)).astype(int)

    rows = []
    for ts, n in zip(hours, counts):
        for _ in range(int(n)):
            rows.append({
                "RingingDateTimeUtc": ts + pd.Timedelta(seconds=int(rng.integers(0, 3600))),
                "is_inbound": True,
                "CallTypeText": "113",
            })

    df = pd.DataFrame(rows)
    df["RingingDateTimeUtc"] = pd.to_datetime(df["RingingDateTimeUtc"], utc=True)
    return df
