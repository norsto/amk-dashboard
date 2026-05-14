"use client";

import { useState } from "react";
import InfoModal from "@/components/InfoModal";
import type { Forecast113ChartProps, Forecast113Row } from "@/types/forecast113";
import {
    CartesianGrid,
    ComposedChart,
    Area,
    Line,
    ReferenceLine,
    ResponsiveContainer,
    Tooltip,
    XAxis,
    YAxis,
} from "recharts";
import styles from "./PrognosisChart.module.css";
import { Info } from "lucide-react";

// Farger
const CHART_BG = "#01266A";
const HIST_LINE = "#27D7FF";
const FC_LINE = "#F5FF2E";
const BAND_FILL = "rgba(171, 169, 206, 0.60)";
const DIVIDER = "#ffffff";

// Tidsstempel-formatering
// Formaterer til TT:MM i Oslo-tid (brukes i verktøytipset).
const osloTime = new Intl.DateTimeFormat("nb-NO", {
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "Europe/Oslo",
});

// Formaterer kun time i Oslo-tid (brukes på X-aksen).
const osloHourOnly = new Intl.DateTimeFormat("nb-NO", {
    hour: "2-digit",
    timeZone: "Europe/Oslo",
});

function formatTsOslo(ts: number): string {
    return osloTime.format(new Date(ts));
}

function formatHourOnly(ts: number): string {
    return osloHourOnly.format(new Date(ts));
}

// Typer
/* Utvider Forecast113Row med fire beregnede felt som Recharts tegner direkte:
 *
 *  ciBase        - nedre grense for konfidensintervallet (stables under ciSpan).
 *  ciSpan        - bredden av konfidensintervallet (upper - lower); null utenfor prognose.
 *  combinedModel - én sammenhengende modelllinje: in-sample i historikk, forecast i fremtid.
 *  actualForLine - faktisk verdi + én broverdi ved nowTs slik at den blå linjen ikke
 *                  slutter brått men møter den gule linjen ved «Nå»-grensen.
 */
type ChartRow = Forecast113Row & {
    ciBase: number | null;
    ciSpan: number | null;
    combinedModel: number | null;
    actualForLine: number | null;
};

// Databygging
/**
 * Konverterer det rå Forecast113Row-arrayet til ChartRow-arrayet som Recharts bruker.
 *
 * Konfidensband (ciBase + ciSpan):
 *   Recharts støtter ikke direkte «lower til upper»-band, så vi bruker to stablede
 *   Area-komponenter: ciBase er usynlig (transparent fyll) og «løfter» ciSpan opp
 *   til riktig Y-posisjon. ciSpan er det synlige lilla bandet.
 *   Begge er null for historikk-rader slik at bandet kun tegnes i fremtiden.
 *
 * combinedModel:
 *   Slår sammen in-sample (historikk) og forecast (fremtid) til én kontinuerlig linje.
 *   Dette gir operatøren en visuell «fasit» på hva modellen estimerte for fortiden
 *   og hva den spår for fremtiden - begge i samme gule stiplete stil.
 *
 * actualForLine (brobygning):
 *   Den blå faktiske linjen slutter ved siste historikk-rad. For å unngå et gap
 *   ved «Nå»-linjen kopieres siste kjente faktiske verdi inn som første fremtids-rad
 *   (kun én gang, styrt av bridgedActualToNow-flagget). Deretter er actualForLine null.
 */
