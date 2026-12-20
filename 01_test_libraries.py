
# Check installed geospatial libraries

import sys
import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
from osgeo import gdal

print("Python:", sys.version)
print("GDAL:", gdal.VersionInfo("--version"))
print("Rasterio:", rasterio.__version__)
print("GeoPandas:", gpd.__version__)
print("NumPy:", np.__version__)
print("Pandas:", pd.__version__)

# Check MODIS HDF support
hdf_driver = gdal.GetDriverByName("HDF4")


print("GDAL:", gdal.VersionInfo("--version"))

print("\nAvailable HDF drivers:")

for driver_name in ["HDF4", "HDF4_EOS"]:
    driver = gdal.GetDriverByName(driver_name)
    print(driver_name, "Available" if driver else "Not available")

print("\nAll main libraries imported successfully!")