/** Direktevisning av klokke
 *
 * Viser gjeldende systemtid formatert som TT:MM (norsk lokalitet).
 * Oppdateres hvert sekund via en setInterval-timer.
 *
 * Initialtilstanden er null for å forhindre en hydreringsfeil mellom
 * den serverrendrede HTML-en (som ikke har noen "gjeldende tid") og
 * den første klientsiderenderingen. Komponenten rendrer ingenting før
 * det første useEffect-tikket utløses på klienten.
 *
 * «Sist oppdatert»-etiketten speiler tiden som vises, og reflekterer at
 * dashborddata oppdateres i takt med klokken. I en produksjonsbygg
 * kunne denne etiketten i stedet vise det faktiske siste data-hentetidsstempelet.
 */

"use client";

import { useState, useEffect } from "react";
import styles from "./Clock.module.css";

export default function Clock() {
    // null ved SSR / første rendering for å unngå hydreringsfeil.
    const [time, setTime] = useState<Date | null>(null);

    useEffect(() => {
        setTime(new Date()); // sett umiddelbart ved montering
        const interval = setInterval(() => {
            setTime(new Date());
        }, 1000); // oppdater hvert sekund
        return () => clearInterval(interval); // rydding ved avmontering
    }, []);

    // Formater som TT:MM med norsk lokalitet (24-timers klokke).
    const format = (d: Date) =>
        d.toLocaleTimeString("no-NO", { hour: "2-digit", minute: "2-digit" });

    // Render ingenting før klientsiden har hentet tid.
    if (!time) return null;

    return (
        <div className={styles.container}>
            <h1 className={styles.time}>{format(time)}</h1>
            <p className={styles.label}>Sist oppdatert: {format(time)}</p>
        </div>
    );
}