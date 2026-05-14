/**
 * components/DashboardRuntime/DashboardRuntime.tsx - Klientsiden kjøretids-orkestrerer
 *
 * Mottar den forhåndshentede prognosen og metrikker fra serverkomponenten
 * (page.tsx) og eier all klientsiden interaktiv tilstand:
 *
 *  - Simuleringklokke     - Synkroniserer et `simTs`-tidsstempel med systemets veggklokke
 *                           hvert sekund. Tidsstempelet «mappes» til prognoseserien slik
 *                           at dashbordet alltid viser data for gjeldende time selv
 *                           ved bruk av historiske eksempeldata.
 *  - Minutt-interpolasjon - Lineær interpolasjon mellom timerader for å produsere
 *                           en per-minutt-serie, slik at diagrammet og KPI-verdiene
 *                           oppdateres jevnt innenfor hver time.
 *  - Utledede KPI-er      - Beregner incomingNow, answeredNow, answeredWithin10Now,
 *                           answeredPct, kategorier og answerRows fra gjeldende
 *                           simuleringsrad.
 *  - Diagramutsnitt       - Henter et 8-timers glidende vindu sentrert rundt «nå»
 *                           for PrognosisChart.
 *  - Gridlayout           - Renderer alle dashbordpaneler innenfor CSS Grid-et
 *                           definert i page.module.css.
 *
 * Dataflyt:
 *   page.tsx (server)
 *       DashboardRuntime (klient)
 *              AnswerTimeContainer    (leser fra useMetrics-hook)
 *              IncomingCallsContainer (leser fra useMetrics-hook)
 *              QueuesContainer        (leser fra useMetrics-hook)
 *              PrognosisChartContainer (poller /api/forecast-113 uavhengig)
 *              Clock                  (kun systemtid)
 *              Messages               (hardkodet for prototype)
 *
 * Kjente begrensninger (prototype)
 * - Kø-oppføringer er sample-data
 * - Meldingspanelet er hardkodet
 * - Noe kategori-/svartidslogikk faller tilbake til proporsjonal skalering når
 *   per-time-fordelinger ikke er tilgjengelige i serien.
 * 
 * Kommer ikke til å slette funksjoner og consts fra DashboardRuntime fordi det
 * er mer sofistikert enn containerne, men de funker for visningen av prototypen
 * og jeg vil ikke risikere å ødelegge noe akkurat nå
 */

"use client";

import { useEffect, useMemo, useState } from "react";

import { AnswerTimeContainer } from "../AnswerTime";
import Clock from "@/components/Clock";
import { IncomingCallsContainer } from "../IncomingCalls";
import Messages from "@/components/Messages";
import { PrognosisChartContainer } from "../PrognosisChart";
import { QueuesContainer } from "../Queues";
import type { DashboardMetricsPayload } from "@/lib/getDashboardMetrics";
import type { Forecast113Payload, Forecast113Row } from "@/types/forecast113";
import styles from "@/app/page.module.css";

// Types
type Props = {
  payload: Forecast113Payload;
  metrics: DashboardMetricsPayload;
};

// Consts
/**
 * LGV (Legevakt)-anropsgrunnlinje - fast på 9 per time fordi sample-dataen 
 * ikke inkluderer LGV-X-anropstyper. 
 * Denne konstanten trekkes fra totalen før gjenværende anrop fordeles proporsjonalt over
 * andre kategorier.
 */
const LEGEVAKT_BASELINE = 9;

//  Hjelpefunksjoner 
/**
 * Leser et numerisk felt fra en Forecast113Row.
 * Returnerer 0 for null / undefined / ikke-endelige verdier.
 */
function valueAt(row: Forecast113Row, key: "actual" | "forecast" | "answered" | "answeredWithin10"): number {
  const v = row[key];
  return typeof v === "number" && Number.isFinite(v) ? v : 0;
}

/**
 * Lineær interpolasjon mellom to tilstøtende timerader for å syntetisere en rad
 * ved et vilkårlig undertimes tidsstempel `ts`.
 *
 * Null-felt bæres fremover: hvis bare én side har en verdi, returneres den
 * ikke-null-siden (ingen interpolasjon forsøkes). Dette bevarer
 * actual/forecast-oppsplittingen ved nowTs-grensen.
 */
