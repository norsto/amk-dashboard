"""
Felles tidsmal for AMK-prosjektet (dashboard, figurer, skript).

Internt bruker vi **UTC** slik det ligger i eksporten (`RingingDateTimeUtc`).

**Kalenderdøgn** («per dag», daglig ``resample("D")``, dekning-striper osv.)
er intervallet **[00:00, neste kalenderdag 00:00)** — midnatt til midnatt.

**Time-indeks 0–23** på akser betyr **starttidspunkt** for hver timesbøtte
innenfor det døgnet (00:00–01:00, …, 23:00–00:00). Døgnet «slutter» ved
neste midnatt, ikke ved kl. 23.
"""

# Kort, én linje til terminal / caption
CALENDAR_DAY_CAPTION_NO = (
    "Tidsmal: UTC-kalenderdøgn = 00:00 → neste dag 00:00. "
    "Time 0–23 = start av hver time i det døgnet."
)
