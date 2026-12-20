
import os
import re
import tempfile
from pathlib import Path
from datetime import datetime

import requests
import numpy as np
import geopandas as gpd
from pyproj import Transformer
from shapely.geometry import box
from osgeo import gdal

gdal.UseExceptions()

# ==========================================
# 1. CONFIGURATION
# ==========================================


PROJECT_DIR = Path(__file__).resolve().parent

BASE_DIR = PROJECT_DIR / "raw_data"
INPUT_DIR = BASE_DIR / "MODIS_HDF"
OUTPUT_DIR = PROJECT_DIR / "processed_data" / "MODIS"
BOUNDARY_DIR = BASE_DIR / "Boundary"

START_YEAR = 2020
END_YEAR = 2025

TARGET_CRS = "ESRI:54009"
RESOLUTION = 1000
NODATA = -9999

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
BOUNDARY_DIR.mkdir(parents=True, exist_ok=True)

BOUNDARY_FILE = BOUNDARY_DIR / "UAE_boundary.gpkg"

# ==========================================
# 2. DOWNLOAD UAE COUNTRY BOUNDARY
# ==========================================

if not BOUNDARY_FILE.exists():

    print("Downloading UAE boundary...")

    api_url = (
        "https://www.geoboundaries.org/api/current/"
        "gbOpen/ARE/ADM0/"
    )

    response = requests.get(api_url, timeout=60)
    response.raise_for_status()

    metadata = response.json()
    boundary_url = metadata["gjDownloadURL"]

    boundary = gpd.read_file(boundary_url)

    if boundary.crs is None:
        raise RuntimeError("Boundary has no CRS.")

    boundary = boundary.to_crs(TARGET_CRS)

    boundary.to_file(
        BOUNDARY_FILE,
        driver="GPKG"
    )

    print("UAE boundary downloaded and saved.")

else:

    print("Using existing UAE boundary.")

boundary = gpd.read_file(BOUNDARY_FILE)

if boundary.crs is None:
    raise RuntimeError("Boundary CRS is missing.")

boundary = boundary.to_crs(TARGET_CRS)

# Combine boundary geometries into one geometry
uae_geometry = boundary.geometry.union_all()

# ==========================================
# 2b. BUILD THE STUDY AREA
# ==========================================
# The geoBoundaries coastline is coarse and cuts off populated
# coastal land, islands and reclaimed land inside UAE urban
# centres (about 600,000 people). The study area is therefore
# the UAE boundary PLUS the full outlines of the UCDB urban
# centres that GHSL assigns to the UAE. Centres assigned to
# another country (Al-Buraimi, Oman) are not added and stay
# clipped at the UAE border. Every dataset (MODIS, population,
# UCDB, WorldCover) is masked to this one study area.

UCDB_RAW = (
    BASE_DIR / "UCDB" /
    "GHS_UCDB_REGION_NORTHERN_AFRICA_AND_WESTERN_ASIA_R2024A.gpkg"
)
STUDY_AREA_DIR = PROJECT_DIR / "processed_data" / "Boundary"
STUDY_AREA_DIR.mkdir(parents=True, exist_ok=True)
STUDY_AREA_FILE = STUDY_AREA_DIR / "UAE_study_area.gpkg"

ucdb = gpd.read_file(
    UCDB_RAW,
    layer="GHSL_UCDB_THEME_GENERAL_CHARACTERISTICS_GLOBE_R2024A"
).to_crs(TARGET_CRS)

ucdb_uae = ucdb[
    (ucdb["GC_CNT_GAD_2025"] == "United Arab Emirates")
    & ucdb.intersects(uae_geometry)
].copy()

ucdb_uae.geometry = ucdb_uae.geometry.apply(
    lambda geom: geom if geom.is_valid else geom.buffer(0)
)

uae_geometry = uae_geometry.union(
    ucdb_uae.geometry.union_all()
)

boundary = gpd.GeoDataFrame(
    {"name": ["UAE study area"]},
    geometry=[uae_geometry],
    crs=TARGET_CRS
)

boundary.to_file(STUDY_AREA_FILE, driver="GPKG")

print(
    "Study area built:",
    len(ucdb_uae), "UAE urban centres added to the boundary"
)

# ==========================================
# 3. IDENTIFY MODIS TILES COVERING UAE
# ==========================================

