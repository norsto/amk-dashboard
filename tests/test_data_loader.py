"""
Tester for `data_loader._parse_datetime_column` og robust datoinnlesing.

Bakgrunn: Flere AMK-eksportfiler brukte europeisk datoformat (dd.mm.yyyy)
mens andre brukte ISO-format. En tidligere implementasjon forkastet
europeisk-formaterte filer i stillhet, hvilket medførte at ~685 000 rader
og ~620 dager med data falt ut av modelleringsgrunnlaget.

Disse testene sikrer at begge formatene tolkes korrekt.
"""
from __future__ import annotations

import os
import time

import pandas as pd

from data_loader import (
    _parse_datetime_column,
    _process_amk_data,
    file_matches_central_prefix,
    find_amk_data_files,
    load_amk_data_from_directory,
)


# Datoformat-parsing
# Tester at _parse_datetime_column håndterer ISO, europeisk og blandet format,
# alltid returnerer UTC-tidssone, og setter NaT for ugyldige verdier.

class TestParseDatetimeColumn:
    def test_iso_format_parses_correctly(self):
        # Standard ISO-format (YYYY-MM-DD HH:MM:SS) skal tolkes korrekt
        s = pd.Series(["2023-06-27 10:15:42", "2023-06-27 11:00:00"])
        parsed = _parse_datetime_column(s)
        assert parsed.iloc[0].year == 2023
        assert parsed.iloc[0].month == 6
        assert parsed.iloc[0].day == 27
        assert parsed.iloc[0].hour == 10

    def test_european_format_parses_correctly(self):
        # Europeisk format (DD.MM.YYYY HH:MM:SS) skal ikke forveksle dag og måned
        s = pd.Series(["13.04.2021 00:16:31", "13.07.2021 14:23:05"])
        parsed = _parse_datetime_column(s)
        assert parsed.iloc[0].year == 2021
        assert parsed.iloc[0].month == 4
        assert parsed.iloc[0].day == 13
        assert parsed.iloc[1].month == 7

    def test_mixed_formats_in_same_column(self):
        # Samme kolonne kan inneholde begge formater — begge skal tolkes riktig
        s = pd.Series([
            "2023-06-27 10:15:42",
            "13.04.2021 00:16:31",
            "2024-12-31 23:59:59",
        ])
        parsed = _parse_datetime_column(s)
        assert parsed.iloc[0].year == 2023 and parsed.iloc[0].month == 6
        assert parsed.iloc[1].year == 2021 and parsed.iloc[1].month == 4
        assert parsed.iloc[2].year == 2024 and parsed.iloc[2].month == 12

    def test_returns_utc_timezone(self):
        # Alle tidsstempler skal lokaliseres til UTC uavhengig av inputformat
        s = pd.Series(["2023-06-27 10:15:42"])
        parsed = _parse_datetime_column(s)
        assert parsed.iloc[0].tzinfo is not None
        assert str(parsed.iloc[0].tzinfo) == "UTC"

    def test_invalid_values_become_nat(self):
        # Ugyldige strenger skal bli NaT, ikke kaste unntak
        s = pd.Series(["invalid_date", "2023-06-27 10:15:42"])
        parsed = _parse_datetime_column(s)
        assert pd.isna(parsed.iloc[0])
        assert pd.notna(parsed.iloc[1])


# Filprefiks-matching
# Tester at file_matches_central_prefix finner prefiks både i starten av
# filnavnet og innebygd, og ekskluderer filer med feil prefiks.

class TestFileMatchesCentralPrefix:
    def test_starts_with_prefix(self):
        # Prefiks i starten av filnavnet skal matches
        assert file_matches_central_prefix("sd_2026_april.csv", "sd") is True

    def test_prefix_embedded_in_name(self):
        # Prefiks innebygd i filnavnet (etter skilletegn) skal også matches
        assert file_matches_central_prefix("Export_sd_april2026.xlsx", "sd") is True
        assert file_matches_central_prefix("AMK-sd_DEL2.csv", "sd") is True

    def test_other_central_excluded(self):
        # Filer uten riktig prefiks skal ikke inkluderes
        assert file_matches_central_prefix("other_2025.csv", "sd") is False


