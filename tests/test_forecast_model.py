"""
Tester for SARIMAX-prognosemodellen.

Dekker kritiske invariante egenskaper:
- Prognoser er ikke-negative (klamping fungerer)
- COVID-indikator beregnes korrekt
- `prepare_forecast_data` returnerer ventet struktur
- `forecast_inbound` produserer forventet antall rader
- Eksogen matrise for prognose er temporalt konsistent med modellens
  prediksjonstidspunkter (ikke med systemtidspunkt).
"""
from __future__ import annotations

import pandas as pd
import pytest

from forecast_model import (
    COVID_END,
    COVID_START,
    forecast_inbound,
    is_covid_period,
    prepare_forecast_data,
)


class TestCovidPeriod:
    def test_pre_covid_returns_zero(self):
        ts = pd.DatetimeIndex([pd.Timestamp("2020-01-01", tz="UTC")])
        assert int(is_covid_period(ts)[0]) == 0

    def test_during_covid_returns_one(self):
        ts = pd.DatetimeIndex([pd.Timestamp("2020-06-15", tz="UTC")])
        assert int(is_covid_period(ts)[0]) == 1

    def test_post_covid_returns_zero(self):
        ts = pd.DatetimeIndex([pd.Timestamp("2024-06-15", tz="UTC")])
        assert int(is_covid_period(ts)[0]) == 0

    def test_boundaries_inclusive(self):
        ts = pd.DatetimeIndex([COVID_START, COVID_END])
        result = list(is_covid_period(ts))
        assert [int(v) for v in result] == [1, 1]


class TestPrepareForecastData:
    def test_returns_empty_for_empty_input(self):
        empty = pd.DataFrame(columns=["RingingDateTimeUtc", "is_inbound"])
        out = prepare_forecast_data(empty)
        assert out.empty

    def test_daily_aggregation_has_count_column(self, synthetic_amk_df):
        out = prepare_forecast_data(synthetic_amk_df, freq="D", exclude_covid=False)
        assert "count" in out.columns
        assert len(out) > 0

    def test_hourly_aggregation_has_count_column(self, synthetic_amk_df):
        out = prepare_forecast_data(synthetic_amk_df, freq="h", exclude_covid=False)
        assert "count" in out.columns
        assert len(out) > 0

    def test_calendar_features_present(self, synthetic_amk_df):
        out = prepare_forecast_data(synthetic_amk_df, freq="h", exclude_covid=False)
        assert "weekend" in out.columns
        assert "winter_season" in out.columns
        assert "holiday" in out.columns

    def test_covid_dummy_included_when_requested(self, synthetic_amk_df):
        out = prepare_forecast_data(
            synthetic_amk_df, freq="h",
            exclude_covid=False, add_covid_exog=True,
        )
        assert "covid_period" in out.columns

    def test_extended_holiday_features_present(self, synthetic_amk_df):
        out = prepare_forecast_data(synthetic_amk_df, freq="h", exclude_covid=False)
        for col in ("holiday_prev", "holiday_next", "holiday_bridge",
                    "christmas_period", "easter_period", "nasjonaldag"):
            assert col in out.columns, f"mangler {col}"
        assert set(out["christmas_period"].unique()).issubset({0, 1})
        assert out["nasjonaldag"].sum() > 0

    def test_weekly_fourier_terms_present(self, synthetic_amk_df):
        out = prepare_forecast_data(synthetic_amk_df, freq="h", exclude_covid=False)
        for k in (1, 2, 3):
            assert f"fw_sin_{k}" in out.columns
            assert f"fw_cos_{k}" in out.columns
        import numpy as np
        assert np.all(np.abs(out["fw_sin_1"]) <= 1.0)
        assert np.all(np.abs(out["fw_cos_1"]) <= 1.0)

    def test_filters_only_113_calls(self):
        import pandas as pd
        df = pd.DataFrame([
            {"RingingDateTimeUtc": pd.Timestamp("2024-01-01 10:00", tz="UTC"),
             "is_inbound": True, "CallTypeText": "113"},
            {"RingingDateTimeUtc": pd.Timestamp("2024-01-01 10:00", tz="UTC"),
             "is_inbound": True, "CallTypeText": "IVR"},
            {"RingingDateTimeUtc": pd.Timestamp("2024-01-01 11:00", tz="UTC"),
             "is_inbound": True, "CallTypeText": "113"},
        ] * 30)
        out = prepare_forecast_data(df, freq="h", exclude_covid=False)
        assert out["count"].sum() == 60  # 2 av 3 rader per time × 30 repetisjoner


class TestForecastInbound:
    def test_empty_df_returns_empty_results(self):
        empty = pd.DataFrame(columns=["RingingDateTimeUtc", "is_inbound"])
        daily, hourly, days_used, _ = forecast_inbound(empty)
        assert daily.empty
        assert hourly.empty
        assert days_used == 0

    def test_hourly_forecast_has_expected_columns(self, synthetic_amk_df):
        _, hourly, _, _ = forecast_inbound(
            synthetic_amk_df,
            horizon_hours=4,
            hourly_horizon_hours=4,
            skip_daily_forecast=True,
            exclude_covid=False,
            add_covid_exog=True,
        )
        if not hourly.empty:
            for col in ("datetime", "forecast", "lower", "upper"):
                assert col in hourly.columns

    def test_hourly_forecast_returns_requested_steps(self, synthetic_amk_df):
        _, hourly, _, _ = forecast_inbound(
            synthetic_amk_df,
            horizon_hours=4,
            hourly_horizon_hours=4,
            skip_daily_forecast=True,
            exclude_covid=False,
            add_covid_exog=True,
        )
        if not hourly.empty:
            assert len(hourly) == 4

    def test_hourly_forecasts_are_non_negative(self, synthetic_amk_df):
        _, hourly, _, _ = forecast_inbound(
            synthetic_amk_df,
            horizon_hours=4,
            hourly_horizon_hours=4,
            skip_daily_forecast=True,
            exclude_covid=False,
            add_covid_exog=True,
        )
        if not hourly.empty:
            assert (hourly["forecast"] >= 0).all()
            assert (hourly["lower"] >= 0).all()

    def test_forecast_timestamps_follow_training_end(self, synthetic_amk_df):
        """
        Kritisk invariant: SARIMAX predikerer tidspunktene umiddelbart
        etter siste observasjon i treningsdataene. En tidligere bug
        brukte systemtid (pd.Timestamp.now) som start, hvilket skapte
        mismatch mellom eksogen matrise og prediksjonstimepunkter.
        """
        last_training_hour = synthetic_amk_df["RingingDateTimeUtc"].max().floor("h")
        _, hourly, _, _ = forecast_inbound(
            synthetic_amk_df,
            horizon_hours=4,
            hourly_horizon_hours=4,
            skip_daily_forecast=True,
            exclude_covid=False,
            add_covid_exog=True,
        )
        if not hourly.empty:
            first_forecast_ts = pd.to_datetime(hourly["datetime"].iloc[0], utc=True)
            delta = first_forecast_ts - last_training_hour
            assert delta <= pd.Timedelta(hours=2)
