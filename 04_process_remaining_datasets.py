
from pathlib import Path

import subprocess
import math

from rasterio.windows import Window, from_bounds
from rasterio.warp import transform_bounds

import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio

from rasterio.merge import merge
from rasterio.mask import mask
from rasterio.warp import reproject, Resampling
from rasterio.features import geometry_mask, rasterize


# ============================================================
# 1. PATHS
# ============================================================

PROJECT_DIR = Path(__file__).resolve().parent

RAW_DIR = PROJECT_DIR / "raw_data"
PROCESSED_DIR = PROJECT_DIR / "processed_data"

# Study area = UAE boundary + full outlines of UAE urban centres
# (built by 02_process_modis). All datasets use this one mask.
BOUNDARY_PATH = PROCESSED_DIR / "Boundary" / "UAE_study_area.gpkg"

MODIS_DIR = PROCESSED_DIR / "MODIS"

# Raw input files
POPULATION_PATH = RAW_DIR / "GHSL_Population" / "GHS_POP_E2020_GLOBE_R2023A_4326_3ss_V1_0_R7_C24.tif"
UCDB_PATH = RAW_DIR / "UCDB" / "GHS_UCDB_REGION_NORTHERN_AFRICA_AND_WESTERN_ASIA_R2024A.gpkg"
WC_MAP_DIR = (
    RAW_DIR / "WorldCover" / "WORLDCOVER" /
    "ESA_WORLDCOVER_10M_2020_V100" / "MAP"
)

WORLD_COVER_TILES = [
    WC_MAP_DIR / f"ESA_WorldCover_10m_2020_v100_{tile}_Map" /
    f"ESA_WorldCover_10m_2020_v100_{tile}_Map.tif"
    for tile in ["N21E051", "N21E054", "N24E051", "N24E054"]
]

# Output folders
POP_OUTPUT = PROCESSED_DIR / "GHSL_Population"
UCDB_OUTPUT = PROCESSED_DIR / "UCDB"
WC_OUTPUT = PROCESSED_DIR / "WorldCover"

for folder in [POP_OUTPUT, UCDB_OUTPUT, WC_OUTPUT]:
    folder.mkdir(parents=True, exist_ok=True)

NODATA = -9999.0


# ============================================================
# 2. LOAD UAE BOUNDARY AND MODIS REFERENCE GRID
# ============================================================

print("\nLoading UAE boundary...")

boundary = gpd.read_file(BOUNDARY_PATH)

if boundary.empty:
    raise ValueError("UAE boundary file is empty.")

if boundary.crs is None:
    raise ValueError("UAE boundary has no CRS.")

boundary = boundary.to_crs("ESRI:54009")
boundary_union = boundary.geometry.unary_union

# Use the first verified MODIS raster as the reference grid
modis_files = sorted(MODIS_DIR.glob("MODIS_Day_*_1km.tif"))

if not modis_files:
    raise FileNotFoundError("No processed MODIS rasters found.")

with rasterio.open(modis_files[0]) as src:
    TEMPLATE_CRS = src.crs
    TEMPLATE_TRANSFORM = src.transform
    TEMPLATE_WIDTH = src.width
    TEMPLATE_HEIGHT = src.height
    TEMPLATE_PROFILE = src.profile.copy()

print("Reference raster:", modis_files[0].name)
print("CRS:", TEMPLATE_CRS)
print("Dimensions:", TEMPLATE_WIDTH, "x", TEMPLATE_HEIGHT)
print("Pixel size:", src.res)

if TEMPLATE_CRS != rasterio.crs.CRS.from_string("ESRI:54009"):
    raise ValueError("MODIS reference raster is not in ESRI:54009.")

if not np.isclose(abs(TEMPLATE_TRANSFORM.a), 1000):
    raise ValueError("MODIS reference raster is not 1 km resolution.")

# UAE mask: True inside the UAE
UAE_MASK = geometry_mask(
    [boundary_union],
    out_shape=(TEMPLATE_HEIGHT, TEMPLATE_WIDTH),
    transform=TEMPLATE_TRANSFORM,
    invert=True
)

# Common output profile
def output_profile(dtype, nodata):
    profile = TEMPLATE_PROFILE.copy()
    profile.update(
        driver="GTiff",
        width=TEMPLATE_WIDTH,
        height=TEMPLATE_HEIGHT,
        crs=TEMPLATE_CRS,
        transform=TEMPLATE_TRANSFORM,
        dtype=dtype,
        nodata=nodata,
        compress="lzw"
    )
    return profile


