/**
 * lib/getForecast113Series.ts - Serversiden SARIMAX-prognose-henter
 *
 * Kjører Python-scriptet `dashboard/tools/export_forecast_113_for_next.py`
 * som en underprosess og returnerer den parsede prognose-payloaden.
 *
 * Nøkkelatferd
 *  - Minnecache        - Resultatet caches i FORECAST_113_CACHE_TTL_MS
 *                        (standard 1 time) slik at gjentatte forespørsler innenfor
 *                        det vinduet returneres umiddelbart uten å starte Python.
 *  - Samtidighetslås   - `inFlight` holder et enkelt pågående Promise. Eventuelle
 *                        samtidige kallere (f.eks. serverkomponentens forhåndshenting
 *                        og en klientpolling som ankommer samtidig) mottar samme
 *                        Promise, slik at bare én Python-prosess kjøres.
 *  - Reservedata       - Hvis datakatalogen mangler eller scriptet feiler,
 *                        returnerer funksjonen syntetisk eksempeldata fra
 *                        sampleForecast113Series.ts slik at UI-et aldri brekker.
 *
 * Scriptflagg som brukes
 *  --as-of <ISO>         Frys «nå» til starten av gjeldende UTC-time.
 *  --no-regional-exog    Hopp over vær-/trafikkeksogene features (raskere).
 *  --training-days 90    Bruk kun de siste 90 dagene (~1 min kjøretid).
 *  --horizon-hours 8     Produser 8 timers prognose.
 */

import { execFile } from "node:child_process";
import { stat } from "node:fs/promises";
import { join, resolve } from "node:path";

import { sampleForecast113Payload } from "@/lib/sampleForecast113Series";
import type { Forecast113Payload, Forecast113Row } from "@/types/forecast113";

// Cache-konfigurasjon
const CACHE_TTL_MS = Number(process.env.FORECAST_113_CACHE_TTL_MS ?? 3_600_000);

/** Cachet resultat fra siste vellykkede Python-kjøring. */
let cachedPayload: Forecast113Payload | null = null;

/** Tidsstempel (ms) for når cachen sist ble fylt. */
let cachedAtMs = 0;

/** Pågående Promise, delt av samtidige kallere for å unngå dupliserte kjøringer. */
let inFlight: Promise<Forecast113Payload> | null = null;

// Valideringshjelpere
/** Typevakt: bekrefter at en verdi er et endelig JS-tall (ekskluderer NaN / ±Infinity). */
function isFiniteNumber(x: unknown): x is number {
  return typeof x === "number" && Number.isFinite(x);
}

/**
 * Konverterer ett rå JSON-objekt fra Python-scriptets `series`-array til en
 * typet Forecast113Row. Returnerer null hvis det påkrevde `ts`-feltet mangler
 * eller er ikke-endelig (lar kalleren filtrere ut deformerte rader).
 */
function normalizeRow(raw: Record<string, unknown>): Forecast113Row | null {
  if (!isFiniteNumber(raw.ts)) return null;

  // Bevar nestede objekter kun hvis de har riktig form.
  const incomingCategories =
    raw.incomingCategories && typeof raw.incomingCategories === "object"
      ? (raw.incomingCategories as Forecast113Row["incomingCategories"])
      : null;
  const answerStats =
    raw.answerStats && typeof raw.answerStats === "object"
      ? (raw.answerStats as Forecast113Row["answerStats"])
      : null;

  return {
    ts: raw.ts,
    // Tving null-aktige / ikke-endelige tall til null (JSON kan bruke null eller utelate).
    actual:
      raw.actual === null || raw.actual === undefined
        ? null
        : isFiniteNumber(raw.actual) ? raw.actual : null,
    answered:
      raw.answered === null || raw.answered === undefined
        ? null
        : isFiniteNumber(raw.answered) ? raw.answered : null,
    answeredWithin10:
      raw.answeredWithin10 === null || raw.answeredWithin10 === undefined
        ? null
        : isFiniteNumber(raw.answeredWithin10) ? raw.answeredWithin10 : null,
    incomingCategories,
    answerStats,
    inSample:
      raw.inSample === null || raw.inSample === undefined
        ? null
        : isFiniteNumber(raw.inSample) ? raw.inSample : null,
    forecast:
      raw.forecast === null || raw.forecast === undefined
        ? null
        : isFiniteNumber(raw.forecast) ? raw.forecast : null,
    lower:
      raw.lower === null || raw.lower === undefined
        ? null
        : isFiniteNumber(raw.lower) ? raw.lower : null,
    upper:
      raw.upper === null || raw.upper === undefined
        ? null
        : isFiniteNumber(raw.upper) ? raw.upper : null,
  };
}

/**
 * Parser den rå stdout-stringen fra Python-scriptet til en Forecast113Payload.
 * Faller tilbake til eksempeldata (med feilmelding) hvis parsing feiler eller
 * serien er tom / mangler nowTs.
 */
