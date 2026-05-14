/**
 * components/Messages/Messages.tsx - HDO-meldingspanel
 *
 * Viser en liste over operative meldinger fra HDO.
 * Hver melding har en tittel og brødtekst. Meldinger rendres med et rødt trekant-varselikon.
 *
 * Panelhodet viser en stilisert HDO-logo
 *
 * Gjeldende status: hardkodet for prototypen - meldinger sendes som et statisk
 * array fra DashboardRuntime. I produksjon ville denne komponenten motta live
 * meldinger fra en HDO-varslingsfeed eller CMS.
 *
 * Dette er en vanlig serverkompatibel komponent.
 */

import styles from "./Messages.module.css";

type Message = {
    id: number;
    title: string;
    body: string;
    type: "warning";
};

type MessagesProps = {
    messages: Message[];
};

export default function Messages({ messages }: MessagesProps) {
    return (
        <section className={styles.container} aria-label="Meldinger">
            <header className={styles.header}>
                {/* HDO-logo */}
                <svg className={styles.hdoLogo} xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64" fill="none">
                    <circle cx="32" cy="8"  r="8" fill="var(--off-white)"/>
                    <circle cx="32" cy="32" r="8" fill="var(--off-white)"/>
                    <circle cx="56" cy="32" r="8" fill="var(--off-white)"/>
                    <circle cx="8"  cy="32" r="8" fill="var(--off-white)"/>
                    <circle cx="32" cy="56" r="8" fill="var(--off-white)"/>
                </svg>
                <h2 className={styles.heading}>Meldinger fra HDO</h2>
            </header>

            <ul className={styles.list}>
                {messages.map((msg) => (
                    <li key={msg.id} className={styles.message}>
                        <div className={styles.messageHeader}>
                            {/* Varselikon */}
                            {msg.type === "warning" && (
                                <svg className={styles.alertIcon} xmlns="http://www.w3.org/2000/svg" viewBox="0 0 60 60" fill="none">
                                    <path d="M52.6259 46.7652L32.6536 9.67539C31.238 7.0457 27.4669 7.0457 26.0501 9.67539L6.07902 46.7652C5.77165 47.3361 5.61755 47.9769 5.63176 48.6252C5.64597 49.2734 5.828 49.9068 6.16009 50.4637C6.49218 51.0206 6.96298 51.4818 7.52653 51.8024C8.09008 52.123 8.72714 52.292 9.3755 52.293H49.3236C49.9724 52.2931 50.6102 52.1248 51.1746 51.8046C51.7389 51.4844 52.2105 51.0232 52.5433 50.4662C52.8761 49.9092 53.0586 49.2753 53.0731 48.6266C53.0876 47.9779 52.9335 47.3366 52.6259 46.7652ZM29.3525 46.5508C28.8889 46.5508 28.4358 46.4133 28.0503 46.1558C27.6649 45.8983 27.3645 45.5322 27.1871 45.1039C27.0097 44.6757 26.9633 44.2044 27.0537 43.7498C27.1442 43.2951 27.3674 42.8775 27.6952 42.5497C28.023 42.222 28.4406 41.9988 28.8952 41.9083C29.3499 41.8179 29.8211 41.8643 30.2494 42.0417C30.6776 42.2191 31.0437 42.5195 31.3012 42.9049C31.5587 43.2903 31.6962 43.7435 31.6962 44.207C31.6962 44.8286 31.4493 45.4248 31.0097 45.8643C30.5702 46.3039 29.9741 46.5508 29.3525 46.5508ZM31.8978 22.9785L31.2251 37.2754C31.2251 37.7727 31.0276 38.2496 30.6759 38.6012C30.3243 38.9528 29.8474 39.1504 29.3501 39.1504C28.8528 39.1504 28.3759 38.9528 28.0243 38.6012C27.6727 38.2496 27.4751 37.7727 27.4751 37.2754L26.8025 22.9844C26.7873 22.6429 26.8411 22.3018 26.9606 21.9816C27.0801 21.6613 27.2629 21.3684 27.498 21.1202C27.7331 20.8721 28.0158 20.6739 28.3291 20.5373C28.6425 20.4007 28.9802 20.3287 29.322 20.3254H29.3466C29.6907 20.3252 30.0314 20.3948 30.3479 20.5298C30.6644 20.6649 30.9503 20.8627 31.1883 21.1113C31.4262 21.3599 31.6114 21.6542 31.7325 21.9763C31.8537 22.2984 31.9083 22.6417 31.8931 22.9855L31.8978 22.9785Z" fill="#E44612"/>
                                </svg>
                            )}
                            <h3 className={styles.messageTitle}>{msg.title}</h3>
                        </div>
                        <p className={styles.messageBody}>{msg.body}</p>
                    </li>
                ))}
            </ul>
        </section>
    );
}