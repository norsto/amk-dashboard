#!/usr/bin/env python3
"""
Eksporter dashboard-metrikker (inngaende siste time + ko per lokasjon) som JSON.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import pandas as pd

# Legg til dashboard/ på sys.path slik at data_loader kan importeres
_DASHBOARD = Path(__file__).resolve().parent.parent
if str(_DASHBOARD) not in sys.path:
    sys.path.insert(0, str(_DASHBOARD))

from data_loader import (  # noqa: E402
    DEFAULT_CENTRAL_PREFIX,
    find_amk_data_files,
    load_amk_data,
    load_amk_data_from_directory,
)


def _clean_calltype(value: object) -> str:
    """Returnerer en ikke-tom streng for CallTypeText; "Ukjent" ved None eller tom."""
    if value is None:
        return "Ukjent"
    s = str(value).strip()
    if not s:
        return "Ukjent"
    return s


def _serialize_result(
    incoming: list[dict],
    queues: list[dict],
    answer_rows: list[dict],
    answered_within_10_pct: int,
) -> int:
    # Sett nowTs til gjeldende wall-clock-tid i UTC-millisekunder
    payload = {
        "nowTs": int(pd.Timestamp.now(tz="UTC").value // 1_000_000),
        "incomingCategories": incoming,
        "queueEntries": queues,
        "answerTimeRows": answer_rows,
        "answeredWithin10Percent": int(answered_within_10_pct),
    }
    json.dump(payload, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


# Hovedlogikk

def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--as-of", default=None)
    args = p.parse_args()

    # 1. Finn datakatalog
    repo_root = Path(__file__).resolve().parents[2]
    data_dir = Path(
        os.environ.get("AMK_DATA_DIR", str(repo_root / "dashboard" / "data" / "sample_data"))
    )
    central = os.environ.get("AMK_CENTRAL_PREFIX", DEFAULT_CENTRAL_PREFIX)
    exclude_file = os.environ.get("AMK_EXCLUDE_FILE")

    if not data_dir.is_dir():
        return _serialize_result([], [], [], 0)

    # 2. Last data - eksluder houldout-fil i backtest-modus
    if exclude_file:
        exclude_name = Path(exclude_file).name
        files = [f for f in find_amk_data_files(data_dir, central_prefix=central) if f.name != exclude_name]
        if not files:
            return _serialize_result([], [], [], 0)
        dfs: list[pd.DataFrame] = []
        for f in files:
            try:
                d = load_amk_data(f)
                if not d.empty:
                    dfs.append(d)
            except Exception:
                continue
        if not dfs:
            return _serialize_result([], [], [], 0)
        df = pd.concat(dfs, ignore_index=True)
        # Sorter og dedupliser - nyeste eksport vinner ved overlapp
        if "RingingDateTimeUtc" in df.columns:
            df = df.sort_values("RingingDateTimeUtc").reset_index(drop=True)
        if "id" in df.columns:
            df = df.drop_duplicates(subset=["id"], keep="last").reset_index(drop=True)
    else:
        df = load_amk_data_from_directory(data_dir, central_prefix=central)
    if df.empty:
        return _serialize_result([], [], [], 0)

    ts = pd.to_datetime(df.get("RingingDateTimeUtc"), utc=True, errors="coerce")
    inbound = df[df.get("is_inbound", True)].copy()
    inbound["RingingDateTimeUtc"] = ts.loc[inbound.index]
    inbound = inbound.dropna(subset=["RingingDateTimeUtc"])
    if inbound.empty:
        return _serialize_result([], [], [], 0)

    # 3. Bruk --as-of-filter og definer «nå
    if args.as_of:
        as_of = pd.to_datetime(args.as_of, utc=True)
        ts_col = pd.to_datetime(inbound["RingingDateTimeUtc"], utc=True, errors="coerce")
        inbound = inbound.loc[ts_col <= as_of].copy()
        now = as_of
    else:
        now = inbound["RingingDateTimeUtc"].max()

    if inbound.empty:
        return _serialize_result([], [], [], 0)

    # 4. Hent «siste 1 time»-vinduet 
    start = now - pd.Timedelta(hours=1)
    last_hour = inbound[inbound["RingingDateTimeUtc"] >= start].copy()

    # 5. Beregn incomingCategories - topp-5 anropstyper siste time
    incoming: list[dict] = []
    if not last_hour.empty and "CallTypeText" in last_hour.columns:
        ct = (
            last_hour["CallTypeText"]
            .apply(_clean_calltype)
            .value_counts(dropna=False)
            .head(5)
        )
        incoming = [
            {"id": i + 1, "label": str(label), "count": int(count)}
            for i, (label, count) in enumerate(ct.items())
        ]

    # 6. Beregn queueEntries - kødybde per lokasjon
    queues: list[dict] = []
    if not last_hour.empty:
        location_col = "LocationTag" if "LocationTag" in last_hour.columns else None
        if location_col is not None:
            base = (
                last_hour[location_col]
                .fillna("Ukjent")
                .astype(str)
                .str.strip()
                .replace("", "Ukjent")
                .value_counts(dropna=False)
                .head(5)
            )
            wait_map = {}
            # Ventetid i minutter: tid fra ringing til svar, median per lokasjon
            if "AnswerDateTimeUtc" in last_hour.columns:
                ans = pd.to_datetime(last_hour["AnswerDateTimeUtc"], utc=True, errors="coerce")
                wait_s = (ans - last_hour["RingingDateTimeUtc"]).dt.total_seconds()
                wait_min = (wait_s / 60.0).clip(lower=0)
                tmp = pd.DataFrame(
                    {
                        "loc": last_hour[location_col]
                        .fillna("Ukjent")
                        .astype(str)
                        .str.strip()
                        .replace("", "Ukjent"),
                        "waitMin": wait_min,
                    }
                ).dropna(subset=["waitMin"])
                if not tmp.empty:
                    wait_map = tmp.groupby("loc")["waitMin"].median().to_dict()
            queues = [
                {
                    "id": i + 1,
                    "location": str(loc),
                    "count": int(count),
                    "waitMinutes": int(round(float(wait_map.get(loc, 0.0)))),
                }
                for i, (loc, count) in enumerate(base.items())
            ]

    # 7. Beregn answerTimeRows og answeredWithin10Percent
    # Kun inbound 113-anrop med gyldig svartid teller
    answer_rows: list[dict] = []
    answered_within_10_pct = 0
    if not last_hour.empty and "AnswerDateTimeUtc" in last_hour.columns:
        answered = last_hour.copy()
        if "CallTypeText" in answered.columns:
            ct = answered["CallTypeText"].astype(str).str.strip()
            answered = answered[ct.str.startswith("113")]
        answered["AnswerDateTimeUtc"] = pd.to_datetime(
            answered["AnswerDateTimeUtc"], utc=True, errors="coerce"
        )
        answered["answer_sec"] = (
            answered["AnswerDateTimeUtc"] - answered["RingingDateTimeUtc"]
        ).dt.total_seconds()
        answered = answered[
            answered["AnswerDateTimeUtc"].notna()
            & answered["answer_sec"].notna()
            & (answered["answer_sec"] >= 0)
        ]
        total_answered = len(answered)
        if total_answered > 0:
            # Del inn i tre svartidsbøtter
            within_10 = answered[answered["answer_sec"] <= 10]
            between_11_20 = answered[
                (answered["answer_sec"] > 10) & (answered["answer_sec"] <= 20)
            ]
            over_20 = answered[answered["answer_sec"] > 20]

            # Gjennomsnittlig svartid i hele sekunder for én bøtte
            def _avg_sec(frame: pd.DataFrame) -> int:
                if frame.empty:
                    return 0
                return int(round(float(frame["answer_sec"].mean())))

            answer_rows = [
                {
                    "id": 1,
                    "label": "Under 10 sek",
                    "callCount": int(len(within_10)),
                    "avgSeconds": _avg_sec(within_10),
                },
                {
                    "id": 2,
                    "label": "11–20 sek",
                    "callCount": int(len(between_11_20)),
                    "avgSeconds": _avg_sec(between_11_20),
                },
                {
                    "id": 3,
                    "label": "Over 20 sek",
                    "callCount": int(len(over_20)),
                    "avgSeconds": _avg_sec(over_20),
                },
            ]
            answered_within_10_pct = int(round((len(within_10) / total_answered) * 100))

    return _serialize_result(incoming, queues, answer_rows, answered_within_10_pct)


if __name__ == "__main__":
    raise SystemExit(main())
