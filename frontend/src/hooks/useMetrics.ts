/**
 * hooks/useMetrics.ts - Klientsiden metrikk-polling-hook
 *
 * Henter dashboard KPI-payload fra /api/metrics ved montering og oppdaterer
 * deretter hvert 30. sekund. Brukes av:
 *   - AnswerTimeContainer -> answeredWithin10Percent + answerTimeRows
 *   - IncomingCallsContainer -> incomingCategories
 *
 * Kategorietikett-mapping:
 * De rå CSV-dataene bruker interne anropstypeetiketter (f.eks. "113", "Generell")
 * som er forskjellige fra visningsetiksettene vist på skjermen. CATEGORY_CONFIG
 * mapper hver API-etikett til den norske visningsetiketten brukt i UI-et.
 *
 * Retry-atferd:
 * Ved en mislykket henting planlegger hooken et enkelt nytt forsøk etter 10 sekunder
 * (i stedet for å vente hele 30 sek-intervallet). Det regulære 30 sek-intervallet
 * fortsetter parallelt, så den verste foreldede perioden er ~30 sek.
 */

import { useEffect, useState } from "react";

// Types
type MetricsPayload = {
    nowTs: number;
    incomingCategories: { id: number; label: string; count: number }[];
    queueEntries: { id: number; location: string; count: number; waitMinutes: number }[];
    answerTimeRows: { id: number; label: string; callCount: number; avgSeconds: number }[];
    answeredWithin10Percent: number;
};

// Etikettmapping
/**
 * Mapper rå CallTypeText-etiketter fra sd CSV-eksporten til visningsetiksettene
 * vist i IncomingCalls-panelet.
 *
 * Rekkefølgen i dette arrayet bestemmer radrekkefølgen i tabellen.
 * Hvis en etikett mangler i API-svaret, settes antallet til 0.
 */
const CATEGORY_CONFIG: { apiLabel: string; displayLabel: string }[] = [
    { apiLabel: "113",       displayLabel: "113 akutt" },
    { apiLabel: "Generell",  displayLabel: "LGV-X" },
    { apiLabel: "Amb.best",  displayLabel: "Amb.best" },
    { apiLabel: "Intercom",  displayLabel: "Luft.amb" },
    { apiLabel: "Nødetater", displayLabel: "Nødetater" },
];

/**
 * Transformerer det rå `incomingCategories`-arrayet fra API-et til den faste
 * 5-rad-strukturen forventet av IncomingCalls-komponenten.
 *
 * - Rader er alltid i CATEGORY_CONFIG-rekkefølge (uavhengig av API-sorteringsrekkefølge).
 * - Kategorier som mangler i API-svaret har antall 0.
 * - id-en hentes fra API-treffet når tilgjengelig; ellers brukes en negativ
 *   sentinel slik at React-nøkler forblir unike og stabile.
 */
function mapCategories(raw: { id: number; label: string; count: number }[]) {
    return CATEGORY_CONFIG.map((config, i) => {
        const match = raw.find((c) => c.label === config.apiLabel);
        return {
            id: match?.id ?? -1 - i,
            label: config.displayLabel,
            count: match?.count ?? 0,
        };
    });
}

// Hook
/**
 * Poller /api/metrics og returnerer siste MetricsPayload, eller null mens
 * den første hentingen pågår.
 *
 * Komponenter bør rendre skjelett-/reserveverdier når null returneres.
 */
export function useMetrics() {
    const [metrics, setMetrics] = useState<MetricsPayload | null>(null);

    async function fetchData() {
        try {
            const res = await fetch("/api/metrics");
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const data = await res.json();
            // Debug: logg rå kategorier slik at mapping-problemer er synlige i DevTools.
            console.log("incomingCategories fra API:", data.incomingCategories);
            setMetrics({
                ...data,
                // Erstatt rå etiketter med visningsetiketter før tilstand oppdateres.
                incomingCategories: mapCategories(data.incomingCategories),
            });
        } catch (err) {
            console.error("Klarte ikke å hente metrikker:", err);
            // Prøv på nytt tidligere enn 30 sek-intervallet ved midlertidige feil.
            setTimeout(fetchData, 15_000);
        }
    }

    useEffect(() => {
        fetchData();
        const interval = setInterval(fetchData, 60_000);
        return () => clearInterval(interval);
    }, []);

    return metrics;
}