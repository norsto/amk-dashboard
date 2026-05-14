/**
 * components/IncomingCalls/IncomingCallsContainer.tsx
 *
 * Databeholder for IncomingCalls-panelet.
 *
 * Leser incomingCategories og nowTs fra useMetrics-hooken
 * (som poller /api/metrics hvert 30. sekund) og sender dem til
 * IncomingCalls-visningskomponenten.
 *
 * Når metrikker ennå ikke er lastet, settes categories til en tom array -
 * IncomingCalls vil rendre 5 tomme plassholderrader for å bevare layouten.
 */

"use client";
import IncomingCalls from "./IncomingCalls";
import { useMetrics } from "@/hooks/useMetrics";

export default function IncomingCallsContainer() {
    const metrics = useMetrics();
    return (
        <IncomingCalls
            categories={metrics?.incomingCategories ?? []}
            // Fall tilbake til gjeldende klokkeslett hvis metrikker ennå ikke er lastet.
            updatedAt={metrics ? new Date(metrics.nowTs) : new Date()}
        />
    );
}