# MODIS native sinusoidal projection
MODIS_SINU = (
    "+proj=sinu +R=6371007.181 +nadgrids=@null "
    "+wktext +units=m +no_defs"
)

transformer = Transformer.from_crs(
    "EPSG:4326",
    MODIS_SINU,
    always_xy=True
)

boundary_wgs84 = boundary.to_crs("EPSG:4326")
boundary_sinu = boundary_wgs84.to_crs(MODIS_SINU)

min_x, min_y, max_x, max_y = boundary_sinu.total_bounds

# MODIS global grid
TILE_SIZE = 1111950.5196666666
X_ORIGIN = -20015109.354
Y_ORIGIN = 10007554.677

h_min = int(np.floor((min_x - X_ORIGIN) / TILE_SIZE))
h_max = int(np.floor((max_x - X_ORIGIN) / TILE_SIZE))

v_min = int(np.floor((Y_ORIGIN - max_y) / TILE_SIZE))
v_max = int(np.floor((Y_ORIGIN - min_y) / TILE_SIZE))

required_tiles = {
    (h, v)
    for h in range(h_min, h_max + 1)
    for v in range(v_min, v_max + 1)
}

print("\nMODIS tiles covering UAE:")

for h, v in sorted(required_tiles):
    print(f"h{h:02d}v{v:02d}")

# ==========================================
# 4. FIND AND GROUP MODIS FILES
# ==========================================

if not INPUT_DIR.exists():
    raise FileNotFoundError(f"Input folder not found: {INPUT_DIR}")

all_files = list(INPUT_DIR.rglob("*.hdf"))

groups = {}

for file in all_files:

    filename = file.name

    date_match = re.search(
        r"\.A(\d{7})\.",
        filename
    )

    tile_match = re.search(
        r"\.(h\d{2}v\d{2})\.",
        filename
    )

    if not date_match or not tile_match:
        continue

    date_code = date_match.group(1)

    year = int(date_code[:4])

    if not START_YEAR <= year <= END_YEAR:
        continue

    tile_text = tile_match.group(1)

    h = int(tile_text[1:3])
    v = int(tile_text[4:6])

    if (h, v) not in required_tiles:
        continue

    groups.setdefault(date_code, []).append(str(file))

print("\nTotal HDF files:", len(all_files))
print("Relevant observation dates:", len(groups))

if not groups:
    raise RuntimeError(
        "No matching MODIS files found. "
        "Check filenames, years and input folder."
    )

# ==========================================
# 5. EXTRACT MODIS SUBDATASETS
# ==========================================

def get_subdataset(hdf_file, subdataset_name):

    dataset = gdal.Open(str(hdf_file))

    if dataset is None:
        raise RuntimeError(
            f"Cannot open HDF file: {hdf_file}"
        )

    subdatasets = dataset.GetSubDatasets()
    dataset = None

    matches = [
        name
        for name, description in subdatasets
        if name.endswith(":" + subdataset_name)
    ]

    if not matches:
        raise RuntimeError(
            f"Missing subdataset: {subdataset_name}"
        )

    return matches[0]


# ==========================================
# 6. PROCESS EACH OBSERVATION DATE
# ==========================================

processed = 0
failed = 0
skipped = 0

