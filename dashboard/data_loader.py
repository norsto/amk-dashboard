"""
AMK Data Loader - Laster og prosesserer AMK-sentral data fra Excel/CSV.

Støtter filnavn som: sd_2026-01_sample.csv, sd_2026-04_sample.xlsx, osv.
Når en mappe inneholder data fra flere sentraler, kan `central_prefix`
brukes for å filtrere kun én sentral. Alle matchende filer (også i
undermapper) slås sammen; nyere filer (mtime) lastes sist slik at duplikat-rader
med samme `id` fra overlappende eksporter erstattes av nyeste eksport.

Kalenderdøgn (daglig aggregering m.m.): **UTC**-døgn som intervallet
**[00:00, neste dag 00:00)** (midnatt til midnatt); se `calendar_conventions.py`.
"""
import pandas as pd
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional, Union, List

# Standard filnavnprefiks for datakatalogen. Endre denne konstanten eller
# sett AMK_CENTRAL_PREFIX i miljøet for å bytte prefiks.
DEFAULT_CENTRAL_PREFIX = "sd"

# Kolonnenavn fra AMK datasett
AMK_COLUMNS = [
    "id",
    "RingingDateTimeUtc",
    "AnswerDateTimeUtc",
    "ReleaseDateTimeUtc",
    "LocationTag",
    "CallTypeText",
    "ReleaseReasonSourceText",
    "ReleaseReasonTargetText",
    "Position",
    "AnonymOperator",
    "Direction",
    "AnonymSourceClip",
    "AnonymTargetExternalDialledNumber",
    "AnonymSourceDialledNumber",
]


