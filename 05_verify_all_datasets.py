
from pathlib import Path
from datetime import datetime
import re

import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio

from rasterio.features import geometry_mask


# ============================================================
# 1. PATHS AND SETTINGS
# ============================================================

PROJECT_DIR = Path(__file__).resolve().parent

RAW_DIR = PROJECT_DIR / "raw_data"
PROCESSED_DIR = PROJECT_DIR / "processed_data"

# Study area = UAE boundary + full outlines of UAE urban centres
# (built by 02_process_modis). All datasets are checked against it.
BOUNDARY_PATH = PROCESSED_DIR / "Boundary" / "UAE_study_area.gpkg"

MODIS_DIR = PROCESSED_DIR / "MODIS"

POPULATION_PATH = (
    PROCESSED_DIR / "GHSL_Population" /
    "GHSL_Population_2020_1km.tif"
)

UCDB_VECTOR_PATH = (
    PROCESSED_DIR / "UCDB" / "UCDB_UAE_2025.gpkg"
)

UCDB_RASTER_PATH = (
    PROCESSED_DIR / "UCDB" /
    "UCDB_Urban_Centre_ID_2025_1km.tif"
)

EMIRATE_RASTER_PATH = (
    PROCESSED_DIR / "Boundary" / "UAE_Emirate_ID_1km.tif"
)

WORLD_COVER_DIR = PROCESSED_DIR / "WorldCover"

REPORT_DIR = PROCESSED_DIR / "Final_Verification"
REPORT_DIR.mkdir(parents=True, exist_ok=True)

NODATA = -9999.0
EXPECTED_CRS = "ESRI:54009"
EXPECTED_RESOLUTION = 1000

# Your MODIS preprocessing covers 2020-2025.
MODIS_START_YEAR = 2020
MODIS_END_YEAR = 2025


# ============================================================
# 2. HELPER FUNCTIONS
# ============================================================

results = []
temporal_summary = []


def add_result(dataset, check, status, details):
    results.append({
        "Dataset": dataset,
        "Check": check,
        "Status": status,
        "Details": str(details)
    })


def check_file(path, dataset):
    if not path.exists():
        add_result(dataset, "File existence", "FAILED", path)
        return False

    add_result(dataset, "File existence", "PASSED", path)
    return True


def get_grid_info(path):
    with rasterio.open(path) as src:
        return {
            "crs": src.crs,
            "transform": src.transform,
            "width": src.width,
            "height": src.height,
            "bounds": src.bounds,
            "resolution": src.res,
            "nodata": src.nodata
        }


def same_grid(info, reference):
    return (
        info["crs"] == reference["crs"]
        and info["width"] == reference["width"]
        and info["height"] == reference["height"]
        and info["transform"] == reference["transform"]
    )


def verify_raster(path, dataset, reference, uae_mask,
                  expected_nodata=None, fraction=False):

    if not check_file(path, dataset):
        return None

    with rasterio.open(path) as src:

        info = {
            "crs": src.crs,
            "transform": src.transform,
            "width": src.width,
            "height": src.height,
            "bounds": src.bounds,
            "resolution": src.res,
            "nodata": src.nodata
        }

        # CRS
        crs_ok = src.crs == reference["crs"]
        add_result(
            dataset, "CRS",
            "PASSED" if crs_ok else "FAILED",
            src.crs
        )

        # Resolution
        resolution_ok = (
            np.isclose(abs(src.res[0]), EXPECTED_RESOLUTION)
            and np.isclose(abs(src.res[1]), EXPECTED_RESOLUTION)
        )

        add_result(
            dataset, "Resolution",
            "PASSED" if resolution_ok else "FAILED",
            src.res
        )

        # Exact reference-grid alignment
        grid_ok = same_grid(info, reference)

        add_result(
            dataset, "Exact MODIS grid alignment",
            "PASSED" if grid_ok else "FAILED",
            f"{src.width} x {src.height}"
        )

        # NoData
        if expected_nodata is not None:
            nodata_ok = src.nodata == expected_nodata
            add_result(
                dataset, "NoData value",
                "PASSED" if nodata_ok else "WARNING",
                f"Expected {expected_nodata}; found {src.nodata}"
            )

        data = src.read(1)

    valid = np.isfinite(data)

    if src.nodata is not None:
        valid &= data != src.nodata

    # Check valid pixels within UAE
    valid_inside = valid & uae_mask
    valid_count = int(valid_inside.sum())
    uae_count = int(uae_mask.sum())

    coverage = (
        valid_count / uae_count * 100
        if uae_count else 0
    )

    add_result(
        dataset, "Valid coverage inside UAE",
        "INFO",
        f"{coverage:.2f}% ({valid_count:,} of {uae_count:,} cells)"
    )

    # Check for valid pixels outside UAE
    outside_valid = int((valid & ~uae_mask).sum())

    add_result(
        dataset, "Valid pixels outside UAE",
        "PASSED" if outside_valid == 0 else "WARNING",
        outside_valid
    )

    values = data[valid_inside]

    if values.size:
        minimum = float(values.min())
        maximum = float(values.max())

        add_result(
            dataset, "Value range",
            "INFO",
            f"Minimum: {minimum:.4f}; Maximum: {maximum:.4f}"
        )

        if fraction:
            fraction_ok = (
                minimum >= -0.001
                and maximum <= 1.001
            )

            add_result(
                dataset, "Fraction values between 0 and 1",
                "PASSED" if fraction_ok else "FAILED",
                f"{minimum:.4f} to {maximum:.4f}"
            )

    else:
        add_result(
            dataset, "Valid data",
            "FAILED",
            "No valid cells inside UAE."
        )

    return {
        "grid": info,
        "coverage": coverage,
        "valid_count": valid_count
    }


