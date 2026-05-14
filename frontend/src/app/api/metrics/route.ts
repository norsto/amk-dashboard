/**
 * app/api/metrics/route.ts - API-rute for dashbordmetrikker
 *
 * Eksponerer live KPI-metrikker på GET /api/metrics.
 *
 * Denne ruten polles hvert 30. sekund av useMetrics()-hooken (brukt av
 * AnswerTimeContainer og IncomingCallsContainer). Hvert kall:
 *  1. Trunkerer gjeldende tid til starten av den gjeldende timen (--as-of).
 *  2. Starter Python-scriptet export_dashboard_metrics_for_next.py som en
 *     underprosess med det tidsstempelet.
 *  3. Parser JSON-en skrevet til stdout og returnerer den til klienten.
 *
 * Metrikk-scriptet er raskt (~2 sek), så ingen caching trengs her — ferske data
 * hentes ved hver polling slik at «siste time»-vinduet forblir nøyaktig.
 *
 * Feilhåndtering:
 *   Hvis scriptet ikke skriver noe til stdout, eller avsluttes med feil, returnerer
 *   ruten et 500 JSON-svar med feilmeldingen slik at klienten kan logge det
 *   og planlegge et nytt forsøk.
 *
 * Miljøvariabler som brukes:
 *   FORECAST_113_PYTHON - Python-kjørbar (standard: "python3").
 *
 * Merk: `dynamic`-eksporten deaktiverer statisk caching slik at hver
 *       forespørsel treffer Python-prosessen direkte.
 */

import { NextResponse } from "next/server";
import { execFile } from "node:child_process";
import { join, resolve } from "node:path";

// Aldri serve et cachet svar — metrikker må alltid reflektere gjeldende time.
export const dynamic = "force-dynamic";

export async function GET() {
    // Finn monorepo-roten fra Next.js sin arbeidskatalog (frontend/).
    const repoRoot = resolve(process.cwd(), "..");
    const script = join(repoRoot, "dashboard", "tools", "export_dashboard_metrics_for_next.py");
    const python = process.env.FORECAST_113_PYTHON ?? "python3";

    try {
        const stdout = await new Promise<string>((resolve, reject) => {
            // Trunkerer til gjeldende time slik at scriptets «siste 1 time»-vindu
            // er forankret til en ren timegrense, i samsvar med prognosetidsstemplene.
            const now = new Date();
            now.setMinutes(0, 0, 0);
            const asOf = now.toISOString();

            execFile(python, [script, "--as-of", asOf], {
                cwd: join(repoRoot, "dashboard"),  // må kjøres fra dashboard/ slik at importer fungerer
                maxBuffer: 10 * 1024 * 1024, // 10 MB — romslig for JSON-sikkerhet
                timeout: 30_000, // 30 sek absolutt grense for metrikk-scriptet
                env: {
                    ...process.env,
                    PYTHONUTF8: "1", // sikrer UTF-8-utdata på Windows
                },
            }, (error, stdout) => {
                // Foretrekk stdout selv om prosessen også sendte en feil,
                // fordi scriptet kan skrive gyldig JSON før det avsluttes med feil.
                if (stdout?.trim()) resolve(stdout);
                else reject(error ?? new Error("No stdout"));
            });
        });

        return NextResponse.json(JSON.parse(stdout.trim()));
    } catch (e) {
        const msg = e instanceof Error ? e.message : String(e);
        return NextResponse.json({ error: msg }, { status: 500 });
    }
}