def save_raster(path, array, dtype, nodata):
    profile = output_profile(dtype, nodata)

    with rasterio.open(path, "w", **profile) as dst:
        dst.write(array.astype(dtype), 1)

    print("Saved:", path.name)


# ============================================================
# 3. GHSL POPULATION 2020
# ============================================================

print("\n========== GHSL POPULATION ==========")

if not POPULATION_PATH.exists():
    raise FileNotFoundError(f"Population file not found: {POPULATION_PATH}")

with rasterio.open(POPULATION_PATH) as src:

    if src.crs is None:
        raise ValueError("Population raster has no CRS.")

    # Transform UAE boundary into the source raster CRS
    boundary_source = boundary.to_crs(src.crs)

    # Clip source raster to UAE boundary
    clipped, clipped_transform = mask(
        src,
        boundary_source.geometry,
        crop=True,
        filled=False
    )

    population = clipped[0]

    # Preserve source NoData and masked pixels
    population_data = np.ma.filled(
        population.astype(np.float32),
        NODATA
    )

    source_nodata = NODATA

    # Reproject and aggregate population counts to the
    # exact MODIS reference grid using SUM
    population_1km = np.full(
        (TEMPLATE_HEIGHT, TEMPLATE_WIDTH),
        NODATA,
        dtype=np.float32
    )

    reproject(
        source=population_data,
        destination=population_1km,
        src_transform=clipped_transform,
        src_crs=src.crs,
        src_nodata=source_nodata,
        dst_transform=TEMPLATE_TRANSFORM,
        dst_crs=TEMPLATE_CRS,
        dst_nodata=NODATA,
        # SUM adds every ~90 m source pixel into its 1 km cell.
        # (NEAREST kept only one source pixel per cell and
        # undercounted the UAE population roughly 100-fold.)
        resampling=Resampling.sum
    )

# Apply UAE boundary
population_1km[~UAE_MASK] = NODATA

save_raster(
    POP_OUTPUT / "GHSL_Population_2020_1km.tif",
    population_1km,
    "float32",
    NODATA
)

valid_population = population_1km[population_1km != NODATA]

print("Valid population cells:", len(valid_population))
print("Total population in raster:", float(valid_population.sum()))
print("Maximum cell population:", float(valid_population.max()))

# Sanity check: GHSL 2020 puts the UAE population in the millions
if valid_population.sum() < 1_000_000:
    raise ValueError(
        "UAE population total is implausibly low; "
        "check the population resampling method."
    )


# ============================================================
# 4. GHSL URBAN CENTRE DATABASE (UCDB R2024A)
# ============================================================

print("\n========== UCDB ==========")

if not UCDB_PATH.exists():
    raise FileNotFoundError(f"UCDB file not found: {UCDB_PATH}")

urban = gpd.read_file(UCDB_PATH)

if urban.empty:
    raise ValueError("UCDB dataset is empty.")

if urban.crs is None:
    raise ValueError("UCDB dataset has no CRS.")

print("Original UCDB features:", len(urban))
print("Original geometry types:", urban.geom_type.value_counts().to_dict())

# Reproject to Mollweide
urban = urban.to_crs(TEMPLATE_CRS)

# Repair invalid geometries
urban.geometry = urban.geometry.apply(
    lambda geom: geom.buffer(0) if geom is not None and not geom.is_valid else geom
)

# Keep features intersecting the UAE and clip them
urban = urban[urban.geometry.notna()].copy()
urban = urban[urban.intersects(boundary_union)].copy()

urban.geometry = urban.geometry.intersection(boundary_union)

urban = urban[
    urban.geometry.notna()
    & ~urban.geometry.is_empty
].copy()

# Keep polygon geometries only
urban = urban[
    urban.geom_type.isin(["Polygon", "MultiPolygon"])
].copy()

if urban.empty:
    raise ValueError(
        "No UCDB polygon features intersect the UAE boundary."
    )

# Create a project-specific sequential ID
urban = urban.reset_index(drop=True)
urban["urban_id"] = np.arange(1, len(urban) + 1)

# Calculate area in square kilometres
urban["area_km2"] = urban.geometry.area / 1_000_000

# Save clipped vector dataset
urban.to_file(
    UCDB_OUTPUT / "UCDB_UAE_2025.gpkg",
    driver="GPKG"
)

# Save attribute table
urban.drop(columns="geometry").to_csv(
    UCDB_OUTPUT / "UCDB_UAE_2025.csv",
    index=False
)