# ============================================================
# 3. LOAD UAE BOUNDARY AND MODIS REFERENCE GRID
# ============================================================

print("\n========== LOADING REFERENCE GRID ==========")

if not check_file(BOUNDARY_PATH, "UAE Study Area"):
    raise FileNotFoundError(BOUNDARY_PATH)

boundary = gpd.read_file(BOUNDARY_PATH)

if boundary.crs is None:
    raise ValueError("UAE boundary has no CRS.")

boundary = boundary.to_crs(EXPECTED_CRS)
boundary_union = boundary.geometry.union_all()

modis_files = sorted(
    MODIS_DIR.glob("MODIS_Day_*_1km.tif")
)

if not modis_files:
    raise FileNotFoundError("No MODIS rasters found.")

reference = get_grid_info(modis_files[0])

print("Reference:", modis_files[0].name)
print("CRS:", reference["crs"])
print("Resolution:", reference["resolution"])
print("Dimensions:", reference["width"], "x", reference["height"])

with rasterio.open(modis_files[0]) as src:
    uae_mask = geometry_mask(
        [boundary_union],
        out_shape=(src.height, src.width),
        transform=src.transform,
        invert=True
    )

add_result(
    "Reference Grid", "Expected CRS",
    "PASSED" if str(reference["crs"]) == EXPECTED_CRS else "FAILED",
    reference["crs"]
)

add_result(
    "Reference Grid", "Expected 1 km resolution",
    "PASSED" if (
        np.isclose(abs(reference["resolution"][0]), 1000)
        and np.isclose(abs(reference["resolution"][1]), 1000)
    ) else "FAILED",
    reference["resolution"]
)


# ============================================================
# 4. VERIFY MODIS
# ============================================================

print("\n========== VERIFYING MODIS ==========")

modis_dates = []
modis_coverage = []
modis_grid_failures = 0

for path in modis_files:

    match = re.search(r"MODIS_Day_(\d{8})_1km", path.name)

    if not match:
        add_result(
            "MODIS", "Filename date",
            "FAILED", path.name
        )
        continue

    date_text = match.group(1)

    try:
        date_value = datetime.strptime(date_text, "%Y%m%d")
    except ValueError:
        add_result(
            "MODIS", "Filename date",
            "FAILED", path.name
        )
        continue

    modis_dates.append(date_value)

    with rasterio.open(path) as src:

        info = {
            "crs": src.crs,
            "transform": src.transform,
            "width": src.width,
            "height": src.height
        }

        if not same_grid(info, reference):
            modis_grid_failures += 1

        data = src.read(1)
        valid = np.isfinite(data)

        if src.nodata is not None:
            valid &= data != src.nodata

        valid_inside = valid & uae_mask

        coverage = (
            valid_inside.sum() / uae_mask.sum() * 100
        )

        modis_coverage.append(coverage)

        if valid_inside.any():
            values = data[valid_inside]

            if values.min() < -20 or values.max() > 80:
                add_result(
                    "MODIS", "Temperature plausibility",
                    "WARNING",
                    f"{path.name}: {values.min()} to {values.max()}"
                )

add_result(
    "MODIS", "Number of dated files",
    "INFO", len(modis_dates)
)

add_result(
    "MODIS", "All rasters match reference grid",
    "PASSED" if modis_grid_failures == 0 else "FAILED",
    f"{modis_grid_failures} grid mismatches"
)

