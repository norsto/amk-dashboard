/**
 * components/AnswerTime/AnswerTime.tsx - Visning av svartids-KPI
 *
 * Presentasjonskomponent for «Svartid for 113 anrop - siste time»-panelet.
 *
 * Viser:
 *  1. Et fargekodet merke som indikerer prosentandelen av anrop besvart innen 10 sek.
 *     Merkekantfargen skifter fra grønn -> gul -> oransje -> rød etter hvert som
 *     prosentandelen faller under tersklene 90 / 85 / 80 %.
 *  2. En tabell med tre rader: Under 10 sek, 11–20 sek, Over 20 sek —
 *     hver viser antall anrop og gjennomsnittlig svartid for den gitte kategorien.

 * Data leveres av AnswerTimeContainer.
 */

"use client";

import styles from "./AnswerTime.module.css";

type AnswerTimeRow = {
    id: number;
    label: string;
    callCount: number;
    avgSeconds: number;
};

type AnswerTimeProps = {
    answeredWithin10Percent: number;
    rows: AnswerTimeRow[];
};

// Returnerer en farge-string for merkekanten basert på KPI-prosentandelen.
function getBadgeColor(percent: number): string {
    if (percent >= 90) return "#46ED78";
    if (percent >= 85) return "#F0BC51";
    if (percent >= 80) return "#FF8438";
    return "#FD3604";
}

export default function AnswerTime({ answeredWithin10Percent, rows }: AnswerTimeProps) {
    const badgeColor = getBadgeColor(answeredWithin10Percent);

    return (
        <section className={styles.container}>
            <header className={styles.header}>
                <h2 className={styles.heading}>Svartid for 113 anrop – siste time</h2>
            </header>

            {/* Fargekodet merke - kantfargen signaliserer KPI-status på et øyeblikk */}
            <div className={styles.badgeWrapper}>
                <div className={styles.badge} style={{ borderColor: badgeColor }}>
                    <div className={styles.badgeLabel}>
                        <p>Anrop besvart</p>
                        <p>innen 10 sek</p>
                    </div>
                    {/* Innledende kolon er bevisst: ":94%" samsvarer med designspesifikasjonen */}
                    <p className={styles.badgePercent}>
                        :{answeredWithin10Percent}%
                    </p>
                </div>
            </div>

            {/* Nedbrytningstabell: én rad per svartidskategori */}
            <table className={styles.table}>
                <thead>
                    <tr>
                        <th className={styles.thEmpty} />
                        <th className={styles.th}>Antall anrop</th>
                        <th className={styles.th}>Gj.snitt svartid</th>
                    </tr>
                </thead>
                <tbody>
                    {rows.map((row) => (
                        <tr key={row.id} className={styles.row}>
                            <td className={styles.rowLabel}>{row.label}</td>
                            <td className={styles.cell}>{row.callCount}</td>
                            <td className={styles.cell}>{row.avgSeconds} sek</td>
                        </tr>
                    ))}
                </tbody>
            </table>
        </section>
    );
}