function buildChartRows(data: Forecast113Row[], nowTs: number): ChartRow[] {
    // Finn siste kjente faktiske verdi i historikken (brukes til brobygning).
    let lastActual: number | null = null;
    for (const d of data) {
        if (d.ts < nowTs && d.actual != null && Number.isFinite(d.actual)) {
            lastActual = Number(d.actual);
        }
    }

    let bridgedActualToNow = false; // sikrer at broen kun legges til én gang

    return data.map((d) => {
        const isFuture = d.ts >= nowTs;

        const hasCI =
            isFuture &&
            d.lower != null &&
            d.upper != null &&
            Number.isFinite(d.lower) &&
            Number.isFinite(d.upper);

        const hasInSample = d.inSample != null && Number.isFinite(d.inSample);

        // combinedModel: forecast i fremtid, in-sample i historikk, ellers null.
        let combinedModel: number | null = null;
        if (isFuture) {
            if (d.forecast != null && Number.isFinite(d.forecast)) combinedModel = d.forecast;
        } else if (hasInSample) {
            combinedModel = Number(d.inSample);
        }

        // actualForLine: faktisk verdi, eller brovert ved første fremtids-rad.
        let actualForLine: number | null = null;
        if (d.actual != null && Number.isFinite(d.actual)) {
            actualForLine = Number(d.actual);
        } else if (!bridgedActualToNow && isFuture && lastActual != null) {
            actualForLine = lastActual;
            bridgedActualToNow = true;
        }

        return {
            ...d,
            combinedModel,
            actualForLine,
            ciBase: hasCI ? Number(d.lower) : null,
            ciSpan: hasCI ? Math.max(0, Number(d.upper) - Number(d.lower)) : null,
        };
    });
}

// Verktøytips
type TipPayload = { payload?: ChartRow };

/**
 * Tilpasset Recharts-verktøytips som vises når brukeren svever over diagrammet.
 *
 * Viser:
 *  - Tidspunkt i Oslo-tid (TT:MM)
 *  - Observert anropstall (kun historikk)
 *  - Modellverdi: «Modell (in-sample)» i historikk, «Prognose (modell)» i fremtid
 *  - 80 %-intervall (kun fremtid)
 */
function ChartTooltip({
    active,
    payload,
    nowTs,
}: {
    active?: boolean;
    payload?: TipPayload[];
    nowTs: number;
}) {
    if (!active || !payload?.[0]?.payload) return null;
    const p = payload[0].payload;
    const isFuture = p.ts >= nowTs;

    return (
        <div className={styles.tooltip}>
            <p className={styles.tooltipTime}>{formatTsOslo(p.ts)}</p>
            {p.actual != null && (
                <p className={styles.tooltipRow}>
                    <span className={styles.tooltipLabel}>Observert (113)</span>
                    <span className={styles.tooltipValue} style={{ color: HIST_LINE }}>
                        {p.actual.toFixed(1)}
                    </span>
                </p>
            )}
            {p.combinedModel != null && (
                <p className={styles.tooltipRow}>
                    <span className={styles.tooltipLabel}>
                        {isFuture ? "Prognose (modell)" : p.inSample != null ? "Modell (in-sample)" : "Modell"}
                    </span>
                    <span className={styles.tooltipValue} style={{ color: FC_LINE }}>
                        {p.combinedModel.toFixed(1)}
                    </span>
                </p>
            )}
            {isFuture && p.lower != null && p.upper != null && (
                <p className={styles.tooltipInterval}>
                    <span>80 % intervall</span>
                    <span className={styles.tooltipIntervalValue}>
                        {p.lower.toFixed(1)} – {p.upper.toFixed(1)}
                    </span>
                </p>
            )}
        </div>
    );
}

// Hovedkomponent
/**
 * Forecast113Chart - Prognosediagram for 113-anrop
 *
 * Presentasjonskomponent som renderer tidslinjen med Recharts ComposedChart.
 * Data og nowTs leveres av PrognosisChartContainer.
 *
 * Diagrammet består av fire lag (bakfra og frem):
 *  1. ciBase (Area, usynlig)  - løfter konfidensbandsområdet til riktig Y
 *  2. ciSpan (Area, lilla)    - selve det synlige 80 %-konfidensbandet
 *  3. actualForLine (Line, blå hel) - observerte anrop + brovert ved «Nå»
 *  4. combinedModel (Line, gul stiplet) - in-sample historikk + prognose
 *  5. ReferenceLine (hvit vertikal) - «Nå»-linjen ved nowTs
 *
 * Prognose-trimming:
 *   Hvis serien inneholder mer enn maxForecast (5) fremtidspunkter trimmes
 *   de overskytende radene fra slutten. Dette begrenser diagrammet til et
 *   oversiktlig 4–5 timers fremtidsvindu.
 *
 * X-akse-ticks:
 *   Kun rader der UTC-minutt = 0 (hele timer) brukes som tick-punkter,
 *   slik at aksen viser rene klokkeslett uavhengig av per-minutt-interpolasjon.
 */
