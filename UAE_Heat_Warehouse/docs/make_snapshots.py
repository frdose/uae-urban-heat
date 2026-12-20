# Data snapshots for the report (§3): four aligned 1 km layers of the study area.
# Output: docs/data_snapshots.png
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import rasterio
from matplotlib.colors import LogNorm

PROC = Path(__file__).resolve().parents[2] / "processed_data"
OUT = Path(__file__).resolve().parent


def read(path):
    with rasterio.open(path) as s:
        a = s.read(1).astype(float)
        nd = s.nodata
    if nd is not None:
        a[a == nd] = np.nan
    return a


lst = read(PROC / "MODIS" / "MODIS_Day_20200711_1km.tif")
pop = read(PROC / "GHSL_Population" / "GHSL_Population_2020_1km.tif")
built = read(PROC / "WorldCover" / "WorldCover_Built_Up_Fraction_2020_1km.tif")
uc = read(PROC / "UCDB" / "UCDB_Urban_Centre_ID_2025_1km.tif")
em = read(PROC / "Boundary" / "UAE_Emirate_ID_1km.tif")
inside = np.isfinite(em) & (em > 0)
rows, cols = np.where(inside)
r0, r1, c0, c1 = rows.min(), rows.max() + 1, cols.min(), cols.max() + 1
crop = lambda a: np.where(inside, a, np.nan)[r0:r1, c0:c1]

fig, axes = plt.subplots(2, 2, figsize=(6.5, 5.4))
panels = [
    (crop(lst), "MODIS LST, 8-day composite from 11 Jul 2020 (°C)", dict(cmap="inferno", vmin=35, vmax=65)),
    (crop(np.where(pop > 0, pop, np.nan)), "GHSL population 2020 (people per 1 km cell)",
     dict(cmap="viridis", norm=LogNorm(vmin=1, vmax=30000))),
    (crop(built), "WorldCover 2020 built-up fraction (0–1)", dict(cmap="Greys", vmin=0, vmax=1)),
    (crop(np.where(uc > 0, uc, np.nan)), "UCDB urban centres (coloured) on emirates (grey)", dict(cmap="tab20")),
]
for ax, (a, title, kw) in zip(axes.flat, panels):
    if "UCDB" in title:
        ax.imshow(crop(np.where(em > 0, em, np.nan)), cmap="Greys", vmin=-6, vmax=12, interpolation="nearest")
    im = ax.imshow(a, interpolation="nearest", **kw)
    ax.set_title(title, fontsize=7.5)
    ax.set_xticks([]); ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    if "UCDB" not in title:
        cb = fig.colorbar(im, ax=ax, fraction=0.035, pad=0.02)
        cb.ax.tick_params(labelsize=6)
fig.tight_layout()
fig.savefig(OUT / "data_snapshots.png", dpi=250)
print("data_snapshots.png written")
