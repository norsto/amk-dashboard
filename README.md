# Dronning Maud – AMK prognosedashboard

Prototype utviklet som del av en bacheloroppgave ved AMK (Akuttmedisinsk
kommunikasjonssentral). Systemet prognostiserer innkommende 113-anrop på
time- og dagnivå basert på historiske eksportdata, værdata og
trafikkindeks, og presenterer resultatene i et interaktivt Streamlit-
dashboard.

**Tidsmal:** Daglig aggregering og figurer bruker **UTC-kalenderdøgn**
**[00:00, neste dag 00:00]** (midnatt til midnatt). Se `dashboard/calendar_conventions.py`.

## Modell

- **SARIMAX** (Seasonal ARIMA med eksogene variabler).
- Ordre: `(1,1,1)` med sesongkomponent `(1,0,1,24)` for timevis modell.
- Eksogene variabler:
  - Kalender: vintersesong, helg
  - Helligdagsfamilie: ordinær helligdag, dagen før/etter, inneklemte
    virkedager ("bridge"), jule- og påskeperiode, 17. mai-dager
  - Ukessesong: Fourier-termer (K=3 harmoniske, S=168 timer)
  - Regime: COVID-dummy
  - Regionale vær- og trafikkdata når tilgjengelig
- **Responsserie: kun 113-anrop (inbound).** Andre inngående samtaler
  (IVR, intercom, generelle henvendelser, ambulansebestilling) er
  ekskludert fordi de ikke reflekterer operativ kapasitetsbehov og
  kun introduserer støy i treningsgrunnlaget.
- **Datakilde: anonymiserte AMK-eksportdata** med prefiks `sd`. Etter
  filtrering til 113-anrop inneholder serien data fra desember 2025
  til juni 2026, som gir robuste parameter-estimater og backtest.
- Validert ytelse: **MAE ≈ 6.9 anrop/time** på 4-timers horisont
  (σ ≈ 4.2, median ≈ 6.0), målt som gjennomsnitt over en
  **rolling-origin backtest med 30 test-punkter** spredt over siste
  60 dager og varierte start-timer (4, 10, 16, 22 UTC). Ved matchet
  365-dagers treningsvindu slår SARIMAX alle tre baselines på
  horisonter 2–8 t: Naive (7.8–13.1), Seasonal naive (13.0–14.4)
  og (ukedag, time)-klimatologi (9.7–11.4). SARIMAX har også
  lavest variabilitet mellom test-punkter (σ = 4.1–5.0 på 2–8 t).
  På 24-timers horisont konvergerer klimatologi (MAE 9.6) og slår
  SARIMAX (MAE 11.8) – forventet adferd når kortsiktig autokorrelasjon
  ikke lenger er informativ. Sensitivitetsanalyse viser at 365 dager
  er optimalt treningsvindu (730 dager gir ingen ytterligere gevinst).

  Sammenlignet med versjon 3 av modellen (uten 113-filter, enkel
  helligdags-dummy, ingen Fourier) er dette en **MAE-reduksjon på
  33 %** (fra 10.24 til 6.90 på 4 t) og en σ-reduksjon på 39 %
  (fra 6.92 til 4.19). Forbedringen kommer fra (i) støyreduksjon ved
  113-filter, (ii) utvidet helligdagsstruktur som fanger nabodagseffekter
  og periodiske kalenderregimer, og (iii) eksplisitt ukessesong via
  Fourier-termer uten å tredoble estimeringstiden.

Se detaljert statistisk rasjonale i modulheaderen til
`dashboard/forecast_model.py`.

## Krav

- Python 3.11 eller nyere
- Avhengigheter installeres med:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r dashboard/requirements.txt
```

## Kjøre dashboardet

Plasser AMK-eksportfilene i `dashboard/data/sample_data/`. **Alle** filer
som tilhører valgt sentral lastes inn, også fra **undermapper**. Sett
`AMK_CENTRAL_PREFIX` til prefikset som matcher filnavnene dine (standard
`sd` — filnavn som starter med `sd` eller inneholder `_sd_` / `-sd_`).
Flere del-eksporter slås sammen; ved samme `id` vinner **nyeste fil**
(etter filens endringstid). Start Streamlit-appen fra prosjektroten:

```bash
streamlit run dashboard/app.py
```

Appen åpnes automatisk i nettleseren på `http://localhost:8501`.

For versjonert og anonymisert demo-data, bruk filene i
`dashboard/data/sample_data/` (desember 2025 til juni 2026).
Se `dashboard/data/sample_data/README.md` for rask oppsett til demo.

## Tester

Enhetstester dekker datoparsing og kritiske invariante egenskaper ved
prognosemodellen.

```bash
pip install pytest
pytest tests/ -v
```

Testene benytter syntetiske data, slik at suiten kan kjøres uten tilgang
til ekte AMK-eksporter.

## Filstruktur

```
dronning-maud/
├── dashboard/
│   ├── app.py                   # Streamlit-inngangspunkt
│   ├── forecast_model.py        # SARIMAX-prognosemotor
│   ├── data_loader.py           # Robust innlesing av AMK-eksporter
│   ├── regional_exogenous.py    # Vær + trafikk (regional kobling)
│   ├── exogenous_features.py    # Kalender-/sesongegenskaper
│   ├── amk_regions.py           # Geografisk inndeling
│   ├── data/
│   │   └── sample_data/         # AMK-eksportfiler (ikke i git)
│   └── requirements.txt
├── tests/
│   ├── conftest.py              # Fixtures (syntetiske data)
│   ├── test_data_loader.py
│   └── test_forecast_model.py
├── diagnostikk.ipynb            # Analyse-notebook for oppgaven
├── README.md
└── LICENSE
```

## Personvern

All modellering skjer på aggregerte telledata (antall anrop per
time/dag). Ingen personidentifiserbar informasjon benyttes eller lagres
av systemet. Rådata i `dashboard/data/` skal ikke versjoneres – legg til
i `.gitignore` før første commit.

## Lisens

Se `LICENSE`.