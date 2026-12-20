# ============================================================
# 04b. EMIRATE BOUNDARIES (ADM1) ON THE 1 KM REFERENCE GRID
# ============================================================
# Downloads the UAE emirate boundaries (geoBoundaries gbOpen,
# ARE ADM1), and assigns every study-area cell to one emirate.
#
# The ADM1 coastline is as coarse as the ADM0 one, so cells of
# the study area that fall outside every emirate polygon (the
# coastal urban land added back in 02_process_modis) are given
# the NEAREST emirate. Every study-area cell therefore gets
# exactly one emirate, and the emirate split covers the same
# extent as all other datasets.
#
# Run after 02_process_modis (needs the MODIS reference grid and
# processed_data/Boundary/UAE_study_area.gpkg).
# ============================================================

from pathlib import Path

import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
import requests
from rasterio.features import rasterize, geometry_mask
from scipy import ndimage

PROJECT_DIR = Path(__file__).resolve().parent
RAW_BOUNDARY_DIR = PROJECT_DIR / "raw_data" / "Boundary"
OUT_DIR = PROJECT_DIR / "processed_data" / "Boundary"
MODIS_DIR = PROJECT_DIR / "processed_data" / "MODIS"

ADM1_FILE = RAW_BOUNDARY_DIR / "UAE_emirates_ADM1.gpkg"
STUDY_AREA_FILE = OUT_DIR / "UAE_study_area.gpkg"
EMIRATE_RASTER = OUT_DIR / "UAE_Emirate_ID_1km.tif"
EMIRATE_CSV = OUT_DIR / "UAE_emirates.csv"

TARGET_CRS = "ESRI:54009"

OUT_DIR.mkdir(parents=True, exist_ok=True)

# ------------------------------------------------------------
# 1. Download emirate boundaries (once)
# ------------------------------------------------------------
if not ADM1_FILE.exists():
    print("Downloading UAE emirate boundaries (ADM1)...")
    meta = requests.get(
        "https://www.geoboundaries.org/api/current/gbOpen/ARE/ADM1/",
        timeout=60
    )
    meta.raise_for_status()
    emirates = gpd.read_file(meta.json()["gjDownloadURL"])
    emirates.to_file(ADM1_FILE, driver="GPKG")
else:
    print("Using existing emirate boundaries.")

emirates = gpd.read_file(ADM1_FILE).to_crs(TARGET_CRS)
emirates.geometry = emirates.geometry.apply(
    lambda g: g if g.is_valid else g.buffer(0)
)
emirates = emirates.dissolve(by="shapeName", as_index=False)
emirates = emirates.sort_values("shapeName").reset_index(drop=True)
emirates["emirate_id"] = np.arange(1, len(emirates) + 1)

print("Emirates:", len(emirates), list(emirates["shapeName"]))
if len(emirates) != 7:
    raise ValueError("Expected 7 emirates in the ADM1 boundary file.")

# ------------------------------------------------------------
# 2. Reference grid and study-area mask
# ------------------------------------------------------------
modis_files = sorted(MODIS_DIR.glob("MODIS_Day_*_1km.tif"))
if not modis_files:
    raise FileNotFoundError("Run 02_process_modis first.")

with rasterio.open(modis_files[0]) as ref:
    transform, shape, profile = ref.transform, (ref.height, ref.width), ref.profile

study = gpd.read_file(STUDY_AREA_FILE).to_crs(TARGET_CRS)
study_mask = geometry_mask(
    [study.geometry.union_all()], out_shape=shape,
    transform=transform, invert=True
)

# ------------------------------------------------------------
# 3. Rasterize emirates; fill uncovered study cells by nearest
# ------------------------------------------------------------
emirate_id = rasterize(
    zip(emirates.geometry, emirates["emirate_id"]),
    out_shape=shape, transform=transform, fill=0,
    dtype="int32", all_touched=False
)

gap = study_mask & (emirate_id == 0)
print("Study-area cells outside every emirate polygon:", int(gap.sum()))

# index of the nearest assigned cell for every cell
_, (iy, ix) = ndimage.distance_transform_edt(
    emirate_id == 0, return_indices=True
)
filled = emirate_id[iy, ix]
emirate_id = np.where(study_mask, np.where(emirate_id > 0, emirate_id, filled), 0)

if (study_mask & (emirate_id == 0)).any():
    raise ValueError("Some study-area cells have no emirate.")

profile.update(dtype="int32", nodata=0, count=1, compress="lzw")
with rasterio.open(EMIRATE_RASTER, "w", **profile) as dst:
    dst.write(emirate_id.astype("int32"), 1)

# ------------------------------------------------------------
# 4. Attribute table
# ------------------------------------------------------------
cells = np.bincount(emirate_id.ravel(), minlength=8)
table = pd.DataFrame({
    "emirate_id": emirates["emirate_id"],
    "emirate_name": emirates["shapeName"],
    "shape_iso": emirates.get("shapeISO", pd.Series([""] * len(emirates))),
    "polygon_area_km2": (emirates.geometry.area / 1e6).round(2),
    "grid_cells": [int(cells[i]) for i in emirates["emirate_id"]],
})
table.to_csv(EMIRATE_CSV, index=False)

print(table.to_string(index=False))
print("Saved:", EMIRATE_RASTER.name, "and", EMIRATE_CSV.name)
