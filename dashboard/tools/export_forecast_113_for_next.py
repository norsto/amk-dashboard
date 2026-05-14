#!/usr/bin/env python3
"""
Eksporter SARIMAX timevis 113-prognose som JSON til stdout (for Next.js / forecast-ui).

Kjør fra repo-roten med PYTHONPATH=dashboard, eller la Next kalle scriptet med cwd=dashboard.

Eksempel:
  cd dashboard && PYTHONPATH=. python3 tools/export_forecast_113_for_next.py
  AMK_DATA_DIR=/path/to/csv python3 tools/export_forecast_113_for_next.py --horizon-hours 4
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
import warnings

warnings.filterwarnings("ignore")

# dashboard som cwd eller på path
_DASHBOARD = Path(__file__).resolve().parent.parent
if str(_DASHBOARD) not in sys.path:
    sys.path.insert(0, str(_DASHBOARD))

import pandas as pd  # noqa: E402

from data_loader import (  # noqa: E402
    DEFAULT_CENTRAL_PREFIX,
    find_amk_data_files,
    load_amk_data,
    load_amk_data_from_directory,
)
from forecast_model import forecast_inbound, prepare_forecast_data  # noqa: E402

# Antall historikk-timer som vises til venstre for Nå-linjen i diagrammet
LOOKBACK_H = 4


def _load_with_optional_excluded_file(
    data_dir: Path, central_prefix: str | None, exclude_file: str | None
) -> pd.DataFrame:
    """
    Laster alle AMK CSV-filer fra data_dir, hopper eventuelt over én holdout-fil.

    Når AMK_EXCLUDE_FILE er satt, ekskluderes den navngitte filen fra DataFrame-en
    slik at modellen kun trenes på historiske data og holdout forblir usett.
    Dette speiler backtest/hold-one-out-evalueringsmønsteret.

    Deduplisering: rader med samme `id` beholder versjonen fra nyeste fil
    (etter mtime), noe som håndterer overlappende månedlige eksporter korrekt.
    """
    if not exclude_file:
        return load_amk_data_from_directory(data_dir, central_prefix=central_prefix)

    exclude_name = Path(exclude_file).name
    files = [f for f in find_amk_data_files(data_dir, central_prefix=central_prefix) if f.name != exclude_name]
    if not files:
        return pd.DataFrame()

    dfs: list[pd.DataFrame] = []
    for f in files:
        try:
            d = load_amk_data(f)
            if not d.empty:
                dfs.append(d)
        except Exception:
            continue
    if not dfs:
        return pd.DataFrame()
    combined = pd.concat(dfs, ignore_index=True)
    # Sorter kronologisk og dedupliser på id — nyeste eksport vinner
    if "RingingDateTimeUtc" in combined.columns:
        combined = combined.sort_values("RingingDateTimeUtc").reset_index(drop=True)
    if "id" in combined.columns:
        combined = combined.drop_duplicates(subset=["id"], keep="last").reset_index(drop=True)
    return combined


def _load_excluded_holdout_hourly(
    data_dir: Path, central_prefix: str | None, exclude_file: str | None
) -> tuple[
    dict[int, float],
    dict[int, float],
    dict[int, float],
    dict[int, dict[str, int]],
    dict[int, dict[str, float]],
    pd.Timestamp | None,
]:
    """
    Last inn kun holdout-filen og aggreger faktiske inbound 113 per time (UTC).
    Returnerer map for actual, answered, answeredWithin10, inngaende-kategorier og svartids-buckets per time.
    """
    if not exclude_file:
        return {}, {}, {}, {}, {}, None
    exclude_name = Path(exclude_file).name
    candidates = [f for f in find_amk_data_files(data_dir, central_prefix=central_prefix) if f.name == exclude_name]
    if not candidates:
        return {}, {}, {}, {}, {}, None

    dfs: list[pd.DataFrame] = []
    for f in candidates:
        try:
            d = load_amk_data(f)
            if not d.empty:
                dfs.append(d)
        except Exception:
            continue
    if not dfs:
        return {}, {}, {}, {}, {}, None

    holdout_all = pd.concat(dfs, ignore_index=True)
    if holdout_all.empty or "RingingDateTimeUtc" not in holdout_all.columns:
        return {}, {}, {}, {}, {}, None

    holdout_all["RingingDateTimeUtc"] = pd.to_datetime(
        holdout_all["RingingDateTimeUtc"], utc=True, errors="coerce"
    )
    holdout_all = holdout_all.dropna(subset=["RingingDateTimeUtc"])
    if holdout_all.empty:
        return {}, {}, {}, {}, {}, None

    # Inngående-kategorier: alle inbound, ikke bare 113.
    holdout_inbound = holdout_all.copy()
    if "is_inbound" in holdout_inbound.columns:
        holdout_inbound = holdout_inbound[holdout_inbound["is_inbound"]]

    hourly = (
        holdout_inbound.set_index("RingingDateTimeUtc")
        .sort_index()
        .resample("h")
        .size()
    )
    incoming_cats_map: dict[int, dict[str, int]] = {}
    if not holdout_inbound.empty and "CallTypeText" in holdout_inbound.columns:
        tmp_in = holdout_inbound.copy()
        ct = tmp_in["CallTypeText"].astype(str).str.strip().str.lower()
        tmp_in["cat"] = "other"
        tmp_in.loc[ct.str.startswith("113"), "cat"] = "113 akutt"
        tmp_in.loc[ct.str.contains("lgv", na=False), "cat"] = "LGV-X"
        tmp_in.loc[ct.str.contains("amb.best", na=False), "cat"] = "Amb.best"
        tmp_in.loc[ct.str.contains("luft", na=False), "cat"] = "Luft.amb"
        tmp_in.loc[ct.str.contains("nødetat|nodetat", na=False), "cat"] = "Nødetater"
        g = (
            tmp_in.set_index("RingingDateTimeUtc")
            .groupby([pd.Grouper(freq="h"), "cat"])
            .size()
        )
        for (ts, cat), cnt in g.items():
            ts_ms = _ts_ms(pd.Timestamp(ts))
            if ts_ms not in incoming_cats_map:
                incoming_cats_map[ts_ms] = {
                    "113 akutt": 0,
                    "LGV-X": 0,
                    "Amb.best": 0,
                    "Luft.amb": 0,
                    "Nødetater": 0,
                }
            if cat in incoming_cats_map[ts_ms]:
                incoming_cats_map[ts_ms][cat] = int(cnt)

    answered_map: dict[int, float] = {}
    answered10_map: dict[int, float] = {}
    answer_stats_map: dict[int, dict[str, float]] = {}
    # Svartid/KPI: kun inbound 113.
    holdout_113 = holdout_inbound.copy()
    if "CallTypeText" in holdout_113.columns:
        ct113 = holdout_113["CallTypeText"].astype(str).str.strip()
        holdout_113 = holdout_113[ct113.str.contains("113", case=False, na=False)]

    if "AnswerDateTimeUtc" in holdout_113.columns:
        tmp = holdout_113.copy()
        tmp["AnswerDateTimeUtc"] = pd.to_datetime(tmp["AnswerDateTimeUtc"], utc=True, errors="coerce")
        tmp = tmp[tmp["AnswerDateTimeUtc"].notna()]
        if not tmp.empty:
            tmp["answer_sec"] = (
                tmp["AnswerDateTimeUtc"] - tmp["RingingDateTimeUtc"]
            ).dt.total_seconds()
            tmp = tmp[tmp["answer_sec"].notna() & (tmp["answer_sec"] >= 0)]
            if not tmp.empty:
                # Totalt besvart per time
                ans_hour = (
                    tmp.set_index("RingingDateTimeUtc")
                    .sort_index()
                    .resample("h")
                    .size()
                )
                # Besvart innen 10 sek per time
                ans10_hour = (
                    tmp[tmp["answer_sec"] <= 10]
                    .set_index("RingingDateTimeUtc")
                    .sort_index()
                    .resample("h")
                    .size()
                )
                answered_map = {_ts_ms(pd.Timestamp(ts)): float(cnt) for ts, cnt in ans_hour.items()}
                answered10_map = {_ts_ms(pd.Timestamp(ts)): float(cnt) for ts, cnt in ans10_hour.items()}
                # Svarbucket-statistikk per time
                tmp["bucket"] = "over20"
                tmp.loc[tmp["answer_sec"] < 10, "bucket"] = "under10"
                tmp.loc[(tmp["answer_sec"] >= 10) & (tmp["answer_sec"] <= 20), "bucket"] = "between11_20"
                bucket_cnt = (
                    tmp.set_index("RingingDateTimeUtc")
                    .groupby([pd.Grouper(freq="h"), "bucket"])
                    .size()
                )
                bucket_avg = (
                    tmp.set_index("RingingDateTimeUtc")
                    .groupby([pd.Grouper(freq="h"), "bucket"])["answer_sec"]
                    .mean()
                )
                for (ts, bucket), cnt in bucket_cnt.items():
                    ts_ms = _ts_ms(pd.Timestamp(ts))
                    if ts_ms not in answer_stats_map:
                        answer_stats_map[ts_ms] = {
                            "under10_count": 0.0,
                            "between11_20_count": 0.0,
                            "over20_count": 0.0,
                            "under10_avg": 0.0,
                            "between11_20_avg": 0.0,
                            "over20_avg": 0.0,
                        }
                    if bucket == "under10":
                        answer_stats_map[ts_ms]["under10_count"] = float(cnt)
                    elif bucket == "between11_20":
                        answer_stats_map[ts_ms]["between11_20_count"] = float(cnt)
                    else:
                        answer_stats_map[ts_ms]["over20_count"] = float(cnt)
                for (ts, bucket), avg in bucket_avg.items():
                    ts_ms = _ts_ms(pd.Timestamp(ts))
                    if ts_ms not in answer_stats_map:
                        answer_stats_map[ts_ms] = {
                            "under10_count": 0.0,
                            "between11_20_count": 0.0,
                            "over20_count": 0.0,
                            "under10_avg": 0.0,
                            "between11_20_avg": 0.0,
                            "over20_avg": 0.0,
                        }
                    if bucket == "under10":
                        answer_stats_map[ts_ms]["under10_avg"] = float(avg)
                    elif bucket == "between11_20":
                        answer_stats_map[ts_ms]["between11_20_avg"] = float(avg)
                    else:
                        answer_stats_map[ts_ms]["over20_avg"] = float(avg)
    first_ts = pd.Timestamp(hourly.index.min()) if not hourly.empty else None
    actual_map = {_ts_ms(pd.Timestamp(ts)): float(cnt) for ts, cnt in hourly.items()}
    return actual_map, answered_map, answered10_map, incoming_cats_map, answer_stats_map, first_ts


def _ts_ms(ts: pd.Timestamp) -> int:
    t = pd.Timestamp(ts)
    if t.tzinfo is None:
        t = t.tz_localize("UTC")
    else:
        t = t.tz_convert("UTC")
    return int(t.value // 1_000_000)


# Seriebygging

def build_series(
    df: pd.DataFrame,
    *,
    horizon_hours: int,
    exclude_covid: bool,
    add_covid_exog: bool,
    training_days: int | None,
    use_regional_exogenous: bool,
    holdout_actual_by_ts_ms: dict[int, float] | None = None,
    holdout_answered_by_ts_ms: dict[int, float] | None = None,
    holdout_answered10_by_ts_ms: dict[int, float] | None = None,
    holdout_incoming_cats_by_ts_ms: dict[int, dict[str, int]] | None = None,
    holdout_answer_stats_by_ts_ms: dict[int, dict[str, float]] | None = None,
) -> tuple[dict, int]:
    # Kjør SARIMAX og hent timevis prognose + in-sample hale
    region_id = "amk_oslo" if use_regional_exogenous else None
    _daily_fc, hourly_fc, training_days_used, hourly_insample_tail = forecast_inbound(
        df,
        horizon_hours=horizon_hours,
        horizon_days=7,
        exclude_covid=exclude_covid,
        add_covid_exog=add_covid_exog,
        training_days=training_days,
        hourly_horizon_hours=horizon_hours,
        skip_daily_forecast=True,
        region_id=region_id,
        use_regional_exogenous=use_regional_exogenous,
    )
    # Returner tom payload hvis prognosen feilet
    if hourly_fc.empty:
        return (
            {"nowTs": None, "trainingDaysUsed": int(training_days_used), "series": []},
            int(training_days_used),
        )

    # nowTs: UTC-ms for første prognose-time — «Nå»-referanselinjen i diagrammet
    first_fc_ts = pd.to_datetime(hourly_fc["datetime"].iloc[0], utc=True)
    now_ts = _ts_ms(first_fc_ts)

    hourly_ts_chart = prepare_forecast_data(
        df,
        freq="h",
        exclude_covid=exclude_covid,
        add_covid_exog=add_covid_exog,
        training_days=training_days,
        region_id=region_id,
        use_regional_exogenous=use_regional_exogenous,
    )

    rows: list[dict] = []

    # Historikk-rader (LOOKBACK_H timer før nowTs)
    # Foretrekk in-sample modellverdier; fall tilbake til rå timevis antall.
    if (
        hourly_insample_tail is not None
        and len(hourly_insample_tail) >= LOOKBACK_H
        and not hourly_ts_chart.empty
    ):
        tail = hourly_insample_tail.iloc[-LOOKBACK_H:]
        ix = tail.index
        if ix.tz is None:
            ix = ix.tz_localize("UTC")
        else:
            ix = ix.tz_convert("UTC")
        act = hourly_ts_chart.reindex(ix)["count"]
        for i, tstamp in enumerate(ix):
            v_act = act.iloc[i]
            actual = float(v_act) if pd.notna(v_act) else None
            ins = float(tail.iloc[i])
            rows.append(
                {
                    "ts": _ts_ms(tstamp),
                    "actual": actual,
                    "inSample": ins,
                    "forecast": None,
                    "lower": None,
                    "upper": None,
                }
            )
    # Reserve: hent rå 113-anrop de siste LOOKBACK_H timene
    else:
        inbound_113 = df[df["is_inbound"]].copy()
        if "CallTypeText" in inbound_113.columns:
            ct = inbound_113["CallTypeText"].astype(str).str.strip()
            inbound_113 = inbound_113[ct.str.startswith("113")]
        inbound_113["RingingDateTimeUtc"] = pd.to_datetime(
            inbound_113["RingingDateTimeUtc"], utc=True, errors="coerce"
        )
        inbound_113 = inbound_113.dropna(subset=["RingingDateTimeUtc"])
        hist_series = (
            inbound_113.set_index("RingingDateTimeUtc").sort_index().resample("h").size()
        )
        hist_start = first_fc_ts - pd.Timedelta(hours=LOOKBACK_H)
        hist_end = first_fc_ts - pd.Timedelta(hours=1)
        hist_window = hist_series.loc[hist_start:hist_end]
        if not hist_window.empty:
            hix = hist_window.index
            if hix.tz is None:
                hix = hix.tz_localize("UTC")
            else:
                hix = hix.tz_convert("UTC")
            for tstamp, cnt in zip(hix, hist_window.values.astype(float)):
                rows.append(
                    {
                        "ts": _ts_ms(tstamp),
                        "actual": float(cnt),
                        "inSample": None,
                        "forecast": None,
                        "lower": None,
                        "upper": None,
                    }
                )

    # Prognose-rader (nowTs og fremover)
    # Berik med holdout-sannhetsdata der tilgjengelig (backtest-modus)
    holdout_map = holdout_actual_by_ts_ms or {}
    answered_map = holdout_answered_by_ts_ms or {}
    answered10_map = holdout_answered10_by_ts_ms or {}
    incoming_cats_map = holdout_incoming_cats_by_ts_ms or {}
    answer_stats_map = holdout_answer_stats_by_ts_ms or {}
    for _, row in hourly_fc.iterrows():
        ts = pd.to_datetime(row["datetime"], utc=True)
        ts_ms = _ts_ms(ts)
        rows.append(
            {
                "ts": ts_ms,
                "actual": float(holdout_map[ts_ms]) if ts_ms in holdout_map else None,
                "answered": float(answered_map[ts_ms]) if ts_ms in answered_map else None,
                "answeredWithin10": float(answered10_map[ts_ms]) if ts_ms in answered10_map else None,
                "incomingCategories": incoming_cats_map.get(ts_ms),
                "answerStats": answer_stats_map.get(ts_ms),
                "inSample": None,
                "forecast": float(row["forecast"]),
                "lower": float(row["lower"]),
                "upper": float(row["upper"]),
            }
        )

    rows.sort(key=lambda r: r["ts"])
    payload = {
        "nowTs": now_ts,
        "trainingDaysUsed": int(training_days_used),
        "series": rows,
    }
    return payload, int(training_days_used)


# CLI-inngangspunkt

def main() -> int:
    p = argparse.ArgumentParser(description="Export hourly 113 SARIMAX forecast as JSON.")
    p.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="AMK data directory (default: <repo>/data/student_data or AMK_DATA_DIR env).",
    )
    p.add_argument(
        "--central-prefix",
        default=None,
        help=f"Central filter (default: {DEFAULT_CENTRAL_PREFIX} or AMK_CENTRAL_PREFIX env).",
    )
    p.add_argument("--horizon-hours", type=int, default=4, help="Forecast horizon (hours).")
    p.add_argument(
        "--exclude-covid",
        action="store_true",
        help="Exclude COVID period from training (default: include COVID via exog).",
    )
    p.add_argument(
        "--no-regional-exog",
        action="store_true",
        help="Disable regional weather/road exogenous (default: on).",
    )
    p.add_argument(
        "--training-days",
        type=int,
        default=None,
        help="Optional training window in days (omit for all data).",
    )
    p.add_argument(
        "--as-of",
        default=None,
        help=(
            "Freeze time for forecasting (UTC). Rows after this timestamp are ignored. "
            "Accepts e.g. 2026-01-01 or 2026-01-01T00:00:00Z."
        ),
    )
    args = p.parse_args()

    # 1. Finn datakatalog og sentralprefiks
    repo_root = Path(__file__).resolve().parents[2]
    data_dir = args.data_dir or Path(
        os.environ.get("AMK_DATA_DIR", str(repo_root / "dashboard" / "data" / "sample_data"))
    )
    central = args.central_prefix or os.environ.get("AMK_CENTRAL_PREFIX", DEFAULT_CENTRAL_PREFIX)
    exclude_file = os.environ.get("AMK_EXCLUDE_FILE")

    if not data_dir.is_dir():
        print(
            json.dumps(
                {
                    "error": f"Data directory not found: {data_dir}",
                    "nowTs": None,
                    "trainingDaysUsed": 0,
                    "series": [],
                }
            ),
            file=sys.stdout,
        )
        return 1

    # 2. Last treningsdata (unntatt eventuell holdout-fil)
    df = _load_with_optional_excluded_file(data_dir, central_prefix=central, exclude_file=exclude_file)
    if df.empty:
        print(
            json.dumps(
                {
                    "error": "No rows loaded (check AMK_CENTRAL_PREFIX and files in data dir).",
                    "nowTs": None,
                    "trainingDaysUsed": 0,
                    "series": [],
                }
            ),
            file=sys.stdout,
        )
        return 1

    # 3. Last holdout-data for backtest-modus
    holdout_actual_by_ts_ms, holdout_answered_by_ts_ms, holdout_answered10_by_ts_ms, holdout_incoming_cats_by_ts_ms, holdout_answer_stats_by_ts_ms, holdout_first_ts = _load_excluded_holdout_hourly(
        data_dir, central_prefix=central, exclude_file=exclude_file
    )
    # 4. Bruk --as-of-filter
    as_of_input = args.as_of
    if as_of_input is None and holdout_first_ts is not None:
        # Simuler "nå" som dagen før holdout-filen starter.
        as_of_input = (holdout_first_ts - pd.Timedelta(days=1)).isoformat()

    if as_of_input:
        as_of = pd.to_datetime(as_of_input, utc=True, errors="coerce")
        if pd.isna(as_of):
            print(
                json.dumps(
                    {
                        "error": f"Invalid --as-of timestamp: {as_of_input}",
                        "nowTs": None,
                        "trainingDaysUsed": 0,
                        "series": [],
                    }
                ),
                file=sys.stdout,
            )
            return 1
        ts = pd.to_datetime(df["RingingDateTimeUtc"], utc=True, errors="coerce")
        df = df.loc[ts.notna() & (ts <= as_of)].copy()
        if df.empty:
            print(
                json.dumps(
                    {
                        "error": f"No rows at or before as-of timestamp: {as_of.isoformat()}",
                        "nowTs": None,
                        "trainingDaysUsed": 0,
                        "series": [],
                    }
                ),
                file=sys.stdout,
            )
            return 1

    # 5. Kjør prognose og skriv JSON til stdout
    add_covid_exog = not args.exclude_covid
    use_regional = not args.no_regional_exog
    effective_horizon = int(args.horizon_hours)
    # Utvid horisonten til å dekke alle holdout-timer i backtest-modus
    if holdout_actual_by_ts_ms:
        effective_horizon = max(effective_horizon, len(holdout_actual_by_ts_ms))

    payload, _ = build_series(
        df,
        horizon_hours=effective_horizon,
        exclude_covid=args.exclude_covid,
        add_covid_exog=add_covid_exog,
        training_days=args.training_days,
        use_regional_exogenous=use_regional,
        holdout_actual_by_ts_ms=holdout_actual_by_ts_ms,
        holdout_answered_by_ts_ms=holdout_answered_by_ts_ms,
        holdout_answered10_by_ts_ms=holdout_answered10_by_ts_ms,
        holdout_incoming_cats_by_ts_ms=holdout_incoming_cats_by_ts_ms,
        holdout_answer_stats_by_ts_ms=holdout_answer_stats_by_ts_ms,
    )
    json.dump(payload, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
