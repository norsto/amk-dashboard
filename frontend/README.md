# AMK Sentral Dashboard - Frontend
Next.js 16-dashbord som presenterer sanntids- og prognosedata for AMK 113 nødmeldetjenesten. Utviklet som del av et bachelorprosjekt.

---

## Arkitekturoversikt

```
page.tsx (asynkron serverkomponent)
  ├── getForecast113Series()   → kjører SARIMAX Python-script (3-5 min kaldt, cachet 1 t)
  └── getDashboardMetrics()    → kjører metrikk-script (~2 sek, ingen cache)
        │
        └── DashboardRuntime.tsx (klientkomponent)
              ├── AnswerTimeContainer     ← useMetrics-hook → /api/metrics (60 sek polling)
              ├── IncomingCallsContainer  ← useMetrics-hook → /api/metrics (60 sek polling)
              ├── QueuesContainer         ← useMetrics-hook + seeded RNG
              ├── PrognosisChartContainer ← /api/forecast-113 (10 min polling)
              ├── Clock                   ← systemtid
              └── Messages                ← hardkodet (prototype)
```

Begge Python-scriptene startes som underprosesser fra Node.js. Scriptene skriver JSON til stdout; TypeScript-siden leser og parser dette. Det kjører ingen HTTP-server på Python-siden.

---

## Forutsetninger
| Verktøy | Minimumsversjon |
|------|----------------|
| Node.js | 18 |
| npm | 9 |
| Python | 3.9 |
| Python packages | se `../dashboard/requirements.txt` |

---

## Oppsett
```bash
# 1. Installer Python-dependencies (fra reporoten)
pip install -r dashboard/requirements.txt

# 2. Installer Node-dependencies
cd frontend
npm install

# 3. Opprett env filen
cp .env.local.example .env.local   # eller opprett fra bunnen av (se nedenfor)
```

### `.env.local` variabler

```env
# Path til katalogen som inneholder sample CSV-filer.
# Sett denne til dashboard/data/sample_data for demoen.
AMK_DATA_DIR=C:\Users\you\dronning-maud\dashboard\data\sample_data

# Prefiks som matcher filnavnene i AMK_DATA_DIR.
# Eksempel: "sd" matcher sd_2026-01_sample.csv
AMK_CENTRAL_PREFIX=sd

# Python executable (bruk "python" på Windows hvis "python3" ikke er i PATH)
FORECAST_113_PYTHON=python

# Cache-levetid for SARIMAX-prognose-payloaden (millisekunder).
# Standard: 3 600 000 (1 time). Sett til 0 for å deaktivere caching.
FORECAST_113_CACHE_TTL_MS=600000

# Hard tidsbegrensning for SARIMAX Python-underprosessen (millisekunder).
# Sett til 0 for ingen grense - nødvendig med regionale eksogener (vær/trafikk).
FORECAST_113_EXEC_TIMEOUT_MS=0

# Sett til "1" for alltid å servere eksempeldata uten å kjøre Python.
# Nyttig for UI-utvikling når ingen datakatalog er tilgjengelig.
# FORECAST_113_FORCE_SAMPLE=1
```

---

## Runne utviklingsserveren
```bash
cd frontend
npm run dev
```

Åpne http://localhost:3000.

> **Tips til presentasjoner:** Start utviklingsserveren minst 10 minutter før du skal presentere. Den første forespørselen utløser SARIMAX-modelltilpasningen med regionale eksogener (3-5 min). Alle påfølgende forespørsler innenfor cache-vinduet serveres umiddelbart fra minnet.

---

