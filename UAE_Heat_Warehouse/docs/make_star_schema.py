# ============================================================
# Simplified star schema for the report (Requirement 3, §4):
# same structure as the original figure, now with the analytics
# tables. Output: docs/star_schema_simplified.png
# ============================================================
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

OUT = Path(__file__).resolve().parent
INK, INK2, LINE, EDGE = "#1a1a1a", "#555555", "#c9c6bb", "#c9c6bb"
FACT_FILL, ANALYTICS_FILL, DIM_FILL = "#ecebe8", "#f8eee4", "#ffffff"
ANALYTICS_EDGE, VIEW_EDGE, VIEW_FILL = "#e0b48f", "#2f7bd9", "#eef4fb"

W, H = 6.5, 5.3
fig = plt.figure(figsize=(W, H))
ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, W); ax.set_ylim(H, 0); ax.axis("off")
UP = 0.42   # shift the diagram up under the title

DW, FW, BH, FH = 1.45, 1.95, 0.42, 0.42
LX, FX, RX = 0.12, (W - 1.95) / 2, W - 0.12 - 1.45
facts = {  # name: (subtitle, y centre, analytics?)
    "FactCellHeatMonthly": ("grid cell × month · LST_Sum, ValidObs", 1.25 - UP, False),
    "FactPopulationExposure": ("grid cell · 2020 baseline", 1.82 - UP, False),
    "FactLandCover": ("grid cell × class · 2020", 2.39 - UP, False),
    "FactGreeningPlan": ("grid cell · recommended greening", 2.96 - UP, True),
    "FactCentreLSTForecast": ("centre × month · 2025 backtest, 2026", 3.53 - UP, True),
    "FactEmirateLSTForecast": ("emirate × scope × month · forecast", 4.10 - UP, True),
}
dims = {  # name: (subtitle, x left, y centre, analytics?)
    "DimDate": ("months + thresholds + 2026", LX, 1.25 - UP, False),
    "DimUrbanCenter": ("16 centres + unknown", LX, 2.39 - UP, False),
    "DimEmirate": ("7 emirates", LX, 3.53 - UP, False),
    "DimGridCell": ("71,164 cells, 1 km · heat profile", RX, 1.82 - UP, False),
    "DimLandCover": ("11 WorldCover classes", RX, 2.66 - UP, False),
}
links = {
    "FactCellHeatMonthly": ["DimDate", "DimUrbanCenter", "DimEmirate", "DimGridCell"],
    "FactPopulationExposure": ["DimDate", "DimUrbanCenter", "DimEmirate", "DimGridCell"],
    "FactLandCover": ["DimDate", "DimUrbanCenter", "DimEmirate", "DimGridCell", "DimLandCover"],
    "FactGreeningPlan": ["DimDate", "DimUrbanCenter", "DimEmirate", "DimGridCell"],
    "FactCentreLSTForecast": ["DimDate", "DimUrbanCenter"],
    "FactEmirateLSTForecast": ["DimDate", "DimEmirate"],
}


def box(x, yc, w, h, title, sub, fill, edge, ls="-"):
    ax.add_patch(FancyBboxPatch((x, yc - h / 2), w, h, boxstyle="round,pad=0,rounding_size=0.05",
                                fc=fill, ec=edge, lw=0.9, ls=ls, zorder=3))
    ax.text(x + w / 2, yc - 0.075, title, ha="center", va="center", fontsize=7.6, weight="bold", color=INK, zorder=4)
    ax.text(x + w / 2, yc + 0.095, sub, ha="center", va="center", fontsize=6.1, color=INK2, zorder=4)


for f, (sub, yc, an) in facts.items():
    box(FX, yc, FW, FH, f, sub, ANALYTICS_FILL if an else FACT_FILL, ANALYTICS_EDGE if an else EDGE)
for d, (sub, x, yc, an) in dims.items():
    box(x, yc, DW, BH, d, sub, DIM_FILL, ANALYTICS_EDGE if an else EDGE)

# join lines: spread the attachment points along each box edge, ordered by the other end's height
ends = {}
for f, ds in links.items():
    for d in ds:
        ends.setdefault((d, "dim"), []).append(f)
        ends.setdefault((f, dims[d][1] == LX), []).append(d)


def attach(name, other, side_key, yc, h):
    lst = sorted(ends[side_key], key=lambda o: facts[o][1] if o in facts else dims[o][2])
    i, n = lst.index(other), len(lst)
    return yc - h / 2 + h * (i + 1) / (n + 1)


for f, ds in links.items():
    fy = facts[f][1]
    for d in ds:
        _, dx, dy, _ = dims[d]
        left = dx == LX
        y1 = attach(f, d, (f, left), fy, FH * 0.8)
        y2 = attach(d, f, (d, "dim"), dy, BH * 0.8)
        x1 = FX if left else FX + FW
        x2 = dx + DW if left else dx
        ax.plot([x2, x1], [y2, y1], color=LINE, lw=0.7, zorder=1)

# reporting views
vy = 4.85 - UP
box(FX, vy, FW, FH, "5 reporting views", "centre and emirate KPIs · scores · plan", VIEW_FILL, VIEW_EDGE, "--")
ax.add_patch(FancyArrowPatch((W / 2, facts["FactEmirateLSTForecast"][1] + FH / 2), (W / 2, vy - FH / 2),
                             arrowstyle="-|>,head_length=3,head_width=2", color=VIEW_EDGE, lw=0.8, ls="--",
                             zorder=2))

ax.text(0.12, 0.22, "Six fact tables share five dimensions", fontsize=10.5, weight="bold", color=INK, va="center")
ax.text(0.12, 0.47, "Star schema · each line is a foreign-key join · centres and emirates are dimensions",
        fontsize=7, color=INK2, va="center")
ax.text(0.12, 4.98, "Grey = core fact table · orange = analytics table (forecasts, greening plan; steps 07–08) · "
        "outlined = dimension", fontsize=6.4, color=INK2, va="center")
ax.text(0.12, 5.17, "Dashed = view computed from the facts, nothing stored", fontsize=6.4, color=INK2, va="center")
fig.savefig(OUT / "star_schema_simplified.png", dpi=300)
print("star_schema_simplified.png written")
