/**
 * components/PrognosisChart/PrognosisChartContainer.tsx
 *
 * Klientsiden beholder for prognosediagrammet.
 *
 * Ansvar:
 *  - Initialiserer med eksempeldata slik at diagrammet aldri er tomt ved første rendering.
 *  - Henter live SARIMAX-payload fra /api/forecast-113 ved montering.
 *  - Oppdaterer hvert 10. minutt slik at en langvarig dashbordsesjon holder seg oppdatert.
 *  - Delegerer all rendering til PrognosisChart.
 *
 * Hentekonfigurasjon:
 *   - 10-minutters AbortController-tidsavbrudd forhindrer zombie-hentinger hvis Python-
 *     scriptet henger (bør ikke skje gitt serverens 8-minutters grense, men gir
 *     et ekstra sikkerhetslag).
 *   - Ved feil planlegges et nytt forsøk etter 30 sekunder i stedet for å vente
 *     hele 10 minutter, slik at en midlertidig feil gjenopprettes raskt.
 *
 * Merk: DashboardRuntime mottar også prognose-payloaden fra serverkomponenten,
 * men PrognosisChartContainer henter uavhengig. Dette betyr at diagrammet har
 * sin egen oppdateringssyklus uavhengig av sideinnlastinger.
 */

"use client";

import { useEffect, useState } from "react";
import PrognosisChart from "./PrognosisChart";
import type { Forecast113Payload } from "@/types/forecast113";
import { sampleForecast113Payload } from "@/lib/sampleForecast113Series";

export default function PrognosisChartContainer() {
    // Initialiser med eksempeldata slik at diagrammet rendres umiddelbart ved montering.
    const [payload, setPayload] = useState<Forecast113Payload>(sampleForecast113Payload());

    async function fetchData() {
        try {
            // Avbryt hentingen etter 10 minutter for å matche Python-scriptets maksimale varighet.
            const controller = new AbortController();
            const timeoutId = setTimeout(() => controller.abort(), 600_000);

            const res = await fetch("/api/forecast-113", { signal: controller.signal });
            clearTimeout(timeoutId);

            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const data = await res.json();
            setPayload(data);
        } catch (err) {
            console.error("Klarte ikke å hente prognose:", err);
            // Prøv på nytt etter 30 sek i stedet for å vente hele 10-minutters-intervallet.
            setTimeout(fetchData, 30_000);
        }
    }

    useEffect(() => {
        fetchData();  // hent umiddelbart ved montering
        const interval = setInterval(fetchData, 10 * 60 * 1000); // deretter hvert 10. minutt
        return () => clearInterval(interval);
    }, []);

    return <PrognosisChart data={payload.series} nowTs={payload.nowTs ?? 0} />;
}