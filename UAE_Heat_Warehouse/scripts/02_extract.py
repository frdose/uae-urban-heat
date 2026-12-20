# ============================================================
# 02. EXTRACT
# Reads the verified 1 km rasters and attribute tables from
# processed_data (section 8.1) and stages them, restricted to
# the study-area cells, in staging/extract.npz + CSV copies.
# ============================================================
import re
import shutil
from pathlib import Path

import numpy as np
import rasterio

PROJECT = Path(__file__).resolve().parents[2]
PROC = PROJECT / "processed_data"
STAGE = Path(__file__).resolve().parents[1] / "staging"
STAGE.mkdir(exist_ok=True)
NODATA = -9999

WC_CLASSES = {10: "Tree_Cover", 20: "Shrubland", 30: "Grassland", 40: "Cropland",
              50: "Built_Up", 60: "Bare_Sparse_Vegetation", 70: "Snow_Ice",
              80: "Water", 90: "Herbaceous_Wetland", 95: "Mangroves",
              100: "Moss_Lichen"}


def read(path):
    with rasterio.open(path) as src:
        return src.read(1), src.transform, src.crs


# Study area = every cell with an emirate (04b assigns one to each study cell)
emirate, transform, crs = read(PROC / "Boundary" / "UAE_Emirate_ID_1km.tif")
rows, cols = np.nonzero(emirate > 0)
print("Study-area cells:", len(rows))

urban, *_ = read(PROC / "UCDB" / "UCDB_Urban_Centre_ID_2025_1km.tif")
pop, *_ = read(PROC / "GHSL_Population" / "GHSL_Population_2020_1km.tif")

fractions = []
for code, name in WC_CLASSES.items():
    a, *_ = read(PROC / "WorldCover" / f"WorldCover_{name}_Fraction_2020_1km.tif")
    fractions.append(a[rows, cols])
fractions = np.array(fractions, dtype=np.float32)

modis_files = sorted((PROC / "MODIS").glob("MODIS_Day_*_1km.tif"))
dates = [re.search(r"(\d{8})", f.name).group(1) for f in modis_files]
lst = np.empty((len(modis_files), len(rows)), dtype=np.float32)
for i, f in enumerate(modis_files):
    a, *_ = read(f)
    lst[i] = a[rows, cols]
print("MODIS composites:", len(modis_files), dates[0], "to", dates[-1])

np.savez_compressed(
    STAGE / "extract.npz",
    rows=rows, cols=cols,
    emirate=emirate[rows, cols], urban=urban[rows, cols],
    pop=pop[rows, cols], fractions=fractions,
    wc_codes=np.array(list(WC_CLASSES)),
    lst=lst, dates=np.array(dates),
    transform=np.array(transform)[:6], crs=np.array(str(crs)),
)
shutil.copy(PROC / "UCDB" / "UCDB_UAE_2025.csv", STAGE / "ucdb.csv")
shutil.copy(PROC / "Boundary" / "UAE_emirates.csv", STAGE / "emirates.csv")
print("Staged:", STAGE / "extract.npz")
