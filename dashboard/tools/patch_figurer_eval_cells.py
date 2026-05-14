"""Engangs-skript: oppdater figurer.ipynb celler 21, 23, 25 for JSON-basert eval."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NB = ROOT / "figurer.ipynb"

CELL_21 = r'''# --- Figur 9: sensitivitet treningsvindu (SARIMAX, 4 t) — fra JSON-cache ---
# Generer data én gang fra prosjektrot (tålmodighet — mange SARIMAX-fit):
#   python dashboard/tools/run_figure_eval.py
# Raskere test:  AMK_EVAL_N_ORIGINS=8 python dashboard/tools/run_figure_eval.py

import os
import sys
from pathlib import Path

if str(DASHBOARD) not in sys.path:
    sys.path.insert(0, str(DASHBOARD))

from evaluation.figure_metrics import default_eval_json_path, load_bundle

EVAL_JSON = Path(os.environ.get("AMK_EVAL_JSON", str(default_eval_json_path(ROOT))))
if not EVAL_JSON.is_file():
    raise FileNotFoundError(
        f"Mangler {EVAL_JSON}.\nKjør fra prosjektrot:\n  python dashboard/tools/run_figure_eval.py\n"
        "Valgfritt rask test: AMK_EVAL_N_ORIGINS=8 ..."
    )

_bundle = load_bundle(EVAL_JSON)
print(f"Laster figur 9–11-data fra: {EVAL_JSON}")
print(f"  generert UTC: {_bundle.get('generated_utc', '?')}")
print(
    f"  opprinnelser (horisont): {_bundle['meta'].get('origins_used', '?')} / "
    f"{_bundle['meta'].get('origins_requested', '?')}"
)

sensitivity = pd.DataFrame(_bundle["training_window_sensitivity"])
lab_days = [int(x) for x in sensitivity["days"]]
max_d = max(lab_days)
fixed_grid = {180, 365, 730, 1095}
labels = []
for d in lab_days:
    if d == 365:
        labels.append("365\n(valgt)")
    elif d == max_d and d not in fixed_grid:
        labels.append(f"Alle\n(~{d})")
    else:
        labels.append(str(d))

fig, ax1 = plt.subplots(figsize=(9, 4.7), layout="constrained")
x = np.arange(len(sensitivity))
bar_mae = ax1.bar(
    x - 0.2, sensitivity["mae"], width=0.4,
    color=COLORS["main"], label="Spåfeil (anrop/time)",
)
ax1.set_xlabel("Hvor mange dagers historikk modellen bruker")
ax1.set_ylabel("Feil på spådommen (anrop/time; lavere er bedre)", color=COLORS["main"])
ax1.tick_params(axis="y", labelcolor=COLORS["main"])
ax1.set_xticks(x)
ax1.set_xticklabels(labels)
ax1.set_ylim(0, max(sensitivity["mae"]) * 1.35)
for rect, val in zip(bar_mae, sensitivity["mae"]):
    ax1.text(
        rect.get_x() + rect.get_width() / 2,
        rect.get_height() + 0.04,
        f"{val:.2f}",
        ha="center", va="bottom", fontsize=9, color=COLORS["main"],
    )

ax2 = ax1.twinx()
bar_fit = ax2.bar(
    x + 0.2, sensitivity["fit_sec"], width=0.4,
    color=COLORS["weekend"], label="Regnetid",
)
ax2.set_ylabel("Hvor lang tid modellen bruker (sekunder)", color=COLORS["weekend"])
ax2.tick_params(axis="y", labelcolor=COLORS["weekend"])
ax2.set_ylim(0, max(sensitivity["fit_sec"]) * 1.25)
ax2.grid(False)
for rect, val in zip(bar_fit, sensitivity["fit_sec"]):
    ax2.text(
        rect.get_x() + rect.get_width() / 2,
        rect.get_height() + max(sensitivity["fit_sec"]) * 0.02,
        f"{val:.0f}s",
        ha="center", va="bottom", fontsize=9, color=COLORS["weekend"],
    )

ix365 = list(lab_days).index(365) if 365 in lab_days else None
if ix365 is not None:
    ax1.axvline(x=ix365, color="gray", linestyle="--", alpha=0.5, zorder=0, linewidth=1, label="Valgt: 365 dager")
h1, l1 = ax1.get_legend_handles_labels()
h2, l2 = ax2.get_legend_handles_labels()
ax1.legend(
    h1 + h2, l1 + l2,
    loc="upper right", frameon=True, fontsize=9, ncol=1, title="Tegnforklaring",
    title_fontsize=9,
)
ax1.set_title(
    "Mer historikk gir ikke alltid bedre spådom\n"
    "(gjennomsnitt 4-t MAE over samme test-opprinnelser som i figur 10)"
)

plt.savefig(FIGURES / "fig9_training_window_sensitivity.png")
plt.show()

print("Sensitivitetstabell (SARIMAX, 4 t, fra cache):")
print(sensitivity.to_string(index=False))
best = sensitivity.loc[sensitivity["mae"].idxmin()]
print(f"\nLavest MAE i tabellen: {int(best['days'])} dager (MAE = {best['mae']:.2f}, n={int(best['n'])})")
'''

CELL_23 = r'''# --- Figur 10: horisont + tabell — tall fra samme JSON som figur 9 ---
import os
from pathlib import Path

from evaluation.figure_metrics import bundle_to_horizon_frames, default_eval_json_path, load_bundle

EVAL_JSON = Path(os.environ.get("AMK_EVAL_JSON", str(default_eval_json_path(ROOT))))
_bundle = load_bundle(EVAL_JSON)
horizon_mae, horizon_std = bundle_to_horizon_frames(_bundle)
horizons = list(horizon_mae.columns)
n_used = int(_bundle["meta"].get("origins_used", 0))

print(f"Gjennomsnittlig feil over {n_used} test-opprinnelser:")
print(horizon_mae.to_string())
print("\nStandardavvik mellom opprinnelser:")
print(horizon_std.to_string())

fig, ax = plt.subplots(figsize=(10, 5.1), layout="constrained")
x = np.arange(len(horizons))
width = 0.2

colors = {
    "Siste time gjentatt":           "#95a5a6",
    "Samme tid forrige uke":          "#3498db",
    "Snitt for ukedag og time":       "#27ae60",
    "Vår modell (SARIMAX)":                              "#c0392b",
}

for i, model in enumerate(horizon_mae.index):
    mae_vals = horizon_mae.loc[model].values
    std_vals = horizon_std.loc[model].values
    ax.bar(
        x + (i - 1.5) * width, mae_vals, width,
        yerr=std_vals, capsize=2.5, ecolor="#333", color=colors[model], label=model,
        edgecolor="white", linewidth=0.75, zorder=2, error_kw=dict(lw=0.8, capthick=0.8),
    )

ax.set_xticks(x)
ax.set_xticklabels([f"{h} t" for h in horizons], fontsize=10.5)
ax.set_xlabel("Hvor mange timer fram modellen spår")
ax.set_ylabel("Gjennomsnittlig feil (anrop/time). Streker = hvor mye utfallet varierer")
ax.set_title("Jo lenger fram i tid, jo vanskeligere å spå\n(Sammenligning med enkle metoder)")
ax.legend(loc="upper left", frameon=True, fontsize=8.5, ncol=1, labelspacing=0.6)
ax.set_ylim(0, max(horizon_mae.values.max(), 12) * 1.12)
ax.margins(x=0.02)
ax.yaxis.set_major_formatter(
    mticker.FuncFormatter(lambda v, p: f"{v:,.0f}".replace(",", " "))
)
plt.savefig(FIGURES / "fig10_horizon_comparison.png")
plt.show()

fig_tab, ax_tab = plt.subplots(figsize=(8.1, 2.45), layout="constrained")
ax_tab.axis("off")
table_values = horizon_mae.round(2).astype(str).values
table = ax_tab.table(
    cellText=table_values,
    rowLabels=horizon_mae.index,
    colLabels=[f"{h} t" for h in horizons],
    cellLoc="center",
    rowLoc="left",
    loc="center",
    colColours=["#d8e3f0"] * len(horizons),
    rowColours=["#f0f0f0"] * len(horizon_mae.index),
    bbox=[0, 0, 1, 0.9],
)
table.auto_set_font_size(False)
for key, cell in table.get_celld().items():
    cell.set_linewidth(0.6)
    cell.set_edgecolor("#9fb0bf")
    r, c = key[0], key[1]
    if r == 0 and c >= 0:
        cell.set_text_props(weight="bold", size=10)
    elif c == -1 and r > 0:
        cell.set_text_props(size=9.5)
    else:
        cell.set_text_props(size=9.5)
table.set_fontsize(10)
table.scale(1, 1.65)
cells_td = table.get_celld()
for col_j, h in enumerate(horizons):
    best_row = horizon_mae[h].idxmin()
    row_i = list(horizon_mae.index).index(best_row) + 1
    cell = cells_td.get((row_i, col_j))
    if cell is not None:
        cell.set_facecolor("#d4edda")
for (r, c), cell in table.get_celld().items():
    if r == 0:
        cell.set_facecolor("#d0dce8")
        if c >= 0:
            cell.set_text_props(weight="bold", size=10.5)
ax_tab.set_title(
    f"Gjennomsnittlig feil per horisont ({n_used} test-opprinnelser; grønn = best i kolonnen)",
    pad=8, fontweight="600", fontsize=11,
)
plt.savefig(FIGURES / "fig10_horizon_table.png")
plt.show()
'''

CELL_25 = r'''# --- Figur 11: MAE etter tidspunkt for teststart (SARIMAX, 4 t) — fra JSON ---
import os
from pathlib import Path

from evaluation.figure_metrics import default_eval_json_path, load_bundle

EVAL_JSON = Path(os.environ.get("AMK_EVAL_JSON", str(default_eval_json_path(ROOT))))
_bundle = load_bundle(EVAL_JSON)
time_of_day = pd.DataFrame(_bundle["time_of_day"])
if time_of_day.empty:
    raise RuntimeError("Ingen time_of_day-rader i JSON — sjekk evalueringskjøring.")

tot_n = int(time_of_day["n"].sum())
wmean = float((time_of_day["mae"] * time_of_day["n"]).sum() / tot_n) if tot_n else float("nan")

fig, ax = plt.subplots(figsize=(8.2, 4.3), layout="constrained")
bar_colors = ["#2c6cb0", "#e67e22", "#c0392b"]
bars = ax.bar(
    time_of_day["segment"], time_of_day["mae"],
    color=bar_colors[: len(time_of_day)], edgecolor="white", linewidth=0.9, width=0.62, zorder=2,
)
for bar, mae_val, n_val in zip(bars, time_of_day["mae"], time_of_day["n"]):
    ax.text(
        bar.get_x() + bar.get_width() / 2,
        bar.get_height() + 0.2,
        f"{mae_val:.2f} anrop/time\n({int(n_val)} tester)",
        ha="center", va="bottom", fontsize=9.5,
    )
if tot_n:
    ax.axhline(
        wmean, color="gray", linestyle="--", alpha=0.75, linewidth=1, zorder=0,
        label=f"Vektet snitt av alle segmenter ({wmean:.2f})",
    )
ax.set_ylabel("Gjennomsnittlig feil (anrop per time)")
ax.set_xlabel("Tidspunkt da testen startet (spør om fire timer fram)")
ax.set_title(
    "Er spådommen bedre på dag enn på kveld?\n"
    "(SARIMAX; samme opprinnelser som figur 10)"
)
ax.set_ylim(0, max(time_of_day["mae"]) * 1.38)
ax.margins(x=0.03)
ax.legend(loc="upper right", frameon=True, fontsize=9.5)
ax.yaxis.set_major_formatter(
    mticker.FuncFormatter(lambda v, p: f"{v:,.0f}".replace(",", " "))
)
plt.savefig(FIGURES / "fig11_mae_by_time_of_day.png")
plt.show()

print("Segment (fra cache):")
for _, r in time_of_day.iterrows():
    print(f"  {r['segment']}: MAE={r['mae']:.2f}  (n={int(r['n'])})")
'''

def to_nb_source(s: str) -> list[str]:
    if not s.endswith("\n"):
        s += "\n"
    return [s]


def main() -> None:
    nb = json.loads(NB.read_text(encoding="utf-8"))
    nb["cells"][21]["source"] = to_nb_source(CELL_21)
    nb["cells"][23]["source"] = to_nb_source(CELL_23)
    nb["cells"][25]["source"] = to_nb_source(CELL_25)
    # Tøm cached outputs for disse cellene (kjøres på nytt lokalt)
    for idx in (21, 23, 25):
        nb["cells"][idx]["outputs"] = []
        nb["cells"][idx]["execution_count"] = None
    NB.write_text(json.dumps(nb, ensure_ascii=False, indent=1), encoding="utf-8")
    print("Patched", NB)


if __name__ == "__main__":
    main()