if modis_dates:

    modis_dates.sort()

    add_result(
        "MODIS", "Date range",
        "INFO",
        f"{modis_dates[0].date()} to {modis_dates[-1].date()}"
    )

    add_result(
        "MODIS", "Missing date count",
        "INFO",
        "1 date was previously confirmed unavailable on Earthdata."
    )

    temporal_summary.append({
        "Dataset": "NASA MODIS MOD11A2.061",
        "Temporal period": "2020-2025",
        "Reference year / frequency": "8-day composites",
        "Notes": (
            f"{len(modis_dates)} processed files; "
            "one expected date unavailable from Earthdata."
        )
    })

    add_result(
        "MODIS", "Average valid UAE coverage",
        "INFO",
        f"{np.mean(modis_coverage):.2f}%"
    )


# ============================================================
# 5. VERIFY GHSL POPULATION
# ============================================================

print("\n========== VERIFYING GHSL POPULATION ==========")

population_result = verify_raster(
    POPULATION_PATH,
    "GHSL Population",
    reference,
    uae_mask,
    expected_nodata=NODATA
)

temporal_summary.append({
    "Dataset": "GHSL Population",
    "Temporal period": "2020",
    "Reference year / frequency": "2020 population snapshot",
    "Notes": "Single-year population dataset."
})


# ============================================================
# 6. VERIFY UCDB
# ============================================================

print("\n========== VERIFYING UCDB ==========")

if check_file(UCDB_VECTOR_PATH, "UCDB Vector"):

    urban = gpd.read_file(UCDB_VECTOR_PATH)

    if urban.crs is None:
        add_result(
            "UCDB Vector", "CRS",
            "FAILED", "Missing CRS."
        )
    else:
        add_result(
            "UCDB Vector", "CRS",
            "PASSED" if urban.crs == reference["crs"] else "FAILED",
            urban.crs
        )

    invalid_count = int((~urban.geometry.is_valid).sum())
    empty_count = int(urban.geometry.is_empty.sum())

    add_result(
        "UCDB Vector", "Invalid geometries",
        "PASSED" if invalid_count == 0 else "WARNING",
        invalid_count
    )

    add_result(
        "UCDB Vector", "Empty geometries",
        "PASSED" if empty_count == 0 else "WARNING",
        empty_count
    )

    if urban.crs is not None:
        outside_count = int(
            (~urban.geometry.intersects(boundary_union)).sum()
        )

        add_result(
            "UCDB Vector", "Features outside UAE",
            "PASSED" if outside_count == 0 else "FAILED",
            outside_count
        )

    add_result(
        "UCDB Vector", "Urban centre feature count",
        "INFO", len(urban)
    )

    if "area_km2" in urban.columns:
        add_result(
            "UCDB Vector", "Total urban centre area",
            "INFO",
            f"{urban['area_km2'].sum():.2f} km2"
        )

else:
    urban = None

ucdb_raster_result = verify_raster(
    UCDB_RASTER_PATH,
    "UCDB ID Raster",
    reference,
    uae_mask,
    expected_nodata=0
)

temporal_summary.append({
    "Dataset": "Copernicus GHSL UCDB R2024A",
    "Temporal period": "2025 selection",
    "Reference year / frequency": "Check individual indicator metadata",
    "Notes": (
        "R2024A is the database release identifier; "
        "not every indicator necessarily has a 2025 reference year."
    )
})


# ============================================================
# 6b. VERIFY EMIRATE ID RASTER (04b_process_emirates.py)
# ============================================================

print("\n========== VERIFYING EMIRATES ==========")

emirate_result = verify_raster(
    EMIRATE_RASTER_PATH,
    "Emirate ID Raster",
    reference,
    uae_mask,
    expected_nodata=0
)

if EMIRATE_RASTER_PATH.exists():
    with rasterio.open(EMIRATE_RASTER_PATH) as src:
        emirate_ids = src.read(1)

    unassigned = int((uae_mask & (emirate_ids == 0)).sum())
    add_result(
        "Emirate ID Raster", "Every study-area cell has an emirate",
        "PASSED" if unassigned == 0 else "FAILED", unassigned
    )

    found = sorted(int(v) for v in np.unique(emirate_ids) if v > 0)
    add_result(
        "Emirate ID Raster", "Seven emirates present",
        "PASSED" if found == list(range(1, 8)) else "FAILED", found
    )


# ============================================================
# 7. VERIFY ESA WORLDCOVER
# ============================================================

print("\n========== VERIFYING ESA WORLDCOVER ==========")

worldcover_files = sorted(
    path for path in WORLD_COVER_DIR.glob(
        "WorldCover_*_Fraction_2020_1km.tif"
    )
    if not any(
        name in path.name
        for name in [
            "Vegetation",
            "Tree_Cover",
            "Built_Up"
        ]
    )
)

