# AMK Dashboard - Python-backend

SARIMAX-basert prognosemaskin og datapipeline for AMK 113-dashbordet. Denne backenden startes som en underprosess av Next.js-frontenden - den kjører **ikke** en HTTP-server.

---

## Oversikt

Backenden tilbyr to Python-scripts som Next.js-frontenden kjører ved behov:

| Script | Formål | Typisk kjøretid |
|--------|--------|----------------|
| `tools/export_forecast_113_for_next.py` | Kjører SARIMAX-modellen og skriver timevis prognose som JSON | 3-5 min (90-dagers vindu) |
| `tools/export_dashboard_metrics_for_next.py` | Beregner siste-times KPI-er fra CSV-dataene | ~2 sek |

Begge scriptene skriver ett enkelt JSON-objekt til stdout. Node.js-siden leser og parser dette. Feil rapporteres inne i JSON-payloaden eller via en ikke-null avslutt-kode.

---

## Modell

**Algoritme:** SARIMAX - Seasonal AutoRegressive Integrated Moving Average with eXogenous variables.

**Spesifikasjon:**
```
y_t = μ + Σ βⱼ · xⱼ,t + ARIMA(1,1,1) × Seasonal(1,0,1,24) + ε_t
```

**Treningsmål:** Kun timevis innkommende 113-anropstall. Andre innkommende anropstyper (IVR, Amb.best, intercom) filtreres ut fordi de følger andre volumsmønstre og introduserer støy.

**Eksogene variabler:**
- Kalender: vintersesong, helgeflagg
- Helligdager: selve dagen / dagen før / dagen etter / klemdag, juleperiode, påskeperiode, 17. mai
- Ukesesonalitet: Fourier-ledd (K=3 harmonier, S=168 timer)
- COVID-regime: binær dummy (mars 2020 – desember 2021)
- Regionalt: MET Norges værvarsler, Statens vegvesens trafikkflytindeks

**Validert ytelse (anonymiserte AMK-data, rullende-opprinnelse backtest, 30 testpunkter):**

| Horisont | MAE (anrop/time) | σ |
|----------|-----------------|---|
| 2 t | 6,5 | — |
| 4 t | 6,9 | 4,2 |
| 8 t | 8,8 | — |
| 24 t | 11,8 | — |

Ved 4 timers horisont med 365-dagers treningsvindu overgår SARIMAX alle basislinje-modeller: Naiv (MAE 7,8), Sesongnaiv (13,0) og klimatologi (9,7). 365-dagers vinduer er optimale; 730 dager gir ingen ytterligere forbedring.

---

## Modulstruktur

```
dashboard/
├── app.py                        # Streamlit-dashbord (frittstående, brukes ikke av Next.js)
├── data_loader.py                # CSV/XLSX-leser, kolonnenormalisering, deduplisering
├── forecast_model.py             # SARIMAX-modell: trening, tilpasning, prediksjonsintervaller
├── exogenous_features.py         # Vær (MET Norge/Frost), trafikk (Vegvesen) features
├── regional_exogenous.py         # Regional aggregering og caching av eksogene data
├── amk_regions.py                # AMK-dekningsområdedefinisioner (steder, vei-bbox, vekter)
├── calendar_conventions.py       # Felles UTC-kalenderkonvensjoner
├── met_norge_weather.py          # MET Norge Locationforecast 2.0 API-klient
├── requirements.txt              # Python-avhengigheter
│
├── tools/
│   ├── export_forecast_113_for_next.py       # ← Kalles av Next.js (prognose)
│   ├── export_dashboard_metrics_for_next.py  # ← Kalles av Next.js (metrikker)
│   ├── backtest_exog_weather.py              # Backtest med væreksogens
│   ├── run_figure_eval.py                    # Kjør figur/tabell-evaluering
│   ├── run_interval_coverage_backtest.py     # Dekningsbacktest for PI-evaluering
│   └── patch_figurer_eval_cells.py           # Verktøy for notatbokcellereparasjon
│
├── data/
│   ├── sample_data/              # Anonymiserte sample CSV-er for demoen (des. 2025 – jun. 2026)
│   ├── regional/
│   │   └── amk_oslo/             # Valgfrie lokale veihendelsesdata
│   └── regional_cache/           # Cachede vær-/trafikkAPI-svar
│
└── evaluation/
    └── figure_metrics.py         # Metrikkberegning for akademiske figurer
```

