/**
 * components/Queues/Queues.tsx- Kødybde per AMK-lokasjon-panel
 *
 * Presentasjonskomponent for «Kø i LGV - Nå» (Kø hos legevakt, akkurat nå).
 *
 * Viser opptil 5 lokasjoner med gjeldende kødybde og lengste ventetid.
 * Formatet er: `Oslo   5 (2m)` - antall etterfulgt av ventetid i minutter.
 *
 * Som IncomingCalls rendrer tabellen alltid nøyaktig 5 rader; tomme
 * plassholderrader legges til når færre oppføringer er oppgitt.
 *
 * En info-knapp (i) åpner en InfoModal som forklarer panelformatet.
 *
 * Data leveres av QueuesContainer; denne komponenten er rent UI.
 */

"use client";

import { useState } from "react";
import { Info } from "lucide-react";
import InfoModal from "@/components/InfoModal";
import styles from "./Queues.module.css";

type QueueEntry = {
    id: number;
    location: string;
    count: number;
    waitMinutes: number;
};

type QueueProps = {
    title: string;
    entries: QueueEntry[];
    /* Tidsstempel for siste metrikk-henting - vises i info-knappens verktøytips. */
    updatedAt: Date;
};

export default function Queue({ title, entries, updatedAt }: QueueProps) {
    const [showInfo, setShowInfo] = useState(false);

    const timeLabel = updatedAt.toLocaleTimeString("no-NO", {
        hour: "2-digit",
        minute: "2-digit",
    });

    // Fyll til nøyaktig 5 rader med tomme sentineler slik at tabellhøyden er fast.
    const paddedEntries = [
        ...entries.slice(0, 5),
        ...Array.from({ length: Math.max(0, 5 - entries.length) }, (_, i) => ({
            id: -1 - i,
            location: "",
            count: "",
            waitMinutes: "",
        })),
    ];

    return (
        <section className={styles.container} aria-label={title}>
            {/* InfoModal rendres via portal inn i document.body når åpen */}
            {showInfo && (
                <InfoModal
                    title="Kø i LGV – Nå"
                    onClose={() => setShowInfo(false)}
                    highlightClass="queues"   // utløser body.modal-highlight-queues i globals.css
                    position="right"
                    verticalAlign="center"
                >
                    <p>Denne seksjonen viser hvor mange personer som står i telefonkø til hver legevakt, samt hvor lenge den som har ventet lengst har stått i kø.</p>
                    <ul>
                        <li><strong>Antall personer</strong> vises i det første nummeret <strong>5</strong>(2m)</li>
                        <li>Ventetid for den som har ventet vises i parantesen 5(<strong>2m</strong>)</li>
                    </ul>
                    <p>Når den som har ventet lengst blir besvart, oppdateres ventetiden til å vise hvor lenge nestemann i køen har ventet.</p>
                </InfoModal>
            )}

            <header className={styles.header}>
                <h2 className={styles.heading}>{title}</h2>
                {/* Info-knapp */}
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
                    {paddedEntries.map((entry) => (
                        <tr key={entry.id} className={styles.row}>
                            <td className={styles.location}>{entry.location}</td>
                            <td className={styles.count} aria-live="polite">
                                {/* Render kun antall/ventetid for ekte oppføringer (id > 0) */}
                                {entry.id > 0 ? (
                                    <>
                                        {entry.count}
                                        <span className={styles.wait}>({entry.waitMinutes}m)</span>
                                    </>
                                ) : ""}
                            </td>
                        </tr>
                    ))}
                </tbody>
            </table>
        </section>
    );
}