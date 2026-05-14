/**
 * components/IncomingCalls/IncomingCalls.tsx - Innkommende anrop per telefonkø-panel
 *
 * Presentasjonskomponent for «Inngående - 1t» (Innkommende anrop, siste 1 time).
 *
 * Viser en tabell med opptil 5 anropskategorier med deres timesanropsantall.
 * Tabellen rendrer alltid nøyaktig 5 rader - tomme plassholderrader legges til
 * når færre enn 5 kategorier er tilgjengelige, for å bevare layouten.
 *
 * En info-knapp (ℹ) åpner en InfoModal som forklarer panelet for operatørene.
 *
 * Data leveres av IncomingCallsContainer; denne komponenten er rent UI.
 */

"use client";

import { useState } from "react";
import { Info } from "lucide-react";
import InfoModal from "@/components/InfoModal";
import styles from "./IncomingCalls.module.css";

type CallCategory = {
    id: number;
    label: string;
    count: number;
};

type IncomingCallsProps = {
    categories: CallCategory[];
    /* Tidsstempel for siste metrikk-henting - vises i info-knappens verktøytips. */
    updatedAt: Date;
};

export default function IncomingCalls({ categories, updatedAt }: IncomingCallsProps) {
    const [showInfo, setShowInfo] = useState(false);

    const timeLabel = updatedAt.toLocaleTimeString("no-NO", {
        hour: "2-digit",
        minute: "2-digit",
    });

    // Fyll til nøyaktig 5 rader med tomme sentineler slik at tabellhøyden er fast.
    const paddedCategories = [
        ...categories.slice(0, 5),
        ...Array.from({ length: Math.max(0, 5 - categories.length) }, (_, i) => ({
            id: -1 - i,   // negativ id unngår nøkkelkollisjon med ekte kategorier
            label: "",
            count: "",
        })),
    ];

    return (
        <section className={styles.container} aria-label="Inngående anrop">
            {/* InfoModal rendres via portal inn i document.body når åpen */}
            {showInfo && (
                <InfoModal
                    title="Inngående anrop per telefonkø"
                    onClose={() => setShowInfo(false)}
                    highlightClass="incoming"   // utløser body.modal-highlight-incoming i globals.css
                    position="center"
                    verticalAlign="bottom"
                >
                    <p>Denne seksjonen viser hvor mange inngående anrop hver telefonkø har fått den siste timen.</p>
                </InfoModal>
            )}

            <header className={styles.header}>
                <h2 className={styles.heading}>Inngående - 1t</h2>
                <button
                    className={styles.infoButton}
                    aria-label={`Sist oppdatert ${timeLabel}`}
                    title={`Sist oppdatert ${timeLabel}`}
                    onClick={() => setShowInfo(true)}
                >
                    <Info className={styles.infoIcon} />
                </button>
            </header>

            <table className={styles.table}>
                <tbody>
                    {paddedCategories.map((cat) => (
                        <tr key={cat.id} className={styles.row}>
                            <td className={styles.label}>{cat.label}</td>
                            <td className={styles.count}>{cat.count}</td>
                        </tr>
                    ))}
                </tbody>
            </table>
        </section>
    );
}