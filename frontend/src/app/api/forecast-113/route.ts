/**
 * app/api/forecast-113/route.ts — API-rute for prognose
 *
 * Eksponerer SARIMAX-prognosedata på GET /api/forecast-113.
 *
 * Denne ruten brukes av PrognosisChartContainer, som poller den hvert 10. minutt
 * på klientsiden. Ved å bruke en dedikert API-rute (i stedet for bare å stole på
 * serverkomponentens forhåndshenting i page.tsx) oppdateres diagrammet automatisk
 * under langvarige sesjoner uten full sidereload.
 *
 * Ruten delegerer helt til getForecast113Series(), som eier minnecachen og
 * samtidighetslåsen — slik at flere samtidige klientpollinger ikke starter
 * flere Python-prosesser.
 *
 * Konfigurasjon:
 *   dynamic = "force-dynamic"  — deaktiverer Next.js sin statiske rendringscache
 *                                slik at hver forespørsel utløser en ny cachesjekk.
 *   maxDuration = 300          — Vercel/Next.js-grense for kjøretid (sekunder).
 *                                Python-scriptet kan ta ~60 sek om ikke lengre ved første kjøring.
 */

import { NextResponse } from "next/server";

import { getForecast113Series } from "@/lib/getForecast113Series";

// Aldri serve et statisk cachet svar for denne ruten.
export const dynamic = "force-dynamic";

// Tillat opptil 5 minutter for at Python-underprosessen skal fullføre.
export const maxDuration = 300;

export async function GET() {
  const payload = await getForecast113Series();
  return NextResponse.json(payload);
}