---

## Oppsett

### Python-avhengigheter

```bash
pip install -r dashboard/requirements.txt
```

Nøkkelpakker: `statsmodels` (SARIMAX), `pandas`, `numpy`, `holidays`, `requests` (MET/Vegvesen API-er), `openpyxl` (Excel-støtte).

### Datakatalog

Scriptene leter etter CSV-filer i `dashboard/data/sample_data/` som standard, eller i stien satt av `AMK_DATA_DIR` miljøvariabelen.

Filnavnkonvensjon: `sd_YYYY-MM_*.csv` (eller `.xlsx`). Konstanten `DEFAULT_CENTRAL_PREFIX` i `data_loader.py` styrer hvilket prefiks som matches.

---

## Kjøre scriptene direkte

Alle scripts bør kjøres med `dashboard/` som arbeidskatalog slik at Python-importer løses korrekt.

**Windows (PowerShell):**
```powershell
cd dashboard

# Kjør prognoseeksportøren:
$env:AMK_DATA_DIR = "C:\Users\noraj\dronning-maud\dashboard\data\sample_data"
$env:AMK_CENTRAL_PREFIX = "sd"
python tools/export_forecast_113_for_next.py --horizon-hours 8 --as-of 2026-05-12T14:00:00.000Z

# Kjør metrikk-eksportøren:
$env:AMK_DATA_DIR = "C:\Users\noraj\dronning-maud\dashboard\data\sample_data"
$env:AMK_CENTRAL_PREFIX = "sd"
python tools/export_dashboard_metrics_for_next.py --as-of 2026-05-12T14:00:00.000Z
```

**Mac/Linux:**
```bash
cd dashboard

# Kjør prognoseeksportøren:
AMK_DATA_DIR="/path/to/sample_data" AMK_CENTRAL_PREFIX="sd" \
python3 tools/export_forecast_113_for_next.py --horizon-hours 8 --as-of 2026-05-12T14:00:00.000Z

# Kjør metrikk-eksportøren:
AMK_DATA_DIR="/path/to/sample_data" AMK_CENTRAL_PREFIX="sd" \
python3 tools/export_dashboard_metrics_for_next.py --as-of 2026-05-12T14:00:00.000Z
```

Output er ett enkelt JSON-objekt på stdout. Feil returneres som en JSON-payload med et `"error"`-felt i stedet for å kaste unntak, slik at Node.js-kalleren alltid får parserbar output.

### Verifisere at eksogene variabler er inkludert

For å bekrefte at vær- og trafikkdata er inkludert i prognosemodellen:

**Windows (PowerShell):**
```powershell
cd dashboard
$env:AMK_DATA_DIR = "C:\Users\noraj\dronning-maud\dashboard\data\sample_data"
$env:AMK_CENTRAL_PREFIX = "sd"
python -c "
import sys; sys.path.insert(0, '.')
from data_loader import load_amk_data_from_directory
from forecast_model import prepare_forecast_data
df = load_amk_data_from_directory('data/sample_data', central_prefix='sd')
ts = prepare_forecast_data(df, freq='h', use_regional_exogenous=True, region_id='amk_oslo', exclude_covid=False, add_covid_exog=True)
print(list(ts.columns))
"
```

Hvis `wx_temp_c`, `wx_precip_mm`, `tv_flow_idx` vises i output er eksogene variabler aktivert.

---

## Miljøvariabler

| Variabel | Standard | Beskrivelse |
|----------|---------|-------------|
| `AMK_DATA_DIR` | `dashboard/data/sample_data` | Sti til CSV-datakatalogen |
| `AMK_CENTRAL_PREFIX` | `sd` | Filnavnprefiks for å velge én AMK-sentral |
| `AMK_EXCLUDE_FILE` | *(ikke satt)* | Holdout-filnavn å ekskludere fra trening (backtest-modus) |
| `MET_USER_AGENT` | `AMKDashboard/1.0 ...` | User-Agent for MET Norges API-forespørsler |

---

## Nøkkelmoduler

### `data_loader.py`
Laster og normaliserer AMK CSV/XLSX-eksporter. Nøkkelfunksjoner:
- Oppdager automatisk semikolon vs. komma som skilletegn.
- Legger til en `is_inbound` boolsk kolonne fra `Direction`-feltet.
- Dedupliserer rader med samme `id`, og beholder versjonen fra nyeste fil (håndterer overlappende månedlige eksporter).
- Filtrerer etter `central_prefix` slik at kataloger med flere sentraler støttes.

