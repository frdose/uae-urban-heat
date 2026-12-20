# ============================================================
# 08. PRESCRIPTIVE - where to add vegetation
# A response model predicts each urban cell's 2020 average LST
# from its land cover, population and distance to water. Several
# regression models are compared with spatial cross-validation
# (whole urban centres held out) and the best is refitted on all
# cells. An optimiser then allocates a fixed area of new
# vegetation to the cells where it cools the most people, and the
# recommended plan is written to FactGreeningPlan.
# Run after 04_load.py. Outputs: prescriptive/*.csv, *.png
# ============================================================
import sqlite3
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import ndimage
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import GroupKFold, KFold, cross_val_predict
from sklearn.neighbors import KNeighborsRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "warehouse" / "uae_heat_warehouse.db"
OUT = ROOT / "prescriptive"
OUT.mkdir(exist_ok=True)
SEED = 42
BASELINE_KEY = 202000
FEATURES = ["BuiltUpFraction", "VegetationFraction", "WaterFraction", "LogPopulation", "DistanceToWater_km"]
TARGET = "AvgLST_2020"
BUDGET_PP = 10           # budget = 10 % of every profiled cell, capped at its bare land
STEP, MAX_ADD = 0.05, 0.30

# ------------------------------------------------------------
# 1. Cell features from the warehouse
# ------------------------------------------------------------
con = sqlite3.connect(DB)
con.execute("PRAGMA foreign_keys = ON")
grid = pd.read_sql("SELECT GridCellKey, RowIndex, ColIndex, IsWaterCell, WaterFraction, IsUrban, "
                   "HeatProfile FROM DimGridCell", con)

# Distance (km, 1 km grid) from each cell to the nearest permanent-water cell:
# a proxy for the coastal cooling seen in the cooler built-up profile.
H, W = grid.RowIndex.max() + 1, grid.ColIndex.max() + 1
water = np.zeros((H, W), bool)
wc = grid[grid.IsWaterCell == 1]
water[wc.RowIndex, wc.ColIndex] = True
dist = ndimage.distance_transform_edt(~water)
grid["DistanceToWater_km"] = dist[grid.RowIndex, grid.ColIndex]

cells = pd.read_sql("""
WITH lst AS (
  SELECT GridCellKey, SUM(LST_Sum) / SUM(ValidObs) AS AvgLST_2020
  FROM FactCellHeatMonthly WHERE DateKey BETWEEN 202001 AND 202012 GROUP BY GridCellKey),
lc AS (
  SELECT f.GridCellKey,
         SUM(CASE WHEN l.IsBuiltUp = 1    THEN f.LandCoverFraction ELSE 0 END) AS BuiltUpFraction,
         SUM(CASE WHEN l.IsVegetation = 1 THEN f.LandCoverFraction ELSE 0 END) AS VegetationFraction,
         SUM(CASE WHEN l.ClassCode = 60   THEN f.LandCoverFraction ELSE 0 END) AS BareFraction
  FROM FactLandCover f JOIN DimLandCover l USING (LandCoverKey) GROUP BY f.GridCellKey)
SELECT p.GridCellKey, p.UrbanCenterKey, p.EmirateKey, u.UrbanCenterName,
       lst.AvgLST_2020, COALESCE(p.Population_2020, 0) AS Population_2020, p.HighTemperatureFlag,
       COALESCE(lc.BuiltUpFraction, 0) AS BuiltUpFraction,
       COALESCE(lc.VegetationFraction, 0) AS VegetationFraction,
       COALESCE(lc.BareFraction, 0) AS BareFraction
FROM FactPopulationExposure p
JOIN DimGridCell g USING (GridCellKey)
JOIN DimUrbanCenter u USING (UrbanCenterKey)
JOIN lst USING (GridCellKey)
LEFT JOIN lc USING (GridCellKey)
WHERE g.IsUrban = 1""", con)
cells = cells.merge(grid[["GridCellKey", "WaterFraction", "DistanceToWater_km", "HeatProfile"]], on="GridCellKey")
cells["LogPopulation"] = np.log1p(cells.Population_2020)
X, y, groups = cells[FEATURES], cells[TARGET].to_numpy(), cells.UrbanCenterKey.to_numpy()
print(f"Urban cells with 2020 LST: {len(cells):,} in {cells.UrbanCenterKey.nunique()} urban centres")

