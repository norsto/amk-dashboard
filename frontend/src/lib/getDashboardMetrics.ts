/**
 * lib/getDashboardMetrics.ts - Serversiden henter for dashbordmetrikker
 *
 * Kjører Python-scriptet `dashboard/tools/export_dashboard_metrics_for_next.py`
 * og returnerer den parsede KPI-payloaden for gjeldende time.
 *
 * I motsetning til getForecast113Series cacher IKKE denne funksjonen resultatet -
 * metrikk-scriptet er raskt (~2 sek) og dataene endres hvert 30. sekund mens
 * useMetrics-hooken poller /api/metrics. Uten caching forblir «siste 1 time»-
 * vinduene nøyaktige uten ekstra kompleksitet.
 *
 * Reserve: returnerer en tom payload (alle arrays tomme, prosent 0) hvis
 * datakatalogen mangler eller scriptet feiler, slik at UI-et degraderer trygt.
 *
 * Miljøvariabler som brukes:
 *   AMK_DATA_DIR          Sti til CSV-datakatalogen.
 *   FORECAST_113_PYTHON   Python-kjørbar (standard: "python3").
 */

import { execFile } from "node:child_process";
import { stat } from "node:fs/promises";
import { join, resolve } from "node:path";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);

// Lokale typer
// Disse speiler JSON-strukturen sendt av export_dashboard_metrics_for_next.py.
// De er holdt lokale (ikke eksportert fra types/) fordi de kun brukes her
// og i API-ruten - hooken i useMetrics.ts re-deklarerer hva den trenger.

type IncomingCategory = { id: number; label: string; count: number };
type QueueEntry = { id: number; location: string; count: number; waitMinutes: number };
type AnswerTimeRow = { id: number; label: string; callCount: number; avgSeconds: number };

export type DashboardMetricsPayload = {
  /** UTC-ms-tidsstempel som representerer «nå» i henhold til Python-scriptet. */
  nowTs: number;
  /** Topp-5 innkommende anropskategorier for siste time, etter volum. */
  incomingCategories: IncomingCategory[];
  /** Kødybde per AMK-lokasjon for siste time. */
  queueEntries: QueueEntry[];
  /** Svartidsbøtte-rader (under 10 sek, 11–20 sek, over 20 sek). */
  answerTimeRows: AnswerTimeRow[];
  /** Prosent av 113-anrop besvart innen 10 sekunder siste time. */
  answeredWithin10Percent: number;
};

// Hjelpere
/** Returnerer en trygg nullverdi-payload når data er utilgjengelig. */
function fallbackPayload(): DashboardMetricsPayload {
  return {
    nowTs: Date.now(),
    incomingCategories: [],
    queueEntries: [],
    answerTimeRows: [],
    answeredWithin10Percent: 0,
  };
}

/**
 * Returnerer true hvis AMK-datakatalogen eksisterer og er en katalog.
 * Bruker AMK_DATA_DIR-miljøvariabelen når satt; faller ellers tilbake til
 * den konvensjonelle student_data-stien relativt til reporoten.
 */
async function dataDirectoryConfigured(repoRoot: string): Promise<boolean> {
  const fromEnv = process.env.AMK_DATA_DIR;
  const dir = fromEnv ? resolve(fromEnv) : join(repoRoot, "dashboard", "data", "student_data");
  try {
    const s = await stat(dir);
    return s.isDirectory();
  } catch {
    return false;
  }
}

// Offentlig API
/**
 * Henter gjeldende-time KPI-metrikker ved å kjøre Python-metrikk-scriptet.
 *
 * Kalles én gang på serveren under den første siderendringen (i page.tsx).
 * Etterpå poller klienten /api/metrics hvert 30. sek via useMetrics().
 *
 * Returnerer fallbackPayload() ved enhver feil.
 */
export async function getDashboardMetrics(): Promise<DashboardMetricsPayload> {
  const repoRoot = resolve(process.cwd(), "..");

  // Hopp over Python helt hvis datakatalogen ikke er satt opp.
  const hasData = await dataDirectoryConfigured(repoRoot);
  if (!hasData) return fallbackPayload();

  const script = join(repoRoot, "dashboard", "tools", "export_dashboard_metrics_for_next.py");
  const python = process.env.FORECAST_113_PYTHON ?? "python3";

  // Trunkerer til starten av gjeldende time slik at Python-scriptets
  // «siste 1 time»-vindu er i samsvar med prognosens timebøtter.
  const now = new Date();
  now.setMinutes(0, 0, 0);
  const asOf = now.toISOString();

  try {
    const { stdout } = await execFileAsync(python, [script, "--as-of", asOf], {
      cwd: join(repoRoot, "dashboard"),  // dashboard/ må være cwd for at Python-importer skal fungere
      timeout: 30_000,                   // 30 sek er romslig; scriptet tar vanligvis ~2 sek
      maxBuffer: 20 * 1024 * 1024,       // 20 MB - trygg øvre grense for JSON-utdata
      env: { ...process.env, PYTHONUTF8: "1" },
    });

    const parsed = JSON.parse(stdout) as DashboardMetricsPayload;

    // Valider hvert felt individuelt slik at en delvis feil ikke brekker UI-et.
    return {
      nowTs: Number.isFinite(parsed.nowTs) ? parsed.nowTs : Date.now(),
      incomingCategories: Array.isArray(parsed.incomingCategories) ? parsed.incomingCategories : [],
      queueEntries: Array.isArray(parsed.queueEntries) ? parsed.queueEntries : [],
      answerTimeRows: Array.isArray(parsed.answerTimeRows) ? parsed.answerTimeRows : [],
      answeredWithin10Percent: Number.isFinite(parsed.answeredWithin10Percent)
        ? parsed.answeredWithin10Percent
        : 0,
    };
  } catch {
    // Enhver feil (tidsavbrudd, parse-feil, skript-krasj) returnerer trygge standardverdier.
    return fallbackPayload();
  }
}