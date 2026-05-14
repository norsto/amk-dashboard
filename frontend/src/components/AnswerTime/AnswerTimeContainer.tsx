/** Databeholder for AnswerTime-panelet.
 *
 * Henter live metrikker via useMetrics-hooken (poller /api/metrics hvert 30. sek)
 * og sender den relevante delen til AnswerTime-visningskomponenten.
 *
 * Reserve: når metrikker ennå ikke er lastet (null), rendres med nullverdier
 * for alle tre svartidsrader slik at UI-layouten er stabil ved første rendering.
 */

"use client";
import AnswerTime from "./AnswerTime";
import { useMetrics } from "@/hooks/useMetrics";

export default function AnswerTimeContainer() {
    const metrics = useMetrics();
    return (
        <AnswerTime
            answeredWithin10Percent={metrics?.answeredWithin10Percent ?? 0}
            rows={metrics?.answerTimeRows ?? [
                // Skjelettrader vist før den første metrikk-hentingen er fullført.
                { id: 1, label: "Under 10 sek", callCount: 0, avgSeconds: 0 },
                { id: 2, label: "11–20 sek",    callCount: 0, avgSeconds: 0 },
                { id: 3, label: "Over 20 sek",  callCount: 0, avgSeconds: 0 },
            ]}
        />
    );
}