# Filsøk i katalog
# Tester at find_amk_data_files søker rekursivt i underkatalog og
# sorterer resultater etter modifikasjonstidspunkt (eldste først).

class TestFindAmkDataFiles:
    def test_includes_subdirectory(self, tmp_path):
        # Filer i underkatalog skal inkluderes i resultatet
        sub = tmp_path / "arkiv"
        sub.mkdir()
        (tmp_path / "sd_root.csv").write_text("x", encoding="utf-8")
        (sub / "sd_nested.csv").write_text("x", encoding="utf-8")
        found = {p.name for p in find_amk_data_files(tmp_path, central_prefix="sd")}
        assert found == {"sd_root.csv", "sd_nested.csv"}

    def test_sorts_by_mtime(self, tmp_path):
        # Eldre fil (lavere mtime) skal komme først i sortert rekkefølge
        a = tmp_path / "sd_a.csv"
        b = tmp_path / "sd_b.csv"
        a.write_text("x", encoding="utf-8")
        b.write_text("x", encoding="utf-8")
        old = time.time() - 100
        os.utime(a, (old, old))
        os.utime(b, (time.time(), time.time()))
        names = [p.name for p in find_amk_data_files(tmp_path, central_prefix="sd")]
        assert names == ["sd_a.csv", "sd_b.csv"]


# Sammenslåing og deduplisering
# Tester at rader med samme id dedupliseres slik at nyeste fil vinner —
# kritisk for overlappende månedlige eksporter.

class TestLoadMergeDedup:
    def test_duplicate_id_keeps_row_from_newer_file(self, tmp_path):
        # id=100 finnes i begge filer; nyeste fil (part2) har 10:30 — den skal beholdes
        csv_common = (
            "id;RingingDateTimeUtc;Direction;CallTypeText\n"
            "100;01.06.2024 10:00:00;inbound;113\n"
            "101;01.06.2024 11:00:00;inbound;113\n"
        )
        csv_override = (
            "id;RingingDateTimeUtc;Direction;CallTypeText\n"
            "100;01.06.2024 10:30:00;inbound;113\n"
        )
        f1 = tmp_path / "sd_part1.csv"
        f2 = tmp_path / "sd_part2.csv"
        f1.write_text(csv_common, encoding="utf-8")
        f2.write_text(csv_override, encoding="utf-8")
        old = time.time() - 200
        os.utime(f1, (old, old))
        os.utime(f2, (time.time(), time.time()))
        df = load_amk_data_from_directory(tmp_path, central_prefix="sd")
        # Skal ha 2 unike rader (id=100 og id=101)
        assert len(df) == 2
        row100 = df.loc[df["id"].astype(str) == "100"].iloc[0]
        # id=100 skal ha tidspunktet fra nyeste fil (10:30, ikke 10:00)
        assert pd.Timestamp(row100["RingingDateTimeUtc"]).hour == 10
        assert pd.Timestamp(row100["RingingDateTimeUtc"]).minute == 30


# Retningskolonne -> is_inbound
# Tester at _process_amk_data setter is_inbound korrekt fra Direction-kolonnen,
# og faller tilbake til True når kolonnen mangler.

class TestProcessAmkData:
    def test_inbound_detection_from_direction(self):
        # "inbound" og "in" skal gi True; "outbound" skal gi False
        df = pd.DataFrame({
            "RingingDateTimeUtc": ["2023-06-27 10:15:42"] * 3,
            "Direction": ["inbound", "outbound", "in"],
        })
        out = _process_amk_data(df)
        assert out["is_inbound"].tolist() == [True, False, True]

    def test_missing_direction_column_defaults_to_inbound(self):
        # Mangler Direction-kolonne — skal standardisere til True (innkommende)
        df = pd.DataFrame({
            "RingingDateTimeUtc": ["2023-06-27 10:15:42"],
        })
        out = _process_amk_data(df)
        assert bool(out["is_inbound"].iloc[0]) is True