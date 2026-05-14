#!/usr/bin/env python3
"""
Kjør fra prosjektrot (kan ta lang tid — mange SARIMAX-fit):

  python dashboard/tools/run_figure_eval.py

Rask test med færre opprinnelser:

  AMK_EVAL_N_ORIGINS=8 python dashboard/tools/run_figure_eval.py
"""
from __future__ import annotations

import os
import sys
import warnings
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DASH = ROOT / "dashboard"
FIGURES = ROOT / "figures"
DATA_DIR = DASH / "data" / "sample_data"

sys.path.insert(0, str(DASH))
warnings.filterwarnings("ignore", category=UserWarning)

from data_loader import DEFAULT_CENTRAL_PREFIX, load_amk_data_from_directory
from dashboard.evaluation.figure_metrics import (
    compute_full_bundle,
    default_eval_json_path,
    save_bundle,
)


def main() -> None:
    # Les antall opprinnelser fra miljøvariabel — sett til 8 for rask test
    n_origins = int(os.environ.get("AMK_EVAL_N_ORIGINS", "30"))
    # Utdatasti (kan overstyres via AMK_EVAL_JSON)
    out_path = Path(os.environ.get("AMK_EVAL_JSON", str(default_eval_json_path(ROOT))))

    if not DATA_DIR.is_dir():
        print(f"Feil: finner ikke datamappe {DATA_DIR}")
        sys.exit(1)

    # Last og rens data
    print(f"Laster sample data fra {DATA_DIR} …", flush=True)
    df = load_amk_data_from_directory(DATA_DIR, central_prefix=DEFAULT_CENTRAL_PREFIX)
    if df.empty:
        print("Ingen rader lastet.")
        sys.exit(1)
    df["RingingDateTimeUtc"] = pd.to_datetime(df["RingingDateTimeUtc"], utc=True, errors="coerce")
    df = df.dropna(subset=["RingingDateTimeUtc"])

    # Kjør full evaluering (kan ta lang tid)
    print(
        f"Kjør evaluering (n_origins={n_origins}) — dette kan ta mange minutter …",
        flush=True,
    )
    bundle = compute_full_bundle(df, n_origins=n_origins, use_regional=False)
    # Lagre bundle til JSON for bruk i figurer.ipynb
    save_bundle(out_path, bundle)
    print(f"Skrev {out_path}", flush=True)
    print(f"  Opprinnelser brukt: {bundle['meta']['origins_used']} / {bundle['meta']['origins_requested']}")
    print(f"  Generert UTC: {bundle.get('generated_utc', '')}")


if __name__ == "__main__":
    main()