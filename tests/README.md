# Tester

Enhetstester for datapipeline og prognosemodell.

## Kjøre testene

```bash
pip install pytest
pytest tests/ -v
```

## Testomfang

| Testfil | Dekker |
|---|---|
| `test_data_loader.py` | Robust datoparsing (ISO + europeisk format), retning-deteksjon |
| `test_forecast_model.py` | COVID-regimeindikator, data-preprosessering, forecast-invariante egenskaper |

## Fixtures

`conftest.py` inneholder `synthetic_amk_df` — et syntetisk AMK-datasett
generert med kjent struktur (døgnsyklus, ukestruktur, to års data). Bruk
av syntetiske data i stedet for ekte AMK-eksporter sikrer at testsuiten
kan kjøres uten tilgang til sensitiv driftsdata, og er reproduserbar på
tvers av maskiner.
