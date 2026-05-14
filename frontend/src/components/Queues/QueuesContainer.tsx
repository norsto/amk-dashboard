/**
 * components/Queues/QueuesContainer.tsx - Kø-databeholder
 *
 * Genererer syntetiske men deterministiske kø-oppføringer seeded av metrikk-
 * tidsstempelet `nowTs`, og sender dem til Queues-visningskomponenten.
 *
 * Hvorfor syntetiske data?
 * Eksempel CSV-filene inneholder kun data for Oslo-lokasjonen, så den
 * reelle LocationTag-fordelingen er ikke representativ. For å presentere en
 * realistisk flerlokasjonsvisning under demoen genereres køantall ved hjelp av
 * en seeded pseudotilfeldig funksjon (`Math.sin`-basert RNG) hvis seed endres
 * hver gang metrikk-tidsstempelet fremskrider. Dette gjør at tallene varierer
 * naturlig over tid uten å kreve ekte kødata.
 *
 * Seeden sikrer at to komponenter som rendres samtidig med samme metrikk-payload
 * viser identiske verdier - ingen hydrerings-feil.
 *
 * I produksjon ville denne beholderen hente live kødata fra AMK-systemet
 * og sende det direkte til Queues, tilsvarende IncomingCallsContainer.
 */

"use client";
import { useState, useEffect } from "react";
import Queues from "./Queues";
import { useMetrics } from "@/hooks/useMetrics";

/* Fast sett med AMK-lokasjoner vist i køtabellen. */
const LOCATIONS = ["Oslo", "Bærum", "Eidsvoll", "Follo", "Halden"];

/* Genererer kø-oppføringer ved hjelp av en deterministisk seeded RNG.
 *
 * RNG-en er `sin`-basert: hver lokasjon bruker et annet offset for å sikre
 * ukorrelerte verdier. Seeden er metrikk-nowTs (UTC ms), slik at verdiene
 * oppdateres naturlig hver gang metrikk-dataene oppdateres.
 *
 * Verdiområder:
 *   count - 1 til 15 anrop i kø
 *   waitMinutes - 0 til 5 minutter
 */
function generateQueueEntries(seed: number) {
    const rng = (offset: number) => {
        const x = Math.sin(seed + offset) * 10000;
        return x - Math.floor(x);   // fraksjonsdel i [0, 1)
    };
    return LOCATIONS.map((location, i) => ({
        id: i + 1,
        location,
        count: Math.floor(rng(i) * 15) + 1,
        waitMinutes: Math.floor(rng(i + 10) * 6),
    }));
}

/* Nullverdi-standarder vist før den første metrikk-hentingen er fullført. */
const DEFAULT_ENTRIES = LOCATIONS.map((location, i) => ({
    id: i + 1,
    location,
    count: 0,
    waitMinutes: 0,
}));

export default function QueuesContainer() {
    const metrics = useMetrics();
    const [entries, setEntries] = useState(DEFAULT_ENTRIES);

    // Re-generer oppføringer hver gang metrikk-tidsstempelet endres.
    useEffect(() => {
        setEntries(generateQueueEntries(metrics?.nowTs ?? Date.now()));
    }, [metrics?.nowTs]);

    return (
        <Queues
            title="Kø i LGV – Nå"
            entries={entries}
            updatedAt={metrics ? new Date(metrics.nowTs) : new Date()}
        />
    );
}