function interpolateRow(a: Forecast113Row, b: Forecast113Row, ts: number): Forecast113Row {
  const span = Math.max(1, b.ts - a.ts);
  const p = Math.max(0, Math.min(1, (ts - a.ts) / span));   // interpolasjonsfaktor [0, 1]
  const lerp = (x: number, y: number) => x + (y - x) * p;
  const num = (x: number | null | undefined, y: number | null | undefined) => {
    const xv = typeof x === "number" ? x : null;
    const yv = typeof y === "number" ? y : null;
    if (xv == null && yv == null) return null;
    if (xv == null) return yv;
    if (yv == null) return xv;
    return lerp(xv, yv);
  };
  return {
    ts,
    actual: num(a.actual, b.actual),
    answered: num(a.answered ?? null, b.answered ?? null),
    answeredWithin10: num(a.answeredWithin10 ?? null, b.answeredWithin10 ?? null),
    inSample: num(a.inSample ?? null, b.inSample ?? null),
    forecast: num(a.forecast, b.forecast),
    lower: num(a.lower, b.lower),
    upper: num(a.upper, b.upper),
  };
}

//  Komponent
export default function DashboardRuntime({ payload, metrics }: Props) {

  //  Steg 1: Filtrer serien til prognosemåneden 
  // Hele serien kan strekke seg over flere måneder; behold kun måneden som inneholder
  // den første prognose-raden slik at diagrammet viser en sammenhengende lokal kontekst.
  const monthSeries = useMemo(() => {
    const sorted = [...payload.series].sort((a, b) => a.ts - b.ts);
    const forecast = sorted.filter((r) => r.forecast != null);
    if (!forecast.length) return sorted;
    const first = new Date(forecast[0].ts);
    return sorted.filter((r) => {
      const d = new Date(r.ts);
      return d.getUTCFullYear() === first.getUTCFullYear() && d.getUTCMonth() === first.getUTCMonth();
    });
  }, [payload.series]);

  //  Steg 2: Bestem initial simuleringstidsstempel 
  // Normalt er dette payload.nowTs (første prognose-time fra Python).
  // NEXT_PUBLIC_SIM_START_TS kan overstyre dette for demo eller feilsøking.
  const initialSimTs = useMemo(() => {
    if (!monthSeries.length) return Date.now();
    const fromEnv = process.env.NEXT_PUBLIC_SIM_START_TS?.trim();
    const trainingAlignedStart = payload.nowTs ?? monthSeries[0].ts;
    if (!fromEnv) return trainingAlignedStart;

    // Prøv å parse som ISO-datostreng først, deretter som rått numerisk tidsstempel.
    const parsedDate = Date.parse(fromEnv);
    if (Number.isFinite(parsedDate)) {
      // Snap til nærmeste serierad for å unngå å havne mellom timerader.
      let nearest = monthSeries[0].ts;
      let bestDelta = Math.abs(nearest - parsedDate);
      for (const row of monthSeries) {
        const delta = Math.abs(row.ts - parsedDate);
        if (delta < bestDelta) { nearest = row.ts; bestDelta = delta; }
      }
      return nearest;
    }

    const parsedNum = Number(fromEnv);
    if (Number.isFinite(parsedNum)) {
      let nearest = monthSeries[0].ts;
      let bestDelta = Math.abs(nearest - parsedNum);
      for (const row of monthSeries) {
        const delta = Math.abs(row.ts - parsedNum);
        if (delta < bestDelta) { nearest = row.ts; bestDelta = delta; }
      }
      return nearest;
    }

    return trainingAlignedStart;
  }, [monthSeries, payload.nowTs]);

  //  Steg 3: Fremskrid simuleringsklokken i takt med veggklokken
  const [simTs, setSimTs] = useState(initialSimTs);

  // Tilbakestill simTs hver gang serien endres (f.eks. etter en bakgrunns-refetch).
  useEffect(() => { setSimTs(initialSimTs); }, [initialSimTs]);

  const tickMs = Number(process.env.NEXT_PUBLIC_SIMULATION_ADVANCE_MS ?? 1000);

  useEffect(() => {
    if (!monthSeries.length) return;
    const anchor = monthSeries[0]; // første serierad - brukes som datoeferanse

    const id = window.setInterval(() => {
      // Map dagens veggklokkertid til ankerdatoens kalenderdate.
      // F.eks. hvis serien er fra desember 2025 og det nå er 14:32,
      // vil simTs være 2025-12-XX 14:32 (lokaltid, mappet tilbake til UTC ms).
      const now = new Date();
      const d = new Date(anchor.ts);
      d.setHours(now.getHours(), now.getMinutes(), now.getSeconds(), 0);
      setSimTs(d.getTime());
    }, Math.max(250, tickMs));

    // Umiddelbar synkronisering ved montering (ikke vent på første tikk).
    const now = new Date();
    const d = new Date(anchor.ts);
    d.setHours(now.getHours(), now.getMinutes(), now.getSeconds(), 0);
    setSimTs(d.getTime());

    return () => window.clearInterval(id);
  }, [monthSeries, tickMs]);

  //  Steg 4: Bygg per-minutt interpolert serie
  // Interpolasjon til 1-minutts oppløsning gjør at gjeldende-indeks-oppslaget er
  // presist nok for jevne KPI-oppdateringer uten å hoppe ved hver time.
  const minuteSeries = useMemo(() => {
    if (!monthSeries.length) return [] as Forecast113Row[];
    const out: Forecast113Row[] = [];
    for (let i = 0; i < monthSeries.length - 1; i += 1) {
      const a = monthSeries[i];
      const b = monthSeries[i + 1];
      if (i === 0) out.push(a);
      const end = b.ts;
      for (let t = a.ts + 60_000; t < end; t += 60_000) out.push(interpolateRow(a, b, t));
      out.push(b);
    }
    return out;
  }, [monthSeries]);

  //  Steg 5: Finn gjeldende rad i minutt-serien
  const currentSimIndex = useMemo(() => {
    const data = minuteSeries.length ? minuteSeries : monthSeries;
    if (!data.length) return 0;
    let idx = 0;
    for (let i = 0; i < data.length; i += 1) if (data[i].ts <= simTs) idx = i;
    return idx;
  }, [minuteSeries, monthSeries, simTs]);

  // Raden ved gjeldende simuleringsminutt.
  const current = (minuteSeries.length ? minuteSeries : monthSeries)[currentSimIndex] ?? monthSeries[0];
  void current; // reservert for fremtidig bruk

  //  Steg 6: Finn gjeldende timerrad
  // KPI-verdier (inngående antall, kategorier, svartidsstatistikk) hentes fra
  // timeserien fordi per-minutt-interpolasjonen mister undertimes detaljer.
  const currentHourIndex = useMemo(() => {
    if (!monthSeries.length) return 0;
    let idx = 0;
    const hourStart = Math.floor(simTs / 3_600_000) * 3_600_000;
    for (let i = 0; i < monthSeries.length; i += 1) if (monthSeries[i].ts <= hourStart) idx = i;
    return idx;
  }, [monthSeries, simTs]);

  const hourRow = monthSeries[currentHourIndex] ?? monthSeries[0];

  //  Steg 7: Utled KPI-verdier fra gjeldende timerow 
  const incomingNow = Math.max(0, Math.round(valueAt(hourRow, "actual") || valueAt(hourRow, "forecast")));
  const answeredNow = Math.max(0, Math.round(valueAt(hourRow, "answered")));
  const answeredWithin10Now = Math.max(0, Math.round(valueAt(hourRow, "answeredWithin10")));

  // Bruk serie-utledet prosent hvis vi har besvart-data; faller ellers tilbake
  // til metrikk-payloadens forhåndsberegnede prosent for siste ekte time.
  const answeredPct = answeredNow === 0
    ? metrics.answeredWithin10Percent
    : Math.round((answeredWithin10Now / answeredNow) * 100);

  //  Steg 8: Bygg innkommende-anrop-kategorifordeling
  const categoryTemplate = metrics.incomingCategories.length
    ? metrics.incomingCategories
    : [
        { id: 1, label: "113 akutt", count: 40 },
        { id: 2, label: "LGV-X",     count: LEGEVAKT_BASELINE },
        { id: 3, label: "Amb.best",  count: 10 },
        { id: 4, label: "Luft.amb",  count: 3 },
        { id: 5, label: "Nødetater", count: 5 },
      ];

  const categories = useMemo(() => {
    const cur = hourRow?.incomingCategories;
    if (cur) {
      // Bruk per-time kategoriantall innebygd i serieraden (backtest-modus).
      return [
        { id: 1, label: "113 akutt", count: Math.max(0, Math.round(cur["113 akutt"] ?? 0)) },
        { id: 2, label: "LGV-X",     count: LEGEVAKT_BASELINE },
        { id: 3, label: "Amb.best",  count: Math.max(0, Math.round(cur["Amb.best"] ?? 0)) },
        { id: 4, label: "Luft.amb",  count: Math.max(0, Math.round(cur["Luft.amb"] ?? 0)) },
        { id: 5, label: "Nødetater", count: Math.max(0, Math.round(cur["Nødetater"] ?? 0)) },
      ];
    }
    // Reserve: skaler kategorimalen proporsjonalt for å matche incomingNow.
    const dynamic = categoryTemplate.filter((c) => c.label !== "LGV-X");
    const dynamicBase = dynamic.reduce((a, c) => a + c.count, 0);
    const dynamicTarget = Math.max(0, incomingNow - LEGEVAKT_BASELINE);
    return categoryTemplate.map((c) => {
      if (c.label === "LGV-X") return { ...c, count: LEGEVAKT_BASELINE };
      const count = dynamicBase > 0 ? Math.round((c.count / dynamicBase) * dynamicTarget) : 0;
      return { ...c, count };
    });
  }, [categoryTemplate, incomingNow, hourRow]);

  //  Steg 9: Bygg svartidsrader 
  const answerTemplate = metrics.answerTimeRows.length
    ? metrics.answerTimeRows
    : [
        { id: 1, label: "Under 10 sek", callCount: 43, avgSeconds: 8 },
        { id: 2, label: "11–20 sek",    callCount: 5,  avgSeconds: 12 },
        { id: 3, label: "Over 20 sek",  callCount: 2,  avgSeconds: 26 },
      ];

  const answerRows = useMemo(() => {
    const cur = hourRow?.answerStats;
    if (cur) {
      // Bruk per-time svartidsstatistikk fra serieraden (backtest-modus).
      return [
        { id: 1, label: "Under 10 sek", callCount: Math.max(0, Math.round(cur.under10_count)),       avgSeconds: Math.max(0, Math.round(cur.under10_avg)) },
        { id: 2, label: "11–20 sek",    callCount: Math.max(0, Math.round(cur.between11_20_count)), avgSeconds: Math.max(0, Math.round(cur.between11_20_avg)) },
        { id: 3, label: "Over 20 sek",  callCount: Math.max(0, Math.round(cur.over20_count)),        avgSeconds: Math.max(0, Math.round(cur.over20_avg)) },
      ];
    }
    return metrics.answerTimeRows.length ? metrics.answerTimeRows : answerTemplate;
  }, [hourRow, answerTemplate, metrics.answerTimeRows]);

  //  Steg 10: Bygg diagrammets glidende 8-timers vindu
  // Diagrammet viser alltid 4 timer historikk + 4 timer prognose, sentrert
  // rundt gjeldende simuleringstidsstempel.
  const sourceForChart = minuteSeries.length ? minuteSeries : monthSeries;
  const centerIndex = 4 * 60;   // 4 timer × 60 minutter
  const start = Math.max(0, currentSimIndex - centerIndex);
  const end = Math.min(sourceForChart.length, currentSimIndex + centerIndex + 1);
  let chartSlice = sourceForChart.slice(start, end);

  // Kantbehandling: hvis vi er nær starten eller slutten av dataene, fest vinduet
  // slik at bredden forblir konstant i stedet for å krympe.
  const targetLen = centerIndex * 2 + 1;
  if (chartSlice.length < targetLen && sourceForChart.length >= targetLen) {
    if (start === 0) chartSlice = sourceForChart.slice(0, targetLen);
    else if (end === sourceForChart.length) chartSlice = sourceForChart.slice(sourceForChart.length - targetLen);
  }

  // «Nå»-posisjonen innenfor grensesnittet (begrenset til siste indeks for sikkerhets skyld).
  const nowCenter = Math.min(centerIndex, chartSlice.length - 1);
  const chartNowTs = chartSlice[nowCenter]?.ts ?? simTs;

  // Fjern konfidensband fra fortidsrader og faktiske verdier fra fremtidsrader
  // slik at diagrammet tydelig skiller observert historikk fra prognose.
  const chartData = chartSlice.map((r) => {
    if (r.ts < chartNowTs) {
      return { ...r, lower: null, upper: null };
    }
    return { ...r, actual: null };
  });

  //  Debug-logging
  useEffect(() => {
    console.log("Svartidspanel-data", {
      currentSimIndex,
      simTs,
      incomingNow,
      answeredNow,
      answeredWithin10Now,
      answeredPct,
      answerRows,
      currentHourRow: {
        ts: hourRow?.ts,
        actual: hourRow?.actual,
        answered: hourRow?.answered,
        answeredWithin10: hourRow?.answeredWithin10,
        incomingCategories: hourRow?.incomingCategories,
        answerStats: hourRow?.answerStats,
      },
    });
    if (incomingNow === 0) {
      console.warn("Ingen innkommende 113-rader for gjeldende simulert time", { simTs, currentSimIndex });
    }
  }, [currentSimIndex, simTs, incomingNow, answeredNow, answeredWithin10Now, answeredPct, answerRows]);

  //  Statiske data (hardkodet for prototype)
  const messages = [
    {
      id: 1,
      title: "Skade på basestasjon",
      body: "Dere kan forvente dårlig dekning, lydkvalitet og brudd i samtaler. Vi jobber med saken!",
      type: "warning" as const,
    },
  ];

  // Kø-oppføringer er sample-data
  // I produksjon ville QueuesContainer bruke sanntids kødata.
  const queueEntries = [
    { id: 1, location: "Oslo",    count: 10, waitMinutes: 2 },
    { id: 2, location: "Bærum",   count: 14, waitMinutes: 5 },
    { id: 3, location: "Eidsvoll", count: 2,  waitMinutes: 1 },
    { id: 4, location: "Follo",   count: 3,  waitMinutes: 1 },
    { id: 5, location: "Halden",  count: 1,  waitMinutes: 0 },
  ];
  void queueEntries; // brukes for øyeblikket ikke - QueuesContainer genererer egne data

  //  Rendering
  // Gridposisjonene er definert i page.module.css.
  // data-area-attributter leses av globals.css modal-highlight-regler.
  return (
    <main className={styles.dashboard}>
      {/* Øverst til venstre: svartids-KPI-tabell */}
      <div className={styles.answerTime}>
        <AnswerTimeContainer />
      </div>

      {/* Øverst i midten: direktevisning av klokke */}
      <div className={styles.clock}>
        <Clock />
      </div>

      {/* Øverst til høyre: HDO-meldinger */}
      <div className={styles.messages}>
        <Messages messages={messages} />
      </div>

      {/* Nederst til venstre: innkommende anrop + kø side om side */}
      <div className={styles.incomingCallsAndQueue}>
        {/* data-area brukes av globals.css til å løfte panel over modal-overlegg */}
        <div data-area="incoming">
          <IncomingCallsContainer />
        </div>
        <div data-area="queue">
          <QueuesContainer />
        </div>
      </div>

      {/* Nederst til høyre: hoved-prognosediagram */}
      <div className={styles.chart} data-area="chart">
        <PrognosisChartContainer />
      </div>
    </main>
  );
}