# Rasterize urban centre IDs using the MODIS grid
urban_shapes = [
    (geom, int(urban_id))
    for geom, urban_id in zip(urban.geometry, urban["urban_id"])
]

urban_id_raster = rasterize(
    shapes=urban_shapes,
    out_shape=(TEMPLATE_HEIGHT, TEMPLATE_WIDTH),
    transform=TEMPLATE_TRANSFORM,
    fill=0,
    dtype="int32",
    all_touched=False
)

# Outside UAE = NoData (0 is reserved for cells without an urban centre)
urban_id_raster[~UAE_MASK] = 0

save_raster(
    UCDB_OUTPUT / "UCDB_Urban_Centre_ID_2025_1km.tif",
    urban_id_raster,
    "int32",
    0
)

print("Urban centres intersecting UAE:", len(urban))
print("Total urban centre area (km2):", round(urban["area_km2"].sum(), 2))


# ============================================================
# 5. ESA WORLDCOVER 2020 - MEMORY-EFFICIENT PROCESSING
# ============================================================

print("\n========== ESA WORLDCOVER ==========")

# Check that all four tiles exist
for tile in WORLD_COVER_TILES:
    if not tile.exists():
        raise FileNotFoundError(f"WorldCover tile not found: {tile}")

print("WorldCover tiles found:", len(WORLD_COVER_TILES))

# ------------------------------------------------------------
# Create a Virtual Raster (VRT)
# ------------------------------------------------------------

# A VRT combines the tiles virtually without loading them
# into memory or creating a large physical mosaic.

VRT_PATH = WC_OUTPUT / "WorldCover_2020_mosaic.vrt"

command = [
    "gdalbuildvrt",
    "-overwrite",
    str(VRT_PATH),
    *[str(tile) for tile in WORLD_COVER_TILES]
]

try:
    subprocess.run(
        command,
        check=True,
        capture_output=True,
        text=True
    )
except FileNotFoundError:
    raise RuntimeError(
        "gdalbuildvrt was not found. "
        "Activate your uae_heat environment and install GDAL "
        "using: conda install -c conda-forge gdal"
    )
except subprocess.CalledProcessError as error:
    raise RuntimeError(
        f"Could not create WorldCover VRT:\n{error.stderr}"
    )

print("Virtual mosaic created:", VRT_PATH.name)

# ------------------------------------------------------------
# Land-cover class codes
# ------------------------------------------------------------

LAND_COVER_CLASSES = {
    10: "Tree_Cover",
    20: "Shrubland",
    30: "Grassland",
    40: "Cropland",
    50: "Built_Up",
    60: "Bare_Sparse_Vegetation",
    70: "Snow_Ice",
    80: "Water",
    90: "Herbaceous_Wetland",
    95: "Mangroves",
    100: "Moss_Lichen"
}

fractions = {}

# Process small destination blocks to limit RAM usage.
# Each block is 64 x 64 cells at 1 km resolution.
BLOCK_SIZE = 64