### `forecast_model.py`
Kjerne-SARIMAX-implementasjon. Nøkkelfunksjoner:
- `prepare_forecast_data()` — resampler rå anropsdata til timevis tidsserie, bruker COVID-filteret, legger til kalender- og Fourier-eksogene features.
- `forecast_inbound()` — tilpasser SARIMAX-modellen og returnerer punktprognoser med 80 %-prediksjonsintervaller. Returnerer både in-sample tilpasset hale og out-of-sample prognosehorisont.

### `exogenous_features.py`
Henter og cacher eksogene data fra eksterne API-er:
- **MET Norge Locationforecast 2.0** — temperatur, nedbør, vindhastighet per værstasjon.
- **Statens vegvesen Trafikkdata GraphQL API** — trafikkflytindeks etter ukedag/time (norsk lokaltid).
- **Frost (valgfritt)** — historiske værobservasjoner.

Alle API-kall har try/except-reserver slik at modelltreningenen aldri feiler på grunn av nettverksproblemer.

### `amk_regions.py`
Definerer det geografiske dekningsområdet for hver AMK-sentral som et sett med vektede værmålingsstasjoner og en vei-begrensningsboks. For øyeblikket er kun `amk_oslo` definert.

### `calendar_conventions.py`
Felles konstant som definerer UTC-kalenderkonvensjonen brukt gjennom hele prosjektet: en «kalenderdag» er `[00:00, neste dag 00:00)` UTC.

---

## Backtest / holdout-modus

Sett `AMK_EXCLUDE_FILE` til navnet på én månedlig CSV-fil for å aktivere holdout-evaluering:

**Windows (PowerShell):**
```powershell
cd dashboard
$env:AMK_DATA_DIR = "C:\Users\noraj\dronning-maud\dashboard\data\sample_data"
$env:AMK_CENTRAL_PREFIX = "sd"
$env:AMK_EXCLUDE_FILE = "sd_2026-05_sample.csv"
python tools/export_forecast_113_for_next.py --training-days 90 --horizon-hours 8
```

**Mac/Linux:**
```bash
cd dashboard
AMK_DATA_DIR="/path/to/sample_data" AMK_CENTRAL_PREFIX="sd" \
AMK_EXCLUDE_FILE="sd_2026-05_sample.csv" \
python3 tools/export_forecast_113_for_next.py --training-days 90 --horizon-hours 8
```

I denne modusen:
- Den navngitte filen ekskluderes fra treningssettet.
- Dens rader lastes separat og aggregeres til per-time faktisk/besvart/kategori/svartidsstatistikk-oppslagskart.
- Prognose-radene berikes med disse sannhetsverdiene slik at dashbordet viser reelle observerte data side om side med modellprognosen for direkte sammenligning.

---

## Tester

```bash
# Fra reporoten:
pytest tests/
```

Nøkkeltestmoduler:
- `tests/test_data_loader.py` — lasting, deduplisering, kolonnenormalisering.
- `tests/test_forecast_model.py` — modelltilpasning, dekning av prediksjonsintervall, kanttilfeller.

---

## Eksempeldata

`dashboard/data/sample_data/` inneholder anonymiserte CSV-filer for desember 2025 – juni 2026. Disse filene bruker samme skjema som den ekte AMK-eksporten slik at hele pipelinen (lasting → modelltilpasning → prognose → JSON-eksport) fungerer identisk med produksjon.

Eksempeldataene er tilstrekkelige for bachelorpresentasjonen, men må oppdateres etterpå. «Nå»-klokken i dashbordet er mappet til gjeldende veggklokkertid, slik at dashbordet alltid viser data for gjeldende time innenfor eksempeldataenes rekkevidde.

---

## Legge til en ny AMK-sentral
 
1. Legg til en `AMKRegion`-oppføring i `amk_regions.py` med dekningsstasjoner og vei-begrensningsboks.
2. Plasser CSV-filer med det nye prefikset (f.eks. `newprefix_YYYY-MM.csv`) i `AMK_DATA_DIR`.
3. Sett `AMK_CENTRAL_PREFIX=newprefix` når scriptene kalles.
4. Modellen trener automatisk på de nye dataene uten andre endringer.