function parsePythonPayload(stdout: string): Forecast113Payload {
  let parsed: unknown;
  try {
    parsed = JSON.parse(stdout) as unknown;
  } catch {
    return { ...sampleForecast113Payload(), source: "sample", error: "Ugyldig JSON fra eksportør" };
  }

  if (!parsed || typeof parsed !== "object") {
    return { ...sampleForecast113Payload(), source: "sample", error: "Tomt eksportørsvar" };
  }

  const o = parsed as Record<string, unknown>;
  const rawSeries = Array.isArray(o.series) ? o.series : [];

  // Normaliser og filtrer ut deformerte rader.
  const series: Forecast113Row[] = [];
  for (const item of rawSeries) {
    if (!item || typeof item !== "object") continue;
    const row = normalizeRow(item as Record<string, unknown>);
    if (row) series.push(row);
  }

  const nowTs = isFiniteNumber(o.nowTs) ? o.nowTs : null;
  const trainingDaysUsed = isFiniteNumber(o.trainingDaysUsed) ? o.trainingDaysUsed : undefined;
  const error = typeof o.error === "string" ? o.error : undefined;

  // Krev minst én rad og gyldig nowTs før vi behandler dette som live-data.
  if (!series.length || nowTs === null) {
    const s = sampleForecast113Payload();
    return {
      ...s,
      source: "sample",
      error: error ?? (series.length ? "Mangler nowTs i eksportørutdata" : "Ingen serierader"),
    };
  }

  return { nowTs, trainingDaysUsed, series, source: "sarimax", error };
}

/**
 * Sjekker om datakatalogen finnes og faktisk er en katalog.
 * Returnerer false uten å kaste feil hvis stien ikke eksisterer.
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
 * Returnerer gjeldende SARIMAX-prognose-payload.
 *
 * Samtidighet: flere samtidige kallere mottar samme Promise.
 * Caching: resultatet lagres i modulomfang i CACHE_TTL_MS millisekunder.
 * Reserve: eksempeldata returneres hvis data er utilgjengelig eller scriptet feiler.
 */
export async function getForecast113Series(): Promise<Forecast113Payload> {
  // Tillat å omgå Python helt for utvikling eller demo-modus.
  if (process.env.FORECAST_113_FORCE_SAMPLE === "1") {
    return sampleForecast113Payload();
  }

  // Returner cachet payload hvis den fortsatt er fersk.
  if (CACHE_TTL_MS > 0 && cachedPayload && Date.now() - cachedAtMs < CACHE_TTL_MS) {
    return cachedPayload;
  }

  // Hvis en Python-kjøring allerede pågår, vent på den i stedet for å starte en ny.
  if (inFlight) return inFlight;

  inFlight = (async () => {
    const repoRoot = resolve(process.cwd(), "..");

    // Returner eksempeldata umiddelbart hvis datakatalogen ikke er satt opp.
    const hasData = await dataDirectoryConfigured(repoRoot);
    if (!hasData) {
      inFlight = null;
      return sampleForecast113Payload();
    }

    // Bygg argumentlisten for Python-scriptet.
    const script = join(repoRoot, "dashboard", "tools", "export_forecast_113_for_next.py");
    const python = process.env.FORECAST_113_PYTHON ?? "python3";
    const args = [script];

    // Forankre prognosen til starten av gjeldende UTC-time.
    const now = new Date();
    now.setMinutes(0, 0, 0);
    args.push("--as-of", now.toISOString());

    args.push("--training-days", "90");
    args.push("--horizon-hours", "8");

    try {
      console.log("Kjører:", python, args.join(" "));
      const { stdout } = await new Promise<{ stdout: string }>((resolve, reject) => {
        execFile(python, args, {
          cwd: join(repoRoot, "dashboard"),
          maxBuffer: 50 * 1024 * 1024, // 50 MB - SARIMAX JSON kan bli stor
          timeout: Number(process.env.FORECAST_113_EXEC_TIMEOUT_MS ?? 480_000),
          env: { ...process.env, PYTHONUTF8: "1" },
        }, (error, stdout) => {
          if (stdout?.trim()) {
            resolve({ stdout });
          } else {
            reject(error ?? new Error("No stdout"));
          }
        });
      });

      const payload = parsePythonPayload(stdout.trim());

      // Lagre i cache på modulnivå.
      if (CACHE_TTL_MS > 0) {
        cachedPayload = payload;
        cachedAtMs = Date.now();
      }
      return payload;
    } catch (e) {
      // Logg feilen men returner alltid noe UI-et kan vise.
      const msg = e instanceof Error ? e.message : String(e);
      console.error("PROGNOSE-FEIL:", msg);
      const fallback: Forecast113Payload = {
        ...sampleForecast113Payload(),
        source: "sample",
        error: `Kunne ikke kjøre SARIMAX-eksport: ${msg}`,
      };
      // Cache reservedataene også slik at vi ikke hamrer Python ved hver forespørsel.
      if (CACHE_TTL_MS > 0) {
        cachedPayload = fallback;
        cachedAtMs = Date.now();
      }
      return fallback;
    } finally {
      // Fjern alltid låsen slik at neste forespørsel etter TTL-utløp kan kjøre.
      inFlight = null;
    }
  })();

  return inFlight;
}