# ------------------------------------------------------------
# 2. Response model: candidates, spatial vs random cross-validation
# Spatial CV (GroupKFold on urban centre) is the selection basis:
# the plan is applied to whole cities, so the model must predict
# centres it has never seen. Random 5-fold is shown for comparison
# (it leaks neighbouring cells between folds).
# ------------------------------------------------------------
MODELS = {
    "Mean baseline": DummyRegressor(),
    "Linear regression": make_pipeline(StandardScaler(), LinearRegression()),
    "k-nearest neighbours": make_pipeline(StandardScaler(), KNeighborsRegressor(n_neighbors=15, weights="distance")),
    "Random forest": RandomForestRegressor(n_estimators=400, min_samples_leaf=5, random_state=SEED, n_jobs=-1),
    "Gradient boosting": HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05,
                                                      min_samples_leaf=20, random_state=SEED),
}
spatial_cv = GroupKFold(n_splits=5)
random_cv = KFold(n_splits=5, shuffle=True, random_state=SEED)

rows, oof = [], {}
for name, model in MODELS.items():
    p_sp = cross_val_predict(model, X, y, cv=spatial_cv, groups=groups)
    p_rd = cross_val_predict(model, X, y, cv=random_cv)
    oof[name] = p_sp
    rows.append(dict(Model=name,
                     Spatial_R2=r2_score(y, p_sp), Spatial_RMSE=mean_squared_error(y, p_sp) ** 0.5,
                     Spatial_MAE=mean_absolute_error(y, p_sp),
                     Random_R2=r2_score(y, p_rd), Random_RMSE=mean_squared_error(y, p_rd) ** 0.5,
                     Random_MAE=mean_absolute_error(y, p_rd)))
    print(f"{name:22} spatial R2={rows[-1]['Spatial_R2']:6.3f} RMSE={rows[-1]['Spatial_RMSE']:.2f}  "
          f"| random R2={rows[-1]['Random_R2']:6.3f} RMSE={rows[-1]['Random_RMSE']:.2f}")
comp = pd.DataFrame(rows)
candidates = comp[comp.Model != "Mean baseline"]
best_name = candidates.loc[candidates.Spatial_RMSE.idxmin(), "Model"]
comp["Selected"] = (comp.Model == best_name).astype(int)
comp.sort_values("Spatial_RMSE").round(4).to_csv(OUT / "model_comparison.csv", index=False)
best = comp[comp.Model == best_name].iloc[0]
print(f"\nSelected: {best_name} (spatial CV R2 {best.Spatial_R2:.3f}, RMSE {best.Spatial_RMSE:.2f} C)")

model = MODELS[best_name].fit(X, y)
imp = permutation_importance(model, X, y, n_repeats=20, random_state=SEED, scoring="neg_root_mean_squared_error")
importance = (pd.DataFrame({"Feature": FEATURES, "RMSE_Increase_Celsius": imp.importances_mean,
                            "Std": imp.importances_std})
              .sort_values("RMSE_Increase_Celsius", ascending=False))
importance.round(4).to_csv(OUT / "feature_importance.csv", index=False)
print(importance.round(3).to_string(index=False))

# ------------------------------------------------------------
# 3. Optimisation
# Budget: the area of adding BUDGET_PP % vegetation to every profiled
# cell, capped at the cell's bare land (1 km2 cells, so fraction = km2).
# Each cell can take 0-30 % new vegetation on its bare land in 5-point
# steps. Objective: maximise population-weighted cooling (person-
# degrees C = population x LST reduction). Greedy ratio allocation with
# look-ahead: at each step the cell + level with the highest extra
# cooling per km2 is funded, which also handles the step-shaped
# response of tree models. Predicted LST = observed 2020 LST + model
# change, so the model supplies only the change, not the level.
# ------------------------------------------------------------
veg0, bare = cells.VegetationFraction.to_numpy(), cells.BareFraction.to_numpy()
pop0 = cells.Population_2020.to_numpy()
base_pred = model.predict(X)

def predict_change(veg_add):
    f = X.copy(); f["VegetationFraction"] = veg0 + veg_add
    return model.predict(f) - base_pred

uniform_add = np.minimum(BUDGET_PP / 100, bare)
budget_km2 = float(uniform_add.sum())
levels = np.arange(0, MAX_ADD + 1e-9, STEP)
add = np.minimum(levels[:, None], bare[None, :])               # level x cell
gain = np.array([pop0 * np.maximum(-predict_change(lv), 0) for lv in add])
cur, spent, idx = np.zeros(len(cells), int), 0.0, np.arange(len(cells))
while True:
    d_area, d_gain = add - add[cur, idx], gain - gain[cur, idx]
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.where((d_area > 1e-9) & (d_area <= budget_km2 - spent + 1e-9), d_gain / d_area, -np.inf)
    i, j = np.unravel_index(np.argmax(ratio), ratio.shape)
    if not np.isfinite(ratio[i, j]) or ratio[i, j] <= 0:
        break
    spent += d_area[i, j]; cur[j] = i