with rasterio.open(VRT_PATH) as wc_src:

    source_crs = wc_src.crs

    if source_crs is None:
        raise ValueError("WorldCover VRT has no CRS.")

    print("Source CRS:", source_crs)
    print("Source dimensions:", wc_src.width, "x", wc_src.height)
    print("Source resolution:", wc_src.res)

    # --------------------------------------------------------
    # Process each land-cover class
    # --------------------------------------------------------

    for class_code, class_name in LAND_COVER_CLASSES.items():

        print("\nProcessing:", class_name)

        destination = np.full(
            (TEMPLATE_HEIGHT, TEMPLATE_WIDTH),
            np.nan,
            dtype=np.float32
        )

        for row_off in range(0, TEMPLATE_HEIGHT, BLOCK_SIZE):

            for col_off in range(0, TEMPLATE_WIDTH, BLOCK_SIZE):

                block_height = min(
                    BLOCK_SIZE,
                    TEMPLATE_HEIGHT - row_off
                )

                block_width = min(
                    BLOCK_SIZE,
                    TEMPLATE_WIDTH - col_off
                )

                dst_window = Window(
                    col_off,
                    row_off,
                    block_width,
                    block_height
                )

                # Bounds of the current MODIS grid block
                dst_bounds = rasterio.windows.bounds(
                    dst_window,
                    TEMPLATE_TRANSFORM
                )

                # Transform bounds to WorldCover CRS
                src_bounds = transform_bounds(
                    TEMPLATE_CRS,
                    source_crs,
                    *dst_bounds,
                    densify_pts=21
                )

                # Find corresponding WorldCover source window
                floating_window = from_bounds(
                    *src_bounds,
                    transform=wc_src.transform
                )

                # Add a small buffer around the source window
                c0 = max(
                    0,
                    math.floor(floating_window.col_off) - 2
                )

                r0 = max(
                    0,
                    math.floor(floating_window.row_off) - 2
                )

                c1 = min(
                    wc_src.width,
                    math.ceil(
                        floating_window.col_off +
                        floating_window.width
                    ) + 2
                )

                r1 = min(
                    wc_src.height,
                    math.ceil(
                        floating_window.row_off +
                        floating_window.height
                    ) + 2
                )

                # Skip blocks outside the source raster
                if c1 <= c0 or r1 <= r0:
                    continue

                src_window = Window(
                    c0,
                    r0,
                    c1 - c0,
                    r1 - r0
                )

                # Read only this small source section
                wc_block = wc_src.read(
                    1,
                    window=src_window,
                    masked=True
                )

                wc_values = wc_block.data

                valid = ~np.ma.getmaskarray(wc_block)

                # WorldCover class 0 is not a valid land-cover class
                valid &= wc_values != 0

                if not np.any(valid):
                    continue

                # Create binary indicator for this class
                source_indicator = np.where(
                    valid,
                    (wc_values == class_code).astype(np.float32),
                    np.nan
                ).astype(np.float32)

                # Reproject only the current destination block
                destination_block = np.full(
                    (block_height, block_width),
                    np.nan,
                    dtype=np.float32
                )

                reproject(
                    source=source_indicator,
                    destination=destination_block,
                    src_transform=wc_src.window_transform(src_window),
                    src_crs=source_crs,
                    src_nodata=np.nan,
                    dst_transform=rasterio.windows.transform(
                        dst_window,
                        TEMPLATE_TRANSFORM
                    ),
                    dst_crs=TEMPLATE_CRS,
                    dst_nodata=np.nan,
                    resampling=Resampling.average
                )

                # Insert block into the final destination array
                destination[
                    row_off:row_off + block_height,
                    col_off:col_off + block_width
                ] = destination_block

        # Apply UAE boundary
        destination[~UAE_MASK] = np.nan

        fractions[class_code] = destination

        # Replace NaN with NoData for saving
        output_array = np.where(
            np.isfinite(destination),
            destination,
            NODATA
        )

        save_raster(
            WC_OUTPUT / f"WorldCover_{class_name}_Fraction_2020_1km.tif",
            output_array,
            "float32",
            NODATA
        )

        print("Completed:", class_name)

print("\nAll WorldCover class fractions processed.")
  

# ============================================================
# 6. DERIVED LAND-COVER INDICATORS
# ============================================================

print("\n========== DERIVED LAND-COVER INDICATORS ==========")

# Vegetation = tree cover + shrubland + grassland + mangroves
vegetation_classes = [10, 20, 30, 95]

vegetation = np.sum(
    [fractions[c] for c in vegetation_classes],
    axis=0
)

# Tree cover
tree_cover = fractions[10].copy()

# Built-up area
built_up = fractions[50].copy()

derived_layers = {
    "WorldCover_Vegetation_Fraction_2020_1km.tif": vegetation,
    "WorldCover_Tree_Cover_Fraction_2020_1km.tif": tree_cover,
    "WorldCover_Built_Up_Fraction_2020_1km.tif": built_up
}

for filename, array in derived_layers.items():

    array = array.copy()
    array[~UAE_MASK] = np.nan

    output_array = np.where(
        np.isfinite(array),
        array,
        NODATA
    )

    save_raster(
        WC_OUTPUT / filename,
        output_array,
        "float32",
        NODATA
    )


# ============================================================
# 7. SUMMARY
# ============================================================

print("\n========== PREPROCESSING COMPLETED ==========")

print("\nPopulation output:")
print(POP_OUTPUT)

print("\nUCDB output:")
print(UCDB_OUTPUT)

print("\nWorldCover output:")
print(WC_OUTPUT)

print("\nAll raster outputs use:")
print("CRS:", TEMPLATE_CRS)
print("Resolution: 1000 x 1000 metres")
print("Dimensions:", TEMPLATE_WIDTH, "x", TEMPLATE_HEIGHT)
print("Exact MODIS reference transform:", TEMPLATE_TRANSFORM)

print("\nFinished.")
