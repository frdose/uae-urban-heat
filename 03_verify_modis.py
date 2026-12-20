
from pathlib import Path
from datetime import datetime, timedelta
import re
import numpy as np
import pandas as pd
import rasterio
from rasterio.crs import CRS

# PATHS
ROOT = Path(__file__).resolve().parent
MODIS_DIR = ROOT / "processed_data" / "MODIS"
OUTPUT_DIR = ROOT / "processed_data" / "MODIS_verification"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

START_YEAR = 2020
END_YEAR = 2025
EXPECTED_CRS = CRS.from_user_input("ESRI:54009")
EXPECTED_RESOLUTION = 1000
NODATA = -9999

# Find MODIS output files
files = sorted(MODIS_DIR.glob("MODIS_Day_*_1km.tif"))

if not files:
    raise FileNotFoundError(f"No MODIS files found in {MODIS_DIR}")

print(f"Found {len(files)} MODIS files")

records = []
reference = None
dates = set()

for file in files:
    match = re.search(r"MODIS_Day_(\d{8})_1km\.tif$", file.name)

    if not match:
        print("Unrecognized filename:", file.name)
        continue

    date = datetime.strptime(match.group(1), "%Y%m%d")

    if not START_YEAR <= date.year <= END_YEAR:
        continue

    dates.add(date)

    try:
        with rasterio.open(file) as src:
            array = src.read(1, masked=True)

            valid = array.compressed()

            if len(valid) == 0:
                raise ValueError("Raster contains no valid pixels")

            if reference is None:
                reference = {
                    "crs": src.crs,
                    "transform": src.transform,
                    "width": src.width,
                    "height": src.height,
                    "nodata": src.nodata
                }

            grid_match = (
                src.crs == reference["crs"]
                and src.transform == reference["transform"]
                and src.width == reference["width"]
                and src.height == reference["height"]
            )

            records.append({
                "date": date.strftime("%Y-%m-%d"),
                "filename": file.name,
                "crs": str(src.crs),
                "resolution_x": abs(src.res[0]),
                "resolution_y": abs(src.res[1]),
                "width": src.width,
                "height": src.height,
                "nodata": src.nodata,
                "valid_pixels": len(valid),
                "valid_percentage": round(
                    len(valid) / array.size * 100, 2
                ),
                "minimum_C": round(float(valid.min()), 2),
                "maximum_C": round(float(valid.max()), 2),
                "mean_C": round(float(valid.mean()), 2),
                "expected_crs": src.crs == EXPECTED_CRS,
                "expected_resolution": (
                    abs(src.res[0] - EXPECTED_RESOLUTION) < 1
                    and abs(src.res[1] - EXPECTED_RESOLUTION) < 1
                ),
                "same_grid": grid_match,
                "plausible_temperature": (
                    float(valid.min()) >= -20
                    and float(valid.max()) <= 80
                ),
                "status": "OK" if grid_match else "GRID MISMATCH"
            })

    except Exception as e:
        records.append({
            "date": date.strftime("%Y-%m-%d"),
            "filename": file.name,
            "status": f"ERROR: {e}"
        })

# Check expected 8-day composite dates
missing = []

for year in range(START_YEAR, END_YEAR + 1):
    start = datetime(year, 1, 1)
    end = datetime(year, 12, 31)

    expected = []
    current = start

    while current <= end:
        expected.append(current)
        current += timedelta(days=8)

    for expected_date in expected:
        if expected_date not in dates:
            missing.append(expected_date.strftime("%Y-%m-%d"))

# Save reports
report = pd.DataFrame(records)
report.to_csv(OUTPUT_DIR / "modis_verification_report.csv", index=False)

pd.DataFrame({
    "missing_expected_date": missing
}).to_csv(OUTPUT_DIR / "missing_modis_dates.csv", index=False)

# Summary
print("\n========== MODIS VERIFICATION ==========")
print("Files found:", len(files))
print("Valid dated files:", len(dates))
print("Missing expected dates:", len(missing))

if reference:
    print("CRS:", reference["crs"])
    print("Grid size:", reference["width"], "x", reference["height"])
    print("NoData:", reference["nodata"])

if not report.empty:
    print("CRS checks passed:", report["expected_crs"].eq(True).sum())
    print("Resolution checks passed:",
          report["expected_resolution"].eq(True).sum())
    print("Grid checks passed:", report["same_grid"].eq(True).sum())
    print("Temperature checks passed:",
          report["plausible_temperature"].eq(True).sum())

print("\nReports saved in:", OUTPUT_DIR)