plan_add = add[cur, idx]
print(f"\nGreening plan: budget {budget_km2:.1f} km2, allocated {plan_add.sum():.1f} km2 "
      f"to {(plan_add > 0).sum()} of {len(cells)} cells")

hot_threshold = con.execute("SELECT MIN(MeanLST_2020) FROM FactPopulationExposure "
                            "WHERE HighTemperatureFlag = 1").fetchone()[0]
flaggable = cells.HighTemperatureFlag.notna().to_numpy()      # same >= 12-composite rule as Fact 2

def outcome(veg_add):
    change = predict_change(veg_add)
    lst = cells.AvgLST_2020.to_numpy() + change
    flag = np.where(flaggable, (lst >= hot_threshold).astype(float), np.nan)
    return change, lst, flag

change, lst, flag = outcome(plan_add)
plan = pd.DataFrame({
    "GridCellKey": cells.GridCellKey, "UrbanCenterKey": cells.UrbanCenterKey, "EmirateKey": cells.EmirateKey,
    "DateKey": BASELINE_KEY, "VegetationAddedPP": np.round(100 * plan_add, 3),
    "ObservedLST_2020": cells.AvgLST_2020.round(4), "PredictedChange_Celsius": np.round(change, 4),
    "PlannedLST_2020": np.round(lst, 4), "Population_2020": np.round(pop0, 4),
    "HighTemperatureFlag": flag, "PopulationInHotCell": np.round(np.where(flag == 1, pop0, 0), 4),
    "PersonDegreesCooled": np.round(-change * pop0, 4)})
plan["HighTemperatureFlag"] = plan.HighTemperatureFlag.astype("Int64")