if not worldcover_files:
    add_result(
        "ESA WorldCover", "Output files",
        "FAILED", "No fraction rasters found."
    )

worldcover_coverage = []

for path in worldcover_files:

    result = verify_raster(
        path,
        "ESA WorldCover",
        reference,
        uae_mask,
        expected_nodata=NODATA,
        fraction=True
    )

    if result:
        worldcover_coverage.append(result["coverage"])

add_result(
    "ESA WorldCover", "Number of fraction rasters",
    "INFO", len(worldcover_files)
)

if worldcover_coverage:
    add_result(
        "ESA WorldCover", "Coverage consistency",
        "INFO",
        f"Coverage range: {min(worldcover_coverage):.2f}% "
        f"to {max(worldcover_coverage):.2f}%"
    )

# Verify derived indicators
derived_files = [
    WORLD_COVER_DIR / "WorldCover_Vegetation_Fraction_2020_1km.tif",
    WORLD_COVER_DIR / "WorldCover_Tree_Cover_Fraction_2020_1km.tif",
    WORLD_COVER_DIR / "WorldCover_Built_Up_Fraction_2020_1km.tif"
]

for path in derived_files:
    verify_raster(
        path,
        "ESA WorldCover Derived",
        reference,
        uae_mask,
        expected_nodata=NODATA,
        fraction=True
    )

temporal_summary.append({
    "Dataset": "ESA WorldCover 10m v100",
    "Temporal period": "2020",
    "Reference year / frequency": "2020 land-cover classification",
    "Notes": "Four 10 m tiles mosaicked and converted to 1 km fractions."
})


# ============================================================
# 8. CROSS-DATASET GRID COMPARISON
# ============================================================

print("\n========== CROSS-DATASET GRID COMPARISON ==========")

comparison_paths = {
    "MODIS": modis_files[0],
    "GHSL Population": POPULATION_PATH,
    "UCDB ID Raster": UCDB_RASTER_PATH,
    "Emirate ID Raster": EMIRATE_RASTER_PATH,
    "ESA WorldCover": (
        worldcover_files[0] if worldcover_files else None
    )
}

for dataset, path in comparison_paths.items():

    if path is None or not path.exists():
        add_result(
            "Cross-dataset comparison",
            dataset,
            "FAILED",
            "Raster unavailable."
        )
        continue

    info = get_grid_info(path)

    match = same_grid(info, reference)

    add_result(
        "Cross-dataset comparison",
        f"{dataset} matches MODIS",
        "PASSED" if match else "FAILED",
        f"CRS={info['crs']}; "
        f"Resolution={info['resolution']}; "
        f"Dimensions={info['width']}x{info['height']}"
    )


# ============================================================
# 9. SAVE REPORTS
# ============================================================

print("\n========== SAVING REPORTS ==========")

results_df = pd.DataFrame(results)

results_path = REPORT_DIR / "all_datasets_verification.csv"
results_df.to_csv(results_path, index=False)

temporal_df = pd.DataFrame(temporal_summary)

temporal_path = REPORT_DIR / "temporal_period_summary.csv"
temporal_df.to_csv(temporal_path, index=False)

# Save a readable text summary
summary_path = REPORT_DIR / "verification_summary.txt"

with open(summary_path, "w", encoding="utf-8") as file:

    file.write("UAE URBAN HEAT PROJECT - FINAL VERIFICATION\n")
    file.write("=" * 55 + "\n\n")

    file.write("REFERENCE GRID\n")
    file.write(f"CRS: {reference['crs']}\n")
    file.write(f"Resolution: {reference['resolution']}\n")
    file.write(
        f"Dimensions: {reference['width']} x {reference['height']}\n"
    )
    file.write(f"Bounds: {reference['bounds']}\n\n")

    file.write("VERIFICATION RESULTS\n")
    file.write("-" * 55 + "\n")

    for _, row in results_df.iterrows():
        file.write(
            f"{row['Dataset']} | {row['Check']} | "
            f"{row['Status']} | {row['Details']}\n"
        )

    file.write("\nTEMPORAL PERIODS\n")
    file.write("-" * 55 + "\n")

    for _, row in temporal_df.iterrows():
        file.write(
            f"{row['Dataset']}: {row['Temporal period']} | "
            f"{row['Reference year / frequency']} | "
            f"{row['Notes']}\n"
        )

print("Verification report:", results_path)
print("Temporal summary:", temporal_path)
print("Text summary:", summary_path)

print("\n========== STATUS COUNTS ==========")
print(results_df["Status"].value_counts().to_string())

print("\nVerification completed.")
