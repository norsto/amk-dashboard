/**
 * components/InfoModal/InfoModal.tsx - Gjenbrukbart info-modal-overlegg
 *
 * Renderer et forklarende modal når en operatør klikker på en info-knapp (i) på
 * et dashbordpanel.
 *
 * Implementasjonsdetaljer:
 *  - React Portal   - rendres inn i document.body slik at det unngår enhver CSS-
 *                      stabelkontekst opprettet av dashbordgridceller.
 *  - Body-klasser   - to klasser legges til <body> mens modalen er åpen:
 *      "modal-open"                       - reservert for fremtidig rullelås-logikk
 *      "modal-highlight-{highlightClass}" - løfter det relevante gridpanelet
 *                                           over overlegget (z-index 200)
 *                                           via globals.css-regler.
 *  - CSS Grid       - overlegget bruker samme 20×12-grid som dashbordet,
 *                     slik at `.box` kan posisjoneres i `data-position` /
 *                     `data-vertical`-kombinasjoner som er justert mot panelet
 *                     som beskrives.
 *  - Klikk utenfor  - klikk på det halvgjennomsiktige bakdropet kaller onClose.
 *                     Den indre `.box` stopper propagering for å unngå lukking
 *                     når brukeren klikker inne i modalen.
 *
 * Forhåndsdefinerte posisjoner (se InfoModal.module.css for grid-kolonne/rad-verdier):
 *   position="left" + verticalAlign="center" -> PrognosisChart-modal
 *   position="center" + verticalAlign="bottom" -> IncomingCalls-modal
 *   position="right" + verticalAlign="center" -> Queues-modal
 */

"use client";

import { useEffect } from "react";
import { X } from "lucide-react";
import { createPortal } from "react-dom";
import styles from "./InfoModal.module.css";

type InfoModalProps = {
    title: string;
    children: React.ReactNode;
    onClose: () => void;
    /* Må samsvare med et data-area-attributt i DashboardRuntime og en regel i globals.css.
     * Verdier: "chart", "incoming", "queues".
     */
    highlightClass: string;
    /* Horisontal posisjon for modalboksen i dashbordgriddet. */
    position?: "left" | "center" | "right";
    /* Vertikal posisjon for modalboksen i dashbordgriddet. */
    verticalAlign?: "top" | "center" | "bottom";
};

export default function InfoModal({
    title,
    children,
    onClose,
    highlightClass,
    position = "center",
    verticalAlign = "center",
}: InfoModalProps) {

    useEffect(() => {
        // Legg til body-klasser slik at det uthevede panelet stiger over overlegget.
        document.body.classList.add("modal-open");
        document.body.classList.add(`modal-highlight-${highlightClass}`);
        return () => {
            // Alltid rydd opp ved avmontering, selv om onClose ikke ble kalt.
            document.body.classList.remove("modal-open");
            document.body.classList.remove(`modal-highlight-${highlightClass}`);
        };
    }, [highlightClass]);

    return createPortal(
        <div
            className={styles.modal}
            data-position={position}
            data-vertical={verticalAlign}
            onClick={onClose}
        >
            {/* Modalboks - stopPropagation forhindrer at backdrop-klikk utløses */}
            <div className={styles.box} onClick={(e) => e.stopPropagation()}>
                <div className={styles.header}>
                    <h2 className={styles.title}>{title}</h2>
                    <button className={styles.close} onClick={onClose} aria-label="Lukk">
                        <X className={styles.closeIcon} />
                    </button>
                </div>

                {/* Forklarende innhold */}
                <div className={styles.body}>
                    {children}
                </div>

                {/* Eksplisitt «OK»-knapp */}
                <button className={styles.ok} onClick={onClose}>OK</button>
            </div>
        </div>,
        document.body
    );
}