export default function Forecast113Chart({
    data,
    nowTs,
    title = "Prognose for 113 anrop",
    className = "",
}: Forecast113ChartProps) {
    const [showInfo, setShowInfo] = useState(false);

    // Bygg Recharts-rader og trim overskytende prognose-punkter.
    const allRows = buildChartRows(data, nowTs);
    const forecastCount = allRows.filter(r => r.forecast !== null).length;
    const maxForecast = 5;
    const toTrim = Math.max(0, forecastCount - maxForecast);
    const chartData = toTrim > 0 ? allRows.slice(0, allRows.length - toTrim) : allRows;

    // Bruk kun hele-times-tidsstempler som X-akse-ticks.
    const hourTicks = Array.from(
        new Set(
            chartData
                .map((d) => d.ts)
                .filter((ts) => new Date(ts).getUTCMinutes() === 0)
        )
    );
    const xTicks = hourTicks.length ? hourTicks : chartData.map((d) => d.ts);

    return (
        <div className={`${styles.container} ${className}`}>
            {/* InfoModal rendres via portal inn i document.body når åpen */}
            {showInfo && (
                <InfoModal
                    title="Prognose for 113 anrop"
                    onClose={() => setShowInfo(false)}
                    highlightClass="chart"
                    position="left"
                    verticalAlign="center"
                >
                    <p><strong>De første 4 timene på linjediagrammet</strong></p>
                    <ul>
                        <li>Den blå heltrukkede linjen viser hvor mange 113 anrop sentralen har fått per time.</li>
                        <li>Den gule stiplede linjen viser hvor mange 113 anrop prognosen <strong><em>trodde</em></strong> sentralen ville få per time.</li>
                    </ul>
                    <p><strong>De siste 4 timene på linjediagrammet</strong></p>
                    <ul>
                        <li>Den gule stiplede linjen viser hvor mange 113 anrop prognosen anslår sentralen vil få per time.</li>
                        <li>Det markerte område bak den gule stiplede linjen viser hvor sikker prognosen er.</li>
                    </ul>
                    <p>Den vertikale hvite linjen viser nåtid, og skiller fortid og fremtid.</p>
                    <p><strong>Prognosen utregnes basert på:</strong></p>
                    <ul>
                        <li>Historisk anropsdata (De siste 365 dagene)</li>
                        <li>Værmeldinger</li>
                        <li>Trafikkmeldinger</li>
                        <li>Sesong, ukedager, og helger</li>
                        <li>Helligdager</li>
                    </ul>
                </InfoModal>
            )}

            <div className={styles.header}>
                <div className={styles.titleRow}>
                    <h1 className={styles.heading}>{title}</h1>
                    <button
                        type="button"
                        className={styles.infoButton}
                        title="Forklaring av grafen"
                        aria-label="Informasjon"
                        onClick={() => setShowInfo(true)}
                    >
                        <Info className={styles.infoIcon} />
                    </button>
                </div>
                <Legend />
            </div>

            <div className={styles.chartWrapper} style={{ backgroundColor: CHART_BG }}>
                <ResponsiveContainer width="100%" height="100%">
                    <ComposedChart data={chartData} margin={{ top: 20, right: 40, left: 60, bottom: 70 }}>
                        <CartesianGrid stroke="var(--off-white)" strokeDasharray="4 4" strokeOpacity={0.9} vertical />
                        <XAxis
                            dataKey="ts"
                            type="number"
                            scale="time"
                            domain={["dataMin", "dataMax"]}
                            ticks={xTicks}
                            tickFormatter={(v) => formatHourOnly(Number(v))}
                            tick={{ fill: "var(--off-white)", fontSize: "var(--header-3-and-legend)", fontWeight: "var(--header-2-weight)" }}
                            tickMargin={12}
                            axisLine={{ stroke: "var(--off-white)" }}
                            tickLine={{ stroke: "var(--off-white)" }}
                            label={{
                                value: "Klokketimer",
                                position: "bottom",
                                offset: 32,
                                fill: "var(--off-white)",
                                fontSize: "var(--header-3-and-legend)",
                                fontStyle: "italic",
                                fontWeight: 700
                            }}
                        />
                        <YAxis
                            domain={[0, "auto"]}
                            tick={{ fill: "var(--off-white)", fontSize: "var(--header-3-and-legend)", fontWeight: "var(--header-2-weight)" }}
                            axisLine={{ stroke: "var(--off-white)" }}
                            tickLine={{ stroke: "var(--off-white)" }}
                            tickMargin={10}
                            label={{
                                value: "113 anrop",
                                angle: -90,
                                position: "left",
                                dy: -50,
                                offset: 32,
                                fill: "var(--off-white)",
                                fontSize: "var(--header-3-and-legend)",
                                fontStyle: "italic",
                                fontWeight: 700
                            }}
                        />
                        <Tooltip content={<ChartTooltip nowTs={nowTs} />} />

                        {/* Lag 1 & 2: konfidensband - ciBase løfter ciSpan til riktig Y-posisjon */}
                        <Area
                            type="linear"
                            dataKey="ciBase"
                            stackId="ci"
                            stroke="none"
                            fill="transparent"
                            isAnimationActive={false}
                        />
                        <Area
                            type="linear"
                            dataKey="ciSpan"
                            stackId="ci"
                            stroke="none"
                            fill={BAND_FILL}
                            fillOpacity={1}
                            connectNulls={false}
                            isAnimationActive={false}
                        />

                        {/* Lag 3: blå hel linje - observerte faktiske anrop (+ brovert ved Nå) */}
                        <Line
                            type="monotone"
                            dataKey="actualForLine"
                            name="actual"
                            stroke={HIST_LINE}
                            strokeWidth={8}
                            dot={{ r: 8, fill: HIST_LINE, strokeWidth: 0 }}
                            activeDot={{ r: 6 }}
                            connectNulls isAnimationActive={false}
                        />

                        {/* Lag 4: gul stiplet linje - in-sample historikk + prognose fremover */}
                        <Line
                            type="monotone"
                            dataKey="combinedModel"
                            name="combinedModel"
                            stroke={FC_LINE}
                            strokeWidth={8}
                            strokeDasharray="12 6"
                            dot={{ r: 8, fill: FC_LINE, strokeWidth: 0 }}
                            activeDot={{ r: 6 }}
                            connectNulls
                            isAnimationActive={false}
                        />

                        {/* Lag 5: hvit vertikal linje - skiller historikk fra prognose */}
                        <ReferenceLine x={nowTs} stroke={DIVIDER} strokeWidth={8} />
                    </ComposedChart>
                </ResponsiveContainer>
            </div>
        </div>
    );
}

// Legend

/**
 * Viser fire forklaringselementer under diagramtittelen:
 *  - Hvit vertikal strek -> Nå
 *  - Blå horisontal strek -> Antall anrop
 *  - Lilla rektangel -> Konfidensintervall
 *  - Gul stiplet SVG-linje -> Prognose for antall anrop
 */
function Legend() {
    return (
        <div className={styles.legend}>
            <div>
                <span className={styles.legendItem}>
                    <span className={styles.legendLineWhite} aria-hidden />
                    Nå
                </span>
                <span className={styles.legendItem}>
                    <span className={styles.legendLineBlue} aria-hidden />
                    Antall Anrop
                </span>
            </div>
            <div>
                <span className={styles.legendItem}>
                    <span className={styles.legendBand} aria-hidden />
                    Konfidensintervall
                </span>
                <span className={styles.legendItem}>
                    <svg width={20} height={10} aria-hidden className={styles.legendSvg}>
                        <line x1={0} y1={5} x2={100} y2={5} stroke={FC_LINE} strokeWidth={8} strokeDasharray="12 6" />
                    </svg>
                    Prognose for Antall Anrop
                </span>
            </div>
        </div>
    );
}