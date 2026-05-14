Valgfri veidata for regional konfigurasjon amk_oslo (se amk_regions.py).

Fil: road_incidents_hourly.csv (UTF-8)

Kolonner:
  datetime           ISO-8601 UTC, f.eks. 2024-03-15T14:00:00+00:00
  road_incidents_h   heltall: antall relevante trafikkhendelser/ulykker i dekningsområdet den timen

Hendelser kan hentes fra Statens vegvesen DATEX (krever konto) eller egne interne logger.
Uten denne filen settes road_incidents_h = 0; kjøreforhold-proxy (wx_driving_stress) kommer
fortsatt fra Open-Meteo for de samme geografiske punktene som i amk_regions.py.

Geografisk filter (bbox) for videre utvidelse: AMKRegion.road_bbox i amk_regions.py