# ------------------------------------------------------------
# 4. Load into the warehouse (replace any previous run)
# ------------------------------------------------------------
con.execute("DELETE FROM FactGreeningPlan")
cols = list(plan.columns)
vals = plan.astype(object).where(plan.notna(), None)
con.executemany(f"INSERT INTO FactGreeningPlan ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                [tuple(v.item() if isinstance(v, np.generic) else v for v in r) for r in vals.itertuples(index=False)])
con.commit()

q = lambda sql: con.execute(sql).fetchone()[0]
for name, ok, detail in [
    ("Plan rows = profiled urban cells", q("SELECT COUNT(*) FROM FactGreeningPlan") == len(cells),
     f"{q('SELECT COUNT(*) FROM FactGreeningPlan'):,} vs {len(cells):,}"),
    ("Allocated area within budget", q("SELECT SUM(VegetationAddedPP) / 100.0 FROM FactGreeningPlan") <= budget_km2 + 1e-6,
     f"{q('SELECT SUM(VegetationAddedPP) / 100.0 FROM FactGreeningPlan'):.2f} <= {budget_km2:.2f} km2"),
    ("No cell warms under the plan", q("SELECT MAX(PredictedChange_Celsius) FROM FactGreeningPlan") <= 1e-9,
     f"max change {q('SELECT MAX(PredictedChange_Celsius) FROM FactGreeningPlan'):.4f}"),
    ("No orphan foreign keys", len(con.execute("PRAGMA foreign_key_check(FactGreeningPlan)").fetchall()) == 0, "0 expected"),
]:
    print(f"CHECK {name}: {detail} -> {'PASSED' if ok else 'FAILED'}")

# ------------------------------------------------------------
# 5. Summaries: the plan against the 2020 baseline, and against a
#    benchmark that spreads the same area evenly over all cells
# ------------------------------------------------------------
u_change, _, u_flag = outcome(uniform_add)
before_hot = np.where(cells.HighTemperatureFlag.to_numpy() == 1, pop0, 0)
summary = pd.DataFrame([
    dict(Allocation="2020 baseline (no new vegetation)", VegetationAdded_km2=0.0, CellsGreened=0,
         AvgChange_Celsius=0.0, PersonDegreesCooled=0.0, HotCells=int((cells.HighTemperatureFlag == 1).sum()),
         PopulationInHotCells=before_hot.sum()),
    dict(Allocation="Recommended plan (optimised)", VegetationAdded_km2=plan_add.sum(), CellsGreened=int((plan_add > 0).sum()),
         AvgChange_Celsius=change.mean(), PersonDegreesCooled=(-change * pop0).sum(), HotCells=int(np.nansum(flag)),
         PopulationInHotCells=np.where(flag == 1, pop0, 0).sum()),
    dict(Allocation="Benchmark: same area spread evenly", VegetationAdded_km2=uniform_add.sum(),
         CellsGreened=int((uniform_add > 0).sum()), AvgChange_Celsius=u_change.mean(),
         PersonDegreesCooled=(-u_change * pop0).sum(), HotCells=int(np.nansum(u_flag)),
         PopulationInHotCells=np.where(u_flag == 1, pop0, 0).sum()),
])
summary.round(3).to_csv(OUT / "greening_plan_summary.csv", index=False)
print("\n", summary.round(2).to_string(index=False))

by_centre = pd.read_sql("SELECT * FROM vw_CentreGreeningPlan ORDER BY VegetationAdded_km2 DESC", con)
by_centre.round(3).to_csv(OUT / "greening_plan_by_centre.csv", index=False)
print("\n", by_centre.round(2).to_string(index=False))
cellv = plan.merge(cells[["GridCellKey", "UrbanCenterName", "HeatProfile"]], on="GridCellKey")
(cellv[cellv.VegetationAddedPP > 0].sort_values("PersonDegreesCooled", ascending=False)
 [["GridCellKey", "UrbanCenterName", "HeatProfile", "VegetationAddedPP", "Population_2020", "ObservedLST_2020",
   "PredictedChange_Celsius", "PlannedLST_2020", "PersonDegreesCooled"]]
 .round(3).to_csv(OUT / "greening_plan_cells.csv", index=False))
(cellv.groupby("HeatProfile").agg(CellsGreened=("VegetationAddedPP", lambda v: (v > 0).sum()),
                                  VegetationAdded_km2=("VegetationAddedPP", lambda v: v.sum() / 100),
                                  AvgChange_Celsius=("PredictedChange_Celsius", "mean"),
                                  PopulationInHotCells=("PopulationInHotCell", "sum")).reset_index()
 .round(3).to_csv(OUT / "greening_plan_by_heat_profile.csv", index=False))
con.close()

# ------------------------------------------------------------
# 6. Figures
# ------------------------------------------------------------
fig, axes = plt.subplots(1, 3, figsize=(17, 4.6))
c = comp.sort_values("Spatial_RMSE")
yy = np.arange(len(c))
axes[0].barh(yy - 0.2, c.Spatial_RMSE, 0.4, label="Spatial CV (centres held out)")
axes[0].barh(yy + 0.2, c.Random_RMSE, 0.4, label="Random 5-fold CV")
axes[0].set_yticks(yy, c.Model); axes[0].invert_yaxis(); axes[0].set_xlabel("RMSE (°C)")
axes[0].set_title("Response-model comparison (lower is better)"); axes[0].legend(fontsize=8)
axes[1].scatter(y, oof[best_name], s=6, alpha=.5)
lims = [y.min() - 1, y.max() + 1]
axes[1].plot(lims, lims, color="grey", lw=1)
axes[1].set_xlabel("Observed 2020 LST (°C)"); axes[1].set_ylabel("Predicted, centre held out (°C)")
axes[1].set_title(f"{best_name}: spatial CV R² = {best.Spatial_R2:.2f}")
axes[2].barh(importance.Feature, importance.RMSE_Increase_Celsius, xerr=importance.Std)
axes[2].invert_yaxis(); axes[2].set_xlabel("RMSE increase when shuffled (°C)")
axes[2].set_title("Permutation importance")
fig.tight_layout(); fig.savefig(OUT / "model_comparison.png", dpi=150); plt.close(fig)

fig, ax = plt.subplots(figsize=(8, 4.6))
b = by_centre[by_centre.VegetationAdded_km2 > 0].sort_values("VegetationAdded_km2")
ax.barh(b.UrbanCenterName, b.VegetationAdded_km2, color="#1b9e77")
for yv, (v, s) in enumerate(zip(b.VegetationAdded_km2, b.ShareOfPlanPct)):
    ax.text(v, yv, f" {s:.0f}%", va="center", fontsize=8)
ax.set_xlabel("New vegetation in the recommended plan (km²)")
ax.set_title(f"Recommended greening plan: {plan_add.sum():.1f} km² across {(plan_add > 0).sum()} cells")
fig.tight_layout(); fig.savefig(OUT / "greening_plan.png", dpi=150); plt.close(fig)
print("Outputs written to", OUT)
