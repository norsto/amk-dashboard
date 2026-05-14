"""
Genererer demodata for AMK-dashboard
Simulerer realistisk trafikk med sesongvariasjon, ukedag og dag/natt-mønster
"""
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional


def generate_sample_amk_data(
    days: int = 60,
    base_calls_per_day: int = 150,
    output_path: Optional[Path] = None,
) -> pd.DataFrame:
    """
    Genererer realistisk AMK-demodata.
    - Inbound: ~70% av anrop, høyere på dagtid
    - Outbound: ~30%, mer jevnt fordelt
    - Økt trafikk i vintermåneder og helger
    """
    np.random.seed(42) # Fast seed -> reproduserbare demofiler
    end_date = min(datetime.utcnow(), datetime(2025, 12, 31, 23, 59, 59))
    start_date = end_date - timedelta(days=days)

    records = []
    record_id = 1

    current = start_date
    while current <= end_date:
        # Sesongfaktor: vinter (des-feb) har mer trafikk
        month = current.month
        winter_factor = 1.3 if month in [12, 1, 2] else 1.0
        weekend_factor = 1.15 if current.weekday() >= 5 else 1.0

        daily_calls = int(base_calls_per_day * winter_factor * weekend_factor * np.random.uniform(0.85, 1.15))

        day_start = current.replace(hour=0, minute=0, second=0, microsecond=0)
        for _ in range(daily_calls):
            # Time: høyere sannsynlighet 08-22 (dagtid)
            hour_weights = [0.3] * 8 + [1.2] * 14 + [0.5] * 2
            hour = np.random.choice(24, p=np.array(hour_weights) / sum(hour_weights))
            minute = np.random.randint(0, 60)
            second = np.random.randint(0, 60)
            ring_time = day_start + timedelta(hours=hour, minutes=minute, seconds=second)
            if ring_time > end_date:
                continue

            # 70% inbound, 30% outbound
            is_inbound = np.random.random() < 0.7
            direction = "Inbound" if is_inbound else "Outbound"

            answer_delay = np.random.exponential(15)  # sekunder
            release_delay = np.random.exponential(180) if is_inbound else np.random.exponential(120)

            answer_time = ring_time + timedelta(seconds=min(answer_delay, 120))
            release_time = answer_time + timedelta(seconds=min(release_delay, 3600))

            records.append({
                "id": record_id,
                "RingingDateTimeUtc": ring_time,
                "AnswerDateTimeUtc": answer_time,
                "ReleaseDateTimeUtc": release_time,
                "LocationTag": np.random.choice(["OSLO", "BERGEN", "TRONDHEIM", "STAVANGER"], p=[0.4, 0.25, 0.2, 0.15]),
                "CallTypeText": np.random.choice(["Emergency", "Urgent", "Routine"], p=[0.6, 0.3, 0.1]),
                "ReleaseReasonSourceText": "Operator" if np.random.random() < 0.8 else "Caller",
                "ReleaseReasonTargetText": "Completed",
                "Position": np.random.randint(1, 20),
                "AnonymOperator": f"OP{np.random.randint(100, 999)}",
                "Direction": direction,
                "AnonymSourceClip": "",
                "AnonymTargetExternalDialledNumber": "",
                "AnonymSourceDialledNumber": "",
            })
            record_id += 1

        current += timedelta(days=1)

    df = pd.DataFrame(records)
    df["RingingDateTimeUtc"] = pd.to_datetime(df["RingingDateTimeUtc"], utc=True)
    df["AnswerDateTimeUtc"] = pd.to_datetime(df["AnswerDateTimeUtc"], utc=True)
    df["ReleaseDateTimeUtc"] = pd.to_datetime(df["ReleaseDateTimeUtc"], utc=True)
    df["is_inbound"] = df["Direction"] == "Inbound"

    if output_path:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        # Excel støtter ikke timezone - konverter til naive UTC
        df_export = df.copy()
        for col in ["RingingDateTimeUtc", "AnswerDateTimeUtc", "ReleaseDateTimeUtc"]:
            if col in df_export.columns:
                df_export[col] = df_export[col].dt.tz_localize(None)
        df_export.drop(columns=["is_inbound"], errors="ignore").to_excel(output_path, index=False)

    return df


if __name__ == "__main__":
    from pathlib import Path
    data_dir = Path(__file__).parent / "data"
    df = generate_sample_amk_data(days=60, output_path=data_dir / "amk_demo.xlsx")
    print(f"Generert {len(df)} anrop til {data_dir / 'amk_demo.xlsx'}")
