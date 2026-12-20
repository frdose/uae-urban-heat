# ============================================================
# 03. TRANSFORM
# Builds the 5 dimensions and 3 cell-level fact tables (section
# 8.2) from the staged extract and saves them to staging/*.pkl.
# KPI profiles and heat-priority scores are SQL views (01_create_schema.sql).
# ============================================================
import calendar
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Transformer

STAGE = Path(__file__).resolve().parents[1] / "staging"
NODATA = -9999
BASELINE_KEY = 202000
FORECAST_YEAR = 2026               # forecast-only months in DimDate (no observed data)
MIN_COMPOSITES_2020 = 12          # cells below this get no hot-cell flag
WATER_THRESHOLD = 0.5             # IsWaterCell = water fraction >= 0.5

x = np.load(STAGE / "extract.npz")
rows, cols = x["rows"], x["cols"]
n = len(rows)
em, uc = x["emirate"].astype(int), x["urban"].astype(int)
pop = np.where(x["pop"] == NODATA, np.nan, x["pop"]).astype(float)
frac = np.where(x["fractions"] == NODATA, 0, x["fractions"]).astype(float)
codes = list(x["wc_codes"])
lst = np.where(x["lst"] == NODATA, np.nan, x["lst"]).astype(float)
dates = [str(d) for d in x["dates"]]
months = np.array([int(d[:6]) for d in dates])
ucdb = pd.read_csv(STAGE / "ucdb.csv")
emir = pd.read_csv(STAGE / "emirates.csv")

water = frac[codes.index(80)]
is_water = water >= WATER_THRESHOLD
is_urban = uc > 0
lst_ok = ~is_water                      # LST measures skip water cells
lst_land = np.where(lst_ok[None, :], lst, np.nan)

# ------------------------------------------------------------
# DimDate
# ------------------------------------------------------------
season = {12: "Winter", 1: "Winter", 2: "Winter", 3: "Spring", 4: "Spring", 5: "Spring",
          6: "Summer", 7: "Summer", 8: "Summer", 9: "Summer", 10: "Autumn", 11: "Autumn"}
dd = [dict(DateKey=y * 100 + m, MonthStartDate=f"{y}-{m:02d}-01", Year=y, MonthNumber=m,
           MonthName=calendar.month_name[m], Quarter=f"Q{(m - 1) // 3 + 1}", Season=season[m],
           YearMonth=f"{y}-{m:02d}", IsCompleteYear=int(y <= 2025), IsAnnualBaseline=0,
           IsForecast=int(y == FORECAST_YEAR))
      for y in list(range(2020, 2026)) + [FORECAST_YEAR] for m in range(1, 13)]
dd.append(dict(DateKey=BASELINE_KEY, MonthStartDate=None, Year=2020, MonthNumber=0,
               MonthName="2020 baseline", Quarter=None, Season=None, YearMonth=None,
               IsCompleteYear=1, IsAnnualBaseline=1, IsForecast=0))
dim_date = pd.DataFrame(dd)
# observed months only (forecast months get no facts here; 07_forecast_lst.py fills them)
month_keys = sorted(k for k in dim_date.DateKey if k != BASELINE_KEY and k // 100 != FORECAST_YEAR)

# ------------------------------------------------------------
# DimLandCover
# ------------------------------------------------------------
lc = [(10, "Tree cover", "Vegetation", 1, 1, 0), (20, "Shrubland", "Vegetation", 1, 0, 0),
      (30, "Grassland", "Vegetation", 1, 0, 0), (40, "Cropland", "Cultivated", 0, 0, 0),
      (50, "Built-up", "Built-up", 0, 0, 1), (60, "Bare / sparse vegetation", "Bare", 0, 0, 0),
      (70, "Snow and ice", "Other", 0, 0, 0), (80, "Permanent water bodies", "Water", 0, 0, 0),
      (90, "Herbaceous wetland", "Wetland", 0, 0, 0), (95, "Mangroves", "Vegetation", 1, 0, 0),
      (100, "Moss and lichen", "Other", 0, 0, 0)]
dim_lc = pd.DataFrame(lc, columns=["ClassCode", "ClassName", "ClassCategory",
                                   "IsVegetation", "IsTree", "IsBuiltUp"])
dim_lc.insert(0, "LandCoverKey", range(1, len(dim_lc) + 1))
lc_key = dict(zip(dim_lc.ClassCode, dim_lc.LandCoverKey))
veg_idx = [codes.index(c) for c in (10, 20, 30, 95)]
built = frac[codes.index(50)]
veg = frac[veg_idx].sum(axis=0)
tree = frac[codes.index(10)]

# ------------------------------------------------------------
# DimEmirate / DimUrbanCenter
# ------------------------------------------------------------
centre_ids = sorted(ucdb.urban_id)
main_em, covered = {}, {}
for c in centre_ids:
    counts = pd.Series(em[uc == c]).value_counts()
    main_em[c] = int(counts.index[0])
    covered[c] = "; ".join(emir.set_index("emirate_id").emirate_name[counts.index])

dim_em = pd.DataFrame({
    "EmirateKey": emir.emirate_id,
    "EmirateName": emir.emirate_name,
    "ISOCode": emir.shape_iso,
    "PolygonAreaKm2": emir.polygon_area_km2,
    "GridAreaKm2": [float((em == e).sum()) for e in emir.emirate_id],
    "LandGridAreaKm2": [float(((em == e) & ~is_water).sum()) for e in emir.emirate_id],
    "UrbanGridAreaKm2": [float(((em == e) & is_urban).sum()) for e in emir.emirate_id],
    "Population2020_GHSL": [float(np.nansum(pop[em == e])) for e in emir.emirate_id],
    "UrbanCentreCount": [sum(1 for c in centre_ids if main_em[c] == e) for e in emir.emirate_id],
})
dim_em["HasUrbanCentre"] = (dim_em.UrbanGridAreaKm2 > 0).astype(int)

u = ucdb.set_index("urban_id").loc[centre_ids]
c_pop = np.array([np.nansum(pop[uc == c]) for c in centre_ids])
c_area = u.area_km2.to_numpy()
dim_uc = pd.DataFrame({
    "UrbanCenterKey": centre_ids,
    "UrbanCenterID": u.ID_UC_G0.astype(str).to_numpy(),
    "UrbanCenterName": u.GC_UCN_MAI_2025.to_numpy(),
    "ContainedLocalities": u.GC_UCN_LIS_2025.to_numpy(),
    "UCDBCountry": u.GC_CNT_GAD_2025.to_numpy(),
    "UrbanAreaKm2": c_area.round(2),
    "GridAreaKm2": [float((uc == c).sum()) for c in centre_ids],
    "Population2020_GHSL": c_pop.round(0),
    "PopulationSizeBand": pd.qcut(c_pop, 3, labels=["Small", "Medium", "Large"]).astype(str),
    "DensityBand": pd.qcut(c_pop / c_area, 3, labels=["Low", "Medium", "High"]).astype(str),
    "MainEmirateName": [emir.set_index("emirate_id").emirate_name[main_em[c]] for c in centre_ids],
    "EmiratesCovered": [covered[c] for c in centre_ids],
})
unknown = dict(UrbanCenterKey=-1, UrbanCenterID=None, UrbanCenterName="Outside urban centres",
               ContainedLocalities=None, UCDBCountry=None, UrbanAreaKm2=None,
               GridAreaKm2=float((~is_urban).sum()),
               Population2020_GHSL=float(np.nansum(pop[~is_urban])), PopulationSizeBand=None,
               DensityBand=None, MainEmirateName=None, EmiratesCovered=None)
dim_uc = pd.concat([pd.DataFrame([unknown]), dim_uc], ignore_index=True)
uc_key = np.where(is_urban, uc, -1)

# ------------------------------------------------------------
# DimGridCell
# ------------------------------------------------------------
t = x["transform"]  # a, b, c, d, e, f (affine)
xm = t[2] + (cols + 0.5) * t[0]
ym = t[5] + (rows + 0.5) * t[4]
lon, lat = Transformer.from_crs("ESRI:54009", "EPSG:4326", always_xy=True).transform(xm, ym)
grid_key = np.arange(1, n + 1)
dim_grid = pd.DataFrame({
    "GridCellKey": grid_key, "GridID": [f"{r}_{c}" for r, c in zip(rows, cols)],
    "RowIndex": rows, "ColIndex": cols, "X_Mollweide": xm, "Y_Mollweide": ym,
    "Latitude": np.round(lat, 6), "Longitude": np.round(lon, 6), "AreaKm2": 1.0,
    "IsUrban": is_urban.astype(int),   # centre/emirate keys live on the facts only (pure star)
    "WaterFraction": np.round(water, 4), "IsWaterCell": is_water.astype(int),
})

# ------------------------------------------------------------
# Fact 1 - FactCellHeatMonthly (cell x month, additive LST_Sum / ValidObs)
# ------------------------------------------------------------
cell_sum = np.zeros((len(month_keys), n))
cell_obs = np.zeros((len(month_keys), n), dtype=np.int64)
for i, mk in enumerate(month_keys):
    block = lst_land[months == mk]
    cell_sum[i] = np.nansum(block, axis=0)
    cell_obs[i] = (~np.isnan(block)).sum(axis=0)
mi, ci = np.nonzero(cell_obs > 0)          # water cells never have obs (lst_land)
f1 = pd.DataFrame({
    "DateKey": np.array(month_keys)[mi], "GridCellKey": ci + 1,
    "UrbanCenterKey": np.where(is_urban, uc, -1)[ci], "EmirateKey": em[ci],
    "LST_Sum": np.round(cell_sum[mi, ci], 4), "ValidObs": cell_obs[mi, ci],
})

# Hot-month thresholds: P90 of the six UAE-wide monthly means per calendar month
uae_mean = {mk: cell_sum[i].sum() / cell_obs[i].sum() for i, mk in enumerate(month_keys)}
threshold = {m: float(np.percentile([v for k, v in uae_mean.items() if k % 100 == m], 90))
             for m in range(1, 13)}
dim_date["HotMonthThreshold_Celsius"] = [
    round(threshold[k % 100], 3) if k != BASELINE_KEY else None for k in dim_date.DateKey]

# ------------------------------------------------------------
# Fact 2 - population exposure (2020 baseline)
# ------------------------------------------------------------
y2020 = (months // 100) == 2020
valid20 = (~np.isnan(lst_land[y2020])).sum(axis=0)
with np.errstate(invalid="ignore"):
    mean20 = np.nanmean(lst_land[y2020], axis=0)
flaggable = (valid20 >= MIN_COMPOSITES_2020) & ~is_water
hot_threshold = float(np.percentile(mean20[flaggable & is_urban], 90))
hot = flaggable & (mean20 >= hot_threshold)
flag = np.where(flaggable, hot.astype(float), np.nan)
pop0 = np.nan_to_num(pop)
f2 = pd.DataFrame({
    "GridCellKey": grid_key, "UrbanCenterKey": uc_key, "EmirateKey": em, "DateKey": BASELINE_KEY,
    "Population_2020": np.round(pop, 4), "MeanLST_2020": np.round(mean20, 3),
    "ValidComposites_2020": valid20, "HighTemperatureFlag": flag,
    "PopulationInHotCell": np.where(hot, pop0, 0.0).round(4),
})
f2["HighTemperatureFlag"] = f2.HighTemperatureFlag.astype("Int64")
f2.loc[is_water, "MeanLST_2020"] = np.nan
print(f"Hot-cell threshold (P90 of urban cells, >= {MIN_COMPOSITES_2020} composites): {hot_threshold:.2f} C")

# ------------------------------------------------------------
# Fact 3 - land cover (cell x class, fraction > 0)
# ------------------------------------------------------------
ci, ki = np.nonzero(frac.T > 0)
f3 = pd.DataFrame({
    "GridCellKey": grid_key[ci], "UrbanCenterKey": uc_key[ci], "EmirateKey": em[ci],
    "LandCoverKey": [lc_key[codes[k]] for k in ki], "DateKey": BASELINE_KEY,
    "LandCoverFraction": np.round(frac.T[ci, ki], 6),
})
f3["LandAreaKm2"] = f3.LandCoverFraction * 1.0

# ------------------------------------------------------------
# Save (KPI profiles and scores are SQL views, not stored tables)
# ------------------------------------------------------------
tables = {"DimDate": dim_date, "DimEmirate": dim_em, "DimUrbanCenter": dim_uc,
          "DimGridCell": dim_grid, "DimLandCover": dim_lc,
          "FactCellHeatMonthly": f1, "FactPopulationExposure": f2, "FactLandCover": f3}
for old in STAGE.glob("Fact*.pkl"):
    old.unlink()
for name, df in tables.items():
    df.to_pickle(STAGE / f"{name}.pkl")
    print(f"{name:24} {len(df):>10,} rows")
pd.Series({"hot_cell_threshold": hot_threshold, **{f"hot_month_threshold_{m:02d}": v
                                                   for m, v in threshold.items()}}).to_csv(STAGE / "thresholds.csv")
