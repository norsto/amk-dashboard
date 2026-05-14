/**
 * app/page.tsx - Rotside
 *
 * Dette er inngangspunktet som rendres på "/".
 *
 * Dataflyt
 *  1. getForecast113Series() – kjører SARIMAX Python-scriptet og returnerer
 *     timevis prognosedata (series + nowTs + trainingDaysUsed).
 *  2. getDashboardMetrics()   – kjører metrikk-scriptet og returnerer
 *     siste-times KPI-er (inngående kategorier, kø-oppføringer, svartidsrader).
 *
 * Begge hentingene kjøres parallelt via Promise.all for å minimere ventetiden
 * på serversiden (prognosescriptet er det trege, ~1 min kaldt).
 *
 * Resultatene sendes som props til DashboardRuntime, som er en klientkomponent
 * som håndterer klokken, simuleringen og live-polling.
 */

import DashboardRuntime from "@/components/DashboardRuntime/DashboardRuntime";
import { getForecast113Series } from "@/lib/getForecast113Series";
import { getDashboardMetrics } from "@/lib/getDashboardMetrics";

export default async function Home() {
  // Hent prognose og metrikker parallelt for å minimere ventetid på serversiden.
  const [payload, metrics] = await Promise.all([
    getForecast113Series(),
    getDashboardMetrics(),
  ]);

  // Send data videre til klientkomponenten som eier all interaktiv tilstand.
  return <DashboardRuntime payload={payload} metrics={metrics} />;
}