def load_amk_data(file_path: Union[str, Path]) -> pd.DataFrame:
    """
    Laster AMK data fra Excel-fil.
    Støtter .xlsx og .xls formater.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Filen ble ikke funnet: {file_path}")

    if path.suffix.lower() in [".xlsx", ".xls"]:
        df = pd.read_excel(path)
    elif path.suffix.lower() == ".csv":
        # AMK-eksporter er ofte semikolon-separert; auto-sniff støtter også komma-CSV
        df = pd.read_csv(path, sep=None, engine="python")
    else:
        raise ValueError(f"Støttet ikke filformat: {path.suffix}")

    return _process_amk_data(df)


def file_matches_central_prefix(filename: str, central_prefix: str) -> bool:
    """
    True hvis filnavnet knyttes til valgt sentral.

    Støtter både ``sd_2026_...`` og navn der prefikset ligger inne i navnet,
    f.eks. ``Export_sd_april2026.csv``.
    """
    u = filename.upper()
    p = central_prefix.strip().upper()
    if not p:
        return True
    if u.startswith(p):
        return True
    if f"_{p}_" in u or f"-{p}_" in u:
        return True
    return False


def find_amk_data_files(
    data_dir: Union[str, Path],
    central_prefix: Optional[str] = None,
) -> List[Path]:
    """
    Finner AMK-datafiler i mappen (også i undermapper).

    Støtter mønstre som: sd_2026-01_sample.csv, sd_2026-04_sample.xlsx, osv.

    Filer sorteres etter **endringstid (mtime) stigende**, slik at nyere
    eksporter kommer sist i ``load_amk_data_from_directory`` — ved duplikat-``id``
    beholdes da raden fra den nyeste filen.

    Parameters
    ----------
    data_dir : str or Path
        Mappen som skal gjennomsøkes.
    central_prefix : str or None, default None
        Hvis satt (f.eks. "sd"), returneres filer som matcher
        :func:`file_matches_central_prefix`. Nyttig når mappen inneholder data
        fra flere sentraler (f.eks. student_data/).

    Returns
    -------
    List[Path]
        Sortert liste (mtime, deretter filnavn) for stabil lasterekkefølge.
    """
    data_dir = Path(data_dir)
    if not data_dir.exists():
        return []

    files: set[Path] = set()
    for pattern in ("*.xlsx", "*.xls", "*.csv", "**/*.xlsx", "**/*.xls", "**/*.csv"):
        for p in data_dir.glob(pattern):
            if p.is_file():
                try:
                    files.add(p.resolve())
                except OSError:
                    files.add(p)

    if central_prefix:
        files = {f for f in files if file_matches_central_prefix(f.name, central_prefix)}

    def _sort_key(path: Path) -> tuple:
        try:
            return (path.stat().st_mtime, path.name.lower())
        except OSError:
            return (0.0, path.name.lower())

    return sorted(files, key=_sort_key)


def load_amk_data_from_directory(
    data_dir: Union[str, Path],
    central_prefix: Optional[str] = None,
) -> pd.DataFrame:
    """
    Laster og kombinerer AMK-data fra alle filer i mappen.

    Parameters
    ----------
    data_dir : str or Path
        Mappen som inneholder AMK-filer.
    central_prefix : str or None, default None
        Valgfritt prefiks-filter (f.eks. "sd"). Se `find_amk_data_files`.
    """
    files = find_amk_data_files(data_dir, central_prefix=central_prefix)
    if not files:
        return pd.DataFrame()

    dfs = []
    for f in files:
        try:
            df = load_amk_data(f)
            if not df.empty:
                dfs.append(df)
        except Exception as e:
            # Logg feil men fortsett med andre filer
            import warnings
            warnings.warn(f"Kunne ikke laste {f.name}: {e}")

    if not dfs:
        return pd.DataFrame()

    combined = pd.concat(dfs, ignore_index=True)
    # Sorter etter RingingDateTimeUtc
    if "RingingDateTimeUtc" in combined.columns:
        combined = combined.sort_values("RingingDateTimeUtc").reset_index(drop=True)
    # Overlappende eksporter: behold én rad per unikt anrops-id (siste fil vinner)
    if "id" in combined.columns:
        id_ok = combined["id"].notna().sum() / max(len(combined), 1)
        if id_ok > 0.5:
            n_before = len(combined)
            combined = combined.drop_duplicates(subset=["id"], keep="last").reset_index(drop=True)
            if "RingingDateTimeUtc" in combined.columns:
                combined = combined.sort_values("RingingDateTimeUtc").reset_index(drop=True)
            if n_before > len(combined):
                import warnings
                warnings.warn(
                    f"Dedupliserte {n_before - len(combined)} rader med gjentatt `id` "
                    f"(nyere eksport prioriteres)."
                )
    return combined


def _normalize_calltype_text(s) -> str:
    """Retter tegnkoding (√∏→ø, √•→å) og trimmer CallTypeText."""
    if pd.isna(s):
        return "Ukjent"
    s = str(s).strip()
    if not s:
        return "Ukjent"
    # Retter vanlige tegnkoding-feil fra Excel/CSV
    s = s.replace("√∏", "ø").replace("√•", "å")
    s = s.replace("Ã¸", "ø").replace("Ã¥", "å")
    return s


def _parse_datetime_column(series: pd.Series) -> pd.Series:
    """
    Parser en datetime-kolonne robust.

    AMK-eksporter forekommer i to ulike formater:
      - ISO-format (f.eks. "2023-06-27 10:15:42")
      - Europeisk format (f.eks. "13.04.2021 00:16:31")

    Først forsøkes ISO/auto-parsing. Dersom dette gir manglende verdier
    (typisk fordi formatet er dd.mm.yyyy), forsøkes parsing på nytt med
    dayfirst=True slik at europeiske datoer tolkes riktig.
    """
    if series.empty:
        return pd.to_datetime(series, utc=True, errors="coerce")

    original_na = series.isna().sum()
    parsed = pd.to_datetime(series, utc=True, errors="coerce")
    failed = parsed.isna().sum() - original_na

    if failed > 0:
        parsed_eu = pd.to_datetime(
            series, utc=True, errors="coerce", dayfirst=True, format="mixed"
        )
        # Slå sammen: bruk EU-parsing kun der ISO-parsing feilet
        parsed = parsed.where(parsed.notna(), parsed_eu)

    return parsed


def _process_amk_data(df: pd.DataFrame) -> pd.DataFrame:
    """Prosesserer rå AMK data til brukbar format."""
    # Konverter datetime-kolonner (robust mot både ISO og dd.mm.yyyy)
    datetime_cols = ["RingingDateTimeUtc", "AnswerDateTimeUtc", "ReleaseDateTimeUtc"]
    for col in datetime_cols:
        if col in df.columns:
            df[col] = _parse_datetime_column(df[col])

    # Normaliser CallTypeText (retter tegnkoding, fjerner header-feil)
    if "CallTypeText" in df.columns:
        df["CallTypeText"] = df["CallTypeText"].apply(_normalize_calltype_text)
        df.loc[df["CallTypeText"] == "CallTypeText", "CallTypeText"] = "Ukjent"

    # Normaliser Direction for å skille inbound/outbound
    if "Direction" in df.columns:
        df["Direction"] = df["Direction"].astype(str).str.strip().str.lower()
        # Typiske verdier: "inbound", "outbound", "in", "out"
        df["is_inbound"] = df["Direction"].str.contains("in", case=False, na=False)
    else:
        df["is_inbound"] = True  # Default til inbound hvis kolonne mangler

    return df


def filter_by_period(
    df: pd.DataFrame,
    period: str,
    datetime_col: str = "RingingDateTimeUtc",
) -> pd.DataFrame:
    """
    Filtrerer data etter tidsperiode.
    period: "15m" | "30m" | "1h" | "2h" | "today" | "7d" | "30d"
    """
    if df.empty or datetime_col not in df.columns:
        return df

    now = pd.Timestamp.now(tz="UTC")
    df = df.copy()
    df[datetime_col] = pd.to_datetime(df[datetime_col], utc=True)

    if period == "15m":
        start = now - timedelta(minutes=15)
        return df[df[datetime_col] >= start]
    elif period == "30m":
        start = now - timedelta(minutes=30)
        return df[df[datetime_col] >= start]
    elif period == "1h":
        start = now - timedelta(hours=1)
        return df[df[datetime_col] >= start]
    elif period == "2h":
        start = now - timedelta(hours=2)
        return df[df[datetime_col] >= start]
    elif period == "today":
        start = now.normalize()
        return df[df[datetime_col] >= start]
    elif period == "7d":
        start = (now - timedelta(days=7)).normalize()
        return df[df[datetime_col] >= start]
    elif period == "30d":
        start = (now - timedelta(days=30)).normalize()
        return df[df[datetime_col] >= start]
    else:
        return df


def get_inbound_outbound_stats(df: pd.DataFrame) -> dict:
    """Henter statistikk for inbound vs outbound anrop."""
    if df.empty:
        return {"inbound": 0, "outbound": 0, "total": 0}

    inbound = df["is_inbound"].sum() if "is_inbound" in df.columns else 0
    outbound = len(df) - inbound
    return {
        "inbound": int(inbound),
        "outbound": int(outbound),
        "total": len(df),
    }


def aggregate_by_hour(df: pd.DataFrame, datetime_col: str = "RingingDateTimeUtc") -> pd.DataFrame:
    """Aggregerer anrop per time (timebøtte [t, t+1h) med starttid t)."""
    if df.empty or datetime_col not in df.columns:
        return pd.DataFrame()

    df = df.copy()
    df["hour"] = pd.to_datetime(df[datetime_col]).dt.floor("h")
    return df.groupby("hour").size().reset_index(name="count")


def aggregate_by_day(df: pd.DataFrame, datetime_col: str = "RingingDateTimeUtc") -> pd.DataFrame:
    """Aggregerer anrop per UTC-kalenderdøgn (00:00 → neste dag 00:00) for plotting."""
    if df.empty or datetime_col not in df.columns:
        return pd.DataFrame()

    df = df.copy()
    df["date"] = pd.to_datetime(df[datetime_col]).dt.date
    return df.groupby("date").size().reset_index(name="count")


def aggregate_by_interval(
    df: pd.DataFrame,
    minutes: int = 15,
    datetime_col: str = "RingingDateTimeUtc",
) -> pd.DataFrame:
    """Aggregerer anrop per kvarter (15 min) eller annen intervall."""
    if df.empty or datetime_col not in df.columns:
        return pd.DataFrame()

    df = df.copy()
    df[datetime_col] = pd.to_datetime(df[datetime_col])
    df["interval"] = df[datetime_col].dt.floor(f"{minutes}min")
    return df.groupby("interval").size().reset_index(name="count")


def get_answer_time_stats(
    df: pd.DataFrame,
    target_seconds: float = 10,
    target_pct: float = 90,
) -> dict:
    """
    Beregner svarprosent og avvik fra tidskravet (kvalitetsindikator).
    Svarprosent = andel anrop besvart innen target_seconds (f.eks. 10 sek).
    Mål: target_pct (f.eks. 90%) skal besvares innen tidskravet.
    """
    if df.empty or "RingingDateTimeUtc" not in df.columns or "AnswerDateTimeUtc" not in df.columns:
        return {
            "answered_within_target": 0,
            "total_answered": 0,
            "answer_rate_pct": 0,
            "target_pct": target_pct,
            "target_seconds": target_seconds,
            "deviation_seconds": None,
            "status": "ingen_data",
        }

    df = df.copy()
    df["RingingDateTimeUtc"] = pd.to_datetime(df["RingingDateTimeUtc"], utc=True)
    df["AnswerDateTimeUtc"] = pd.to_datetime(df["AnswerDateTimeUtc"], utc=True)
    df["answer_time_sec"] = (df["AnswerDateTimeUtc"] - df["RingingDateTimeUtc"]).dt.total_seconds()

    # Kun anrop som er besvart (har AnswerDateTimeUtc)
    answered = df[df["AnswerDateTimeUtc"].notna() & (df["answer_time_sec"] >= 0)]
    total_answered = len(answered)
    if total_answered == 0:
        return {
            "answered_within_target": 0,
            "total_answered": 0,
            "answer_rate_pct": 0,
            "target_pct": target_pct,
            "target_seconds": target_seconds,
            "deviation_seconds": None,
            "status": "ingen_data",
        }

    within_target = (answered["answer_time_sec"] <= target_seconds).sum()
    answer_rate_pct = (within_target / total_answered) * 100

    # Avvik: hvor langt unna 90% målet er vi? (positiv = over, negativ = under)
    deviation_pct = answer_rate_pct - target_pct
    # Grov estimat: median svartid for de som ikke traff målet
    over_target = answered[answered["answer_time_sec"] > target_seconds]
    if len(over_target) > 0:
        median_over = over_target["answer_time_sec"].median()
        deviation_seconds = median_over - target_seconds
    else:
        deviation_seconds = 0

    status = "ok" if answer_rate_pct >= target_pct else "under"
    return {
        "answered_within_target": int(within_target),
        "total_answered": total_answered,
        "answer_rate_pct": round(answer_rate_pct, 1),
        "target_pct": target_pct,
        "target_seconds": target_seconds,
        "deviation_seconds": round(deviation_seconds, 1) if deviation_seconds is not None else None,
        "median_answer_sec": round(answered["answer_time_sec"].median(), 1),
        "status": status,
    }


def get_calltype_stats(df: pd.DataFrame) -> pd.DataFrame:
    """Statistikk per anropstype (CallTypeText) - for kø per funksjon."""
    if df.empty or "CallTypeText" not in df.columns:
        return pd.DataFrame()

    return (
        df.groupby("CallTypeText", dropna=False)
        .size()
        .reset_index(name="antall")
        .sort_values("antall", ascending=False)
    )


# Prioritert rekkefølge for visning av CallTypeText (AMK-typer)
CALLTYPE_DISPLAY_ORDER = [
    "113", "Amb.best", "Generell", "Innmelding", "Nødetater",
    "HRS Trippelva", "Trippel med n", "Luftamb", "Intensivambu",
    "LA koordinato", "Operasjonsle", "R-AMK", "GammelLinje",
    "Intern", "Intercom", "PrioIntercom", "IVR-konf", "LGV-x",
    "Utgående", "Ukjent",
]


def get_calltype_inbound_outbound(df: pd.DataFrame) -> pd.DataFrame:
    """
    Fordeling per funksjon med inn/ut: antall inbound og outbound per CallTypeText.
    Sortert etter CALLTYPE_DISPLAY_ORDER der mulig.
    """
    if df.empty or "CallTypeText" not in df.columns or "is_inbound" not in df.columns:
        return pd.DataFrame()

    ct = (
        df.groupby(["CallTypeText", "is_inbound"], dropna=False)
        .size()
        .unstack(fill_value=0)
    )
    # Sorter: kjente typer først, deretter resten alfabetisk
    known = [c for c in CALLTYPE_DISPLAY_ORDER if c in ct.index]
    unknown = [c for c in ct.index if c not in CALLTYPE_DISPLAY_ORDER]
    ct = ct.reindex(known + sorted(unknown))
    return ct