## Prosjektstruktur
```
frontend/
├── src/
│   ├── app/
│   │   ├── page.tsx                  # Rotside — asynkron serverkomponent, henter data
│   │   ├── layout.tsx                # HTML-skall, fontlasting
│   │   ├── globals.css               # Designtokens, grid, InfoModal-uthevingsregler
│   │   ├── page.module.css           # 20×12 CSS Grid-layout
│   │   └── api/
│   │       ├── forecast-113/route.ts # GET /api/forecast-113
│   │       └── metrics/route.ts      # GET /api/metrics
│   │
│   ├── components/
│   │   ├── DashboardRuntime/         # Klient-orkestrerer — klokke, sim, diagramutsnitt
│   │   ├── AnswerTime/               # KPI-merke + svartidstabell
│   │   ├── IncomingCalls/            # Tabell over anropskategorier siste time
│   │   ├── Queues/                   # Kødybde per lokasjon
│   │   ├── PrognosisChart/           # Recharts-linjediagram med KI-band
│   │   ├── Clock/                    # Direktevisning av TT:MM-klokke
│   │   ├── Messages/                 # HDO operative meldinger
│   │   └── InfoModal/                # Gjenbrukbart portal-basert info-overlegg
│   │
│   ├── lib/
│   │   ├── getForecast113Series.ts   # SARIMAX-kjører + cache + reserve
│   │   ├── getDashboardMetrics.ts    # Metrikk-kjører + reserve
│   │   └── sampleForecast113Series.ts # Generator for syntetiske reservedata
│   │
│   ├── hooks/
│   │   └── useMetrics.ts             # Klientsiden polling-hook (60 sek intervall)
│   │
│   └── types/
│       └── forecast113.ts            # Felles TypeScript-typer
│
├── next.config.ts
├── package.json
└── tsconfig.json
```

---

## Nøkkelkomponenter

### `DashboardRuntime`
Den sentrale klientkomponenten. Mottar forhåndshentede data fra serverkomponenten og håndterer:

- **Simuleringsklokke** — mapper systemets veggklokkertid til prognoseserien slik at dashbordet viser data for gjeldende time uavhengig av hvilken måneds eksempeldata som er lastet.
- **Minutt-interpolasjon** — lineær interpolasjon mellom timerader for jevne KPI-oppdateringer.
- **Diagramvindu** — henter et 8-timers glidende vindu sentrert rundt «nå» for prognosediagrammet.

### `PrognosisChart`
Bygget på Recharts `ComposedChart`. Renderer:
- Blå hel linje — observerte 113-anropstall (historikk).
- Gul stiplet linje — SARIMAX-punktprognose (fremtid) + in-sample modelltilpasning (historikk).
- Lilla skravert område — 80 %-prediksjonsintervall (kun fremtid).
- Hvit vertikal linje — `nowTs` referanse («Nå»).

### `InfoModal`
React Portal rendret inn i `document.body`. Når åpen, legges en `modal-highlight-{class}` CSS-klasse til `<body>`, som via `globals.css`-regler løfter det relevante dashbordpanelet over det halvgjennomsiktige overlegget, slik at det er tydelig hvilket panel modalen forklarer.

### `useMetrics`
Poller `/api/metrics` hvert 60. sekund. Ved feil prøver den på nytt etter 15 sekunder. Mapper rå `CallTypeText`-etiketter fra AMK-eksporten til visningsetiketter før tilstanden oppdateres.

---

## Dataflyt
 \
```
Sample CSV-filer
      │
      ▼
Python-scripts (dashboard/tools/)
      │  stdout → JSON
      ▼
Next.js API-ruter (/api/forecast-113, /api/metrics)
      │  JSON-svar
      ▼
lib/-hentere (getForecast113Series, getDashboardMetrics)
      │  typede TypeScript-objekter
      ▼
page.tsx (serverrendering) → DashboardRuntime → components
```

---

## Eksempeldata

Katalogen `dashboard/data/sample_data/` inneholder anonymiserte sample CSV-filer som dekker desember 2025 – juni 2026. Disse filene har identisk struktur med den ekte produksjonseksporten, slik at dashbordet oppfører seg som om det er live. Sett `AMK_DATA_DIR` til denne katalogen i `.env.local` for å bruke dem.

---

## Kjente begrensninger (prototype)

- **Kødata** — kun Oslo finnes i eksempel-CSV-ene. `QueuesContainer` genererer plausible kø-oppføringer ved hjelp av en seeded RNG forankret til `nowTs`.
- **Meldingspanel** — hardkodet. Ingen live HDO-varslingsfeed.
- **Kategorietiketter** — eksempeldataene bruker `"113"` i stedet for `"113 akutt"`. `useMetrics`-hooken mapper disse via `CATEGORY_CONFIG`.
- **Konfidensintervaller** — brede med 90 dagers treningsdata (ikke tilstrekkelig for trange sesongmessige estimater). Smalere med ett fullt år.

---

## Tilgjengelige scripts

```bash
npm run dev    # Start utviklingsserver med hot reload
npm run build  # Produksjonsbygg
npm run start  # Start produksjonsserver (krever bygg først)
npm run lint   # ESLint
```