for date_code in sorted(groups):

    date_label = datetime.strptime(
        date_code,
        "%Y%j"
    ).strftime("%Y%m%d")

    output_file = (
        OUTPUT_DIR /
        f"MODIS_Day_{date_label}_1km.tif"
    )

    if output_file.exists():
        print("Already processed:", date_label)
        skipped += 1
        continue

    print("\nProcessing:", date_label)

    try:

        date_files = sorted(groups[date_code])

        # Extract LST and quality subdatasets
        lst_subdatasets = [
            get_subdataset(f, "LST_Day_1km")
            for f in date_files
        ]

        qc_subdatasets = [
            get_subdataset(f, "QC_Day")
            for f in date_files
        ]

        with tempfile.TemporaryDirectory() as temp_dir:

            lst_vrt_path = os.path.join(
                temp_dir, "lst.vrt"
            )

            qc_vrt_path = os.path.join(
                temp_dir, "qc.vrt"
            )

            temp_tif_path = os.path.join(
                temp_dir, "temperature.tif"
            )

            # Mosaic adjacent MODIS tiles
            lst_vrt = gdal.BuildVRT(
                lst_vrt_path,
                lst_subdatasets
            )

            qc_vrt = gdal.BuildVRT(
                qc_vrt_path,
                qc_subdatasets
            )

            if lst_vrt is None or qc_vrt is None:
                raise RuntimeError(
                    "Could not mosaic MODIS tiles."
                )

            lst_dn = lst_vrt.GetRasterBand(
                1
            ).ReadAsArray()

            qc = qc_vrt.GetRasterBand(
                1
            ).ReadAsArray().astype(np.uint8)

            if lst_dn.shape != qc.shape:
                raise RuntimeError(
                    "LST and QC dimensions differ."
                )

            # ==================================
            # 7. QUALITY FILTER
            # ==================================

            # QC_Day bits 0-1: mandatory QA (0 = good,
            #   1 = other quality, 2-3 = not produced)
            # QC_Day bits 2-3: data quality (0 = good)
            # QC_Day bits 6-7: LST error (0 = <=1 K, 1 = <=2 K)
            #
            # Keep good-quality pixels, plus "other quality"
            # pixels with good data quality and LST error <= 2 K.
            # The strict rule (mandatory QA == 0 only) left
            # 192 of 1,417 urban cells with no valid 2020 value.
            mandatory_qa = qc & 3
            data_quality = (qc >> 2) & 3
            lst_error = (qc >> 6) & 3

            good_quality = (
                (mandatory_qa == 0)
                | (
                    (mandatory_qa == 1)
                    & (data_quality == 0)
                    & (lst_error <= 1)
                )
            )

            valid = (
                (lst_dn >= 7500) &
                (lst_dn <= 65535) &
                good_quality
            )

            # ==================================
            # 8. CONVERT KELVIN TO CELSIUS
            # ==================================

            temperature = np.full(
                lst_dn.shape,
                NODATA,
                dtype=np.float32
            )

            temperature[valid] = (
                lst_dn[valid].astype(np.float32)
                * 0.02
                - 273.15
            )

            # ==================================
            # 9. CREATE TEMPORARY GEOTIFF
            # ==================================

            driver = gdal.GetDriverByName("GTiff")

            temp_ds = driver.Create(
                temp_tif_path,
                lst_vrt.RasterXSize,
                lst_vrt.RasterYSize,
                1,
                gdal.GDT_Float32
            )

            temp_ds.SetGeoTransform(
                lst_vrt.GetGeoTransform()
            )

            temp_ds.SetProjection(
                lst_vrt.GetProjection()
            )

            band = temp_ds.GetRasterBand(1)

            band.WriteArray(temperature)
            band.SetNoDataValue(NODATA)
            band.SetDescription(
                "Daytime Land Surface Temperature (Celsius)"
            )

            temp_ds.SetMetadataItem(
                "temperature_units",
                "degrees Celsius"
            )

            temp_ds = None

            lst_vrt = None
            qc_vrt = None

            # ==================================
            # 10. REPROJECT AND CLIP TO UAE
            # ==================================

            warp_options = gdal.WarpOptions(

                format="GTiff",

                dstSRS=TARGET_CRS,

                xRes=RESOLUTION,
                yRes=RESOLUTION,

                targetAlignedPixels=True,

                resampleAlg="bilinear",

                srcNodata=NODATA,
                dstNodata=NODATA,

                cutlineDSName=str(STUDY_AREA_FILE),
                cropToCutline=False,

                multithread=True,

                creationOptions=[
                    "COMPRESS=LZW",
                    "TILED=YES",
                    "BIGTIFF=IF_SAFER"
                ]
            )

            result = gdal.Warp(
                str(output_file),
                temp_tif_path,
                options=warp_options
            )

            if result is None:
                raise RuntimeError(
                    "Reprojection or clipping failed."
                )

            result = None

        processed += 1

        print("SUCCESS:", output_file.name)

    except Exception as error:

        failed += 1

        print(
            "FAILED:",
            date_label,
            str(error)
        )


# ==========================================
# 11. PROCESSING SUMMARY
# ==========================================

print("\n================================")
print("MODIS PROCESSING FINISHED")
print("================================")

print("Successfully processed:", processed)
print("Failed:", failed)
print("Already existed:", skipped)

print("\nOutput folder:", OUTPUT_DIR)
