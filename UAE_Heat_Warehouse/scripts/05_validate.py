# ============================================================
# 05. VALIDATE
# Checks the loaded warehouse against the source rasters and
# the rules in section 8.2, and checks that the reporting views
# reproduce KPIs computed independently from the staged extract.
# Writes warehouse/validation.csv.
# ============================================================
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT.parent / "processed_data"
DB = ROOT / "warehouse" / "uae_heat_warehouse.db"
con = sqlite3.connect(DB)
q = lambda sql: con.execute(sql).fetchone()[0]
results = []

def check(name, ok, detail):
    results.append(dict(Check=name, Status="PASSED" if ok else "FAILED", Detail=detail))
    print(f"{'PASSED' if ok else 'FAILED':6}  {name}: {detail}")

# --- Row counts -------------------------------------------------------------
n_cells = q("SELECT COUNT(*) FROM DimGridCell")
with rasterio.open(PROC / "Boundary" / "UAE_Emirate_ID_1km.tif") as s:
    study = int((s.read(1) > 0).sum())
check("DimGridCell = study-area cells", n_cells == study, f"{n_cells:,} vs {study:,}")
check("DimDate = 72 observed + 12 forecast months + baseline", q("SELECT COUNT(*) FROM DimDate") == 85 and q("SELECT COUNT(*) FROM DimDate WHERE IsForecast = 1") == 12, q("SELECT COUNT(*) FROM DimDate"))
check("No observed facts in forecast months", q("SELECT COUNT(*) FROM FactCellHeatMonthly f JOIN DimDate d USING (DateKey) WHERE d.IsForecast = 1") == 0, "0 expected")
check("Fact 2 rows = one per cell", q("SELECT COUNT(*) FROM FactPopulationExposure") == n_cells,
      q("SELECT COUNT(*) FROM FactPopulationExposure"))

# --- Fact 1 against an independent computation from the staged extract ----
x = np.load(ROOT / "staging" / "extract.npz")
lst = np.where(x["lst"] == -9999, np.nan, x["lst"]).astype(float)
water = x["fractions"][list(x["wc_codes"]).index(80)] >= 0.5
lst[:, water] = np.nan
expected_obs = int((~np.isnan(lst)).sum())
check("Fact 1 ValidObs = valid non-water LST values", q("SELECT SUM(ValidObs) FROM FactCellHeatMonthly") == expected_obs,
      f"{q('SELECT SUM(ValidObs) FROM FactCellHeatMonthly'):,} vs {expected_obs:,}")
months = np.array([int(str(d)[:6]) for d in x["dates"]])
dubai_key = q("SELECT UrbanCenterKey FROM DimUrbanCenter WHERE UrbanCenterName = 'Dubai'")
m = x["urban"] == dubai_key
direct = np.nanmean(lst[(months // 100) == 2020][:, m])
view = q(f"SELECT AvgLST_2020 FROM vw_CentreProfile2020 WHERE UrbanCenterKey = {dubai_key}")
check("View LST (Dubai 2020) = direct raster mean", abs(view - direct) < 1e-6, f"{view:.4f} vs {direct:.4f}")
check("No water cell in Fact 1",
      q("SELECT COUNT(*) FROM FactCellHeatMonthly f JOIN DimGridCell g USING (GridCellKey) WHERE g.IsWaterCell = 1") == 0,
      "0 expected")
check("Every month has a hot-month threshold",
      q("SELECT COUNT(*) FROM DimDate WHERE IsAnnualBaseline = 0 AND HotMonthThreshold_Celsius IS NULL") == 0, "0 missing")

# --- Population -------------------------------------------------------------
with rasterio.open(PROC / "GHSL_Population" / "GHSL_Population_2020_1km.tif") as s:
    a = s.read(1); raster_pop = float(a[a != s.nodata].sum())
wh_pop = q("SELECT SUM(Population_2020) FROM FactPopulationExposure")
check("Population total matches raster", abs(wh_pop - raster_pop) < 1, f"{wh_pop:,.0f} vs {raster_pop:,.0f}")
check("Emirate populations sum to total",
      abs(q("SELECT SUM(Population2020_GHSL) FROM DimEmirate") - wh_pop) < 1,
      f"{q('SELECT SUM(Population2020_GHSL) FROM DimEmirate'):,.0f}")
check("Water cells have no MeanLST_2020",
      q("""SELECT COUNT(*) FROM FactPopulationExposure f JOIN DimGridCell g USING (GridCellKey)
           WHERE g.IsWaterCell = 1 AND f.MeanLST_2020 IS NOT NULL""") == 0, "0 expected")

# --- Land cover -------------------------------------------------------------
bad = q("""SELECT COUNT(*) FROM (SELECT GridCellKey, SUM(LandCoverFraction) s FROM FactLandCover
           GROUP BY GridCellKey HAVING ABS(s - 1) > 0.01)""")
check("Class fractions sum to 1 (+/- 0.01) per cell", bad == 0, f"{bad} cells off")
check("Every cell has land cover", q("SELECT COUNT(DISTINCT GridCellKey) FROM FactLandCover") == n_cells,
      q("SELECT COUNT(DISTINCT GridCellKey) FROM FactLandCover"))

# --- Referential integrity --------------------------------------------------
orphans = con.execute("PRAGMA foreign_key_check").fetchall()
check("No orphan foreign keys", len(orphans) == 0, len(orphans))
dim_fks = sum(len(con.execute(f"PRAGMA foreign_key_list({d})").fetchall())
              for d in ("DimDate", "DimEmirate", "DimUrbanCenter", "DimGridCell", "DimLandCover"))
check("Pure star: no foreign keys in dimensions", dim_fks == 0, dim_fks)

# --- Views ------------------------------------------------------------------
diff = q("""SELECT MAX(ABS(v.PopulationInHotCells - b.hot)) FROM vw_CentreProfile2020 v
            JOIN (SELECT UrbanCenterKey, SUM(PopulationInHotCell) hot FROM FactPopulationExposure
                  GROUP BY UrbanCenterKey) b USING (UrbanCenterKey)""")
check("Centre view hot population = Fact 2 sum", diff < 1e-3, f"max diff {diff:.6f}")
check("Centre view: 16 centres, 15 scored",
      (q("SELECT COUNT(*) FROM vw_CentreProfile2020"), q("SELECT COUNT(HeatPriorityScore) FROM vw_CentreProfile2020")) == (16, 15),
      f"{q('SELECT COUNT(*) FROM vw_CentreProfile2020')} rows, {q('SELECT COUNT(HeatPriorityScore) FROM vw_CentreProfile2020')} scored")
check("Emirate view: 7 All land + 6 Urban rows",
      q("SELECT COUNT(*) FROM vw_EmirateProfile2020") == 13, q("SELECT COUNT(*) FROM vw_EmirateProfile2020"))
for v in ("vw_CentreProfile2020", "vw_EmirateProfile2020"):
    lo, hi = con.execute(f"SELECT MIN(HeatPriorityScore), MAX(HeatPriorityScore) FROM {v}").fetchone()
    check(f"{v} score within 0-100", 0 <= lo and hi <= 100, f"{lo:.1f} to {hi:.1f}")
check("Centre monthly view: 15 centres x 72 months",
      q("SELECT COUNT(*) FROM vw_CentreMonthly") == 15 * 72, q("SELECT COUNT(*) FROM vw_CentreMonthly"))

pd.DataFrame(results).to_csv(ROOT / "warehouse" / "validation.csv", index=False)
failed = sum(r["Status"] == "FAILED" for r in results)
print(f"\n{len(results) - failed} passed, {failed} failed")
con.close()
raise SystemExit(1 if failed else 0)
