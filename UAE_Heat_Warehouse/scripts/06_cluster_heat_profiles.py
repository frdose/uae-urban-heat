# ============================================================
# 06. CLUSTER - urban heat profiles
# Segments urban grid cells into heat profiles from four
# standardised warehouse features (2020 average LST, population,
# built-up fraction, vegetation fraction). Several clustering
# models are fitted over a range of k, scored with internal
# validity indices and a bootstrap stability test, and the best
# model is written back to the warehouse as DimGridCell.HeatProfile.
# Run after 04_load.py (the load rebuilds the database).
# Outputs: clustering/*.csv, *.png (outside the warehouse folder)
# ============================================================
import sqlite3
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.cluster import AgglomerativeClustering, Birch, KMeans
from sklearn.metrics import (adjusted_rand_score, calinski_harabasz_score,
                             davies_bouldin_score, silhouette_score)
from sklearn.mixture import GaussianMixture
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "warehouse" / "uae_heat_warehouse.db"
OUT = ROOT / "clustering"
OUT.mkdir(exist_ok=True)
SEED = 42
K_RANGE = range(2, 9)
MIN_SHARE = 0.03          # a solution with a cluster under 3 % of cells is not usable as a profile
N_BOOT = 30               # bootstrap resamples for the stability test
FEATURES = ["AvgLST_2020", "Population_2020", "BuiltUpFraction", "VegetationFraction"]
NOT_PROFILED = "Not profiled (no 2020 LST)"
NON_URBAN = "Non-urban"

# ------------------------------------------------------------
# 1. Features per urban cell, straight from the warehouse facts
# ------------------------------------------------------------
con = sqlite3.connect(DB)
cells = pd.read_sql("""
WITH lst AS (
  SELECT GridCellKey, SUM(LST_Sum) / SUM(ValidObs) AS AvgLST_2020
  FROM FactCellHeatMonthly WHERE DateKey BETWEEN 202001 AND 202012 GROUP BY GridCellKey),
lc AS (
  SELECT f.GridCellKey,
         SUM(CASE WHEN l.IsBuiltUp = 1    THEN f.LandCoverFraction ELSE 0 END) AS BuiltUpFraction,
         SUM(CASE WHEN l.IsVegetation = 1 THEN f.LandCoverFraction ELSE 0 END) AS VegetationFraction
  FROM FactLandCover f JOIN DimLandCover l USING (LandCoverKey) GROUP BY f.GridCellKey)
SELECT g.GridCellKey, g.GridID, g.IsWaterCell, p.UrbanCenterKey, u.UrbanCenterName,
       lst.AvgLST_2020, p.Population_2020,
       COALESCE(lc.BuiltUpFraction, 0) AS BuiltUpFraction,
       COALESCE(lc.VegetationFraction, 0) AS VegetationFraction
FROM DimGridCell g
JOIN FactPopulationExposure p USING (GridCellKey)
JOIN DimUrbanCenter u USING (UrbanCenterKey)
LEFT JOIN lst USING (GridCellKey)
LEFT JOIN lc  USING (GridCellKey)
WHERE g.IsUrban = 1""", con)
cells["Population_2020"] = cells.Population_2020.fillna(0)
model_cells = cells.dropna(subset=FEATURES).reset_index(drop=True)
print(f"Urban cells: {len(cells):,}; with all four features: {len(model_cells):,} "
      f"(excluded: {cells.IsWaterCell.sum()} water, "
      f"{(cells.AvgLST_2020.isna() & (cells.IsWaterCell == 0)).sum()} land without 2020 LST)")

# Population is heavily right-skewed (a few dense cells would dominate the
# distances), so it is log-transformed before every feature is z-scored.
X_raw = model_cells[FEATURES].copy()
X_raw["Population_2020"] = np.log1p(X_raw.Population_2020)
X = StandardScaler().fit_transform(X_raw)

# ------------------------------------------------------------
# 2. Candidate models
# ------------------------------------------------------------
def make(model, k):
    if model == "K-means":
        return KMeans(n_clusters=k, n_init=20, random_state=SEED)
    if model == "Gaussian mixture":
        return GaussianMixture(n_components=k, covariance_type="full", n_init=5, random_state=SEED)
    if model == "Agglomerative (Ward)":
        return AgglomerativeClustering(n_clusters=k, linkage="ward")
    if model == "BIRCH":
        return Birch(n_clusters=k, threshold=0.3)
    raise ValueError(model)

MODELS = ["K-means", "Gaussian mixture", "Agglomerative (Ward)", "BIRCH"]

def fit_labels(model, k, data):
    return make(model, k).fit_predict(data)

def stability(model, k, labels_full):
    """Mean ARI between the full-data labels and labels refitted on bootstrap resamples."""
    rng = np.random.default_rng(SEED)
    scores = []
    for _ in range(N_BOOT):
        idx = rng.choice(len(X), size=len(X), replace=True)
        uniq = np.unique(idx)
        est = make(model, k)
        if model in ("K-means", "Gaussian mixture", "BIRCH"):
            est.fit(X[idx])
            lab = est.predict(X[uniq])
        else:                                  # Ward has no predict: refit on the unique sample
            lab = est.fit_predict(X[uniq])
        scores.append(adjusted_rand_score(labels_full[uniq], lab))
    return float(np.mean(scores))

rows, all_labels = [], {}
for model in MODELS:
    for k in K_RANGE:
        est = make(model, k)
        lab = est.fit_predict(X)
        sizes = np.bincount(lab, minlength=k)
        row = dict(Model=model, k=k,
                   Silhouette=silhouette_score(X, lab),
                   CalinskiHarabasz=calinski_harabasz_score(X, lab),
                   DaviesBouldin=davies_bouldin_score(X, lab),
                   SmallestClusterShare=sizes.min() / len(X),
                   Inertia=sum(((X[lab == c] - X[lab == c].mean(0)) ** 2).sum() for c in np.unique(lab)),
                   BIC=est.bic(X) if model == "Gaussian mixture" else np.nan)
        row["Stability_ARI"] = stability(model, k, lab)
        rows.append(row)
        all_labels[(model, k)] = lab
        print(f"{model:22} k={k}  sil={row['Silhouette']:.3f}  CH={row['CalinskiHarabasz']:7.1f}  "
              f"DB={row['DaviesBouldin']:.3f}  ARI={row['Stability_ARI']:.3f}  min={row['SmallestClusterShare']:.1%}")
comp = pd.DataFrame(rows)

# ------------------------------------------------------------
# 3. Model selection
# Each usable solution (no cluster under MIN_SHARE) is ranked on
# silhouette (high), Calinski-Harabasz (high), Davies-Bouldin (low)
# and bootstrap stability (high); the lowest mean rank wins.
# ------------------------------------------------------------
comp["Usable"] = comp.SmallestClusterShare >= MIN_SHARE
u = comp[comp.Usable].copy()
u["Rank_Silhouette"] = u.Silhouette.rank(ascending=False)
u["Rank_CH"] = u.CalinskiHarabasz.rank(ascending=False)
u["Rank_DB"] = u.DaviesBouldin.rank(ascending=True)
u["Rank_Stability"] = u.Stability_ARI.rank(ascending=False)
u["MeanRank"] = u[["Rank_Silhouette", "Rank_CH", "Rank_DB", "Rank_Stability"]].mean(axis=1)
comp = comp.merge(u[["Model", "k", "Rank_Silhouette", "Rank_CH", "Rank_DB", "Rank_Stability", "MeanRank"]],
                  on=["Model", "k"], how="left")
comp["Selected"] = 0
best = comp.loc[comp.MeanRank.idxmin()]
comp.loc[comp.MeanRank.idxmin(), "Selected"] = 1
comp.sort_values(["Model", "k"]).round(4).to_csv(OUT / "model_comparison.csv", index=False)
best_model, best_k = best.Model, int(best.k)
print(f"\nSelected: {best_model}, k={best_k} (mean rank {best.MeanRank:.2f}, "
      f"silhouette {best.Silhouette:.3f}, stability ARI {best.Stability_ARI:.3f})")

# Best k per model, for the report
best_per_model = comp[comp.Usable].loc[comp[comp.Usable].groupby("Model").MeanRank.idxmin()]
best_per_model.sort_values("MeanRank").round(4).to_csv(OUT / "best_per_model.csv", index=False)

# ------------------------------------------------------------
# 4. Name the profiles from their centroids (z-scores; |z| > 0.3 = high/low)
# ------------------------------------------------------------
labels = all_labels[(best_model, best_k)]
model_cells["Cluster"] = labels
z = pd.DataFrame(X, columns=FEATURES).assign(Cluster=labels).groupby("Cluster").mean()

def level(v, hi="High", lo="Low", mid="Moderate"):
    return hi if v > 0.3 else lo if v < -0.3 else mid

def profile_name(c):
    zc = z.loc[c]
    heat = {"High": "Hot", "Low": "Cooler", "Moderate": "Warm"}[level(zc.AvgLST_2020)]
    if zc.VegetationFraction > 1.0:
        form = "green"
    elif zc.BuiltUpFraction > 0.3 and zc.Population_2020 > 0.3:
        form = "dense built-up"
    elif zc.BuiltUpFraction > 0.3:
        form = "built-up, low population"
    elif zc.BuiltUpFraction < -0.3:
        form = "sparse / open land"
    else:
        form = {"High": "populated mixed", "Low": "lightly populated mixed",
                "Moderate": "mixed"}[level(zc.Population_2020)]
    return f"{heat} {form}"

names = {c: profile_name(c) for c in z.index}
# make names unique if two clusters land on the same description
seen = {}
for c in sorted(names, key=lambda c: -z.loc[c, "AvgLST_2020"]):
    n = names[c]
    seen[n] = seen.get(n, 0) + 1
    if seen[n] > 1:
        names[c] = f"{n} ({seen[n]})"
# order profile codes from hottest to coolest
order = z.AvgLST_2020.sort_values(ascending=False).index
code = {c: i + 1 for i, c in enumerate(order)}
model_cells["HeatProfileCode"] = model_cells.Cluster.map(code)
model_cells["HeatProfile"] = model_cells.Cluster.map(lambda c: f"P{code[c]} {names[c]}")

summary = (model_cells.groupby(["HeatProfileCode", "HeatProfile"])
           .agg(Cells=("GridCellKey", "size"), AvgLST_2020=("AvgLST_2020", "mean"),
                MeanPopulation=("Population_2020", "mean"), TotalPopulation=("Population_2020", "sum"),
                BuiltUpPct=("BuiltUpFraction", lambda s: 100 * s.mean()),
                VegetationPct=("VegetationFraction", lambda s: 100 * s.mean()))
           .reset_index())
zc = z.rename(columns=lambda f: f"z_{f}").rename(index=code).reset_index().rename(columns={"Cluster": "HeatProfileCode"})
summary = summary.merge(zc, on="HeatProfileCode")
summary.round(3).to_csv(OUT / "profile_summary.csv", index=False)
print("\n", summary.round(2).to_string(index=False))

# ------------------------------------------------------------
# 5. Write back to the warehouse: DimGridCell.HeatProfile
# ------------------------------------------------------------
cols = [r[1] for r in con.execute("PRAGMA table_info(DimGridCell)")]
for col, typ in (("HeatProfileCode", "INTEGER"), ("HeatProfile", "TEXT")):
    if col not in cols:
        con.execute(f"ALTER TABLE DimGridCell ADD COLUMN {col} {typ}")
con.execute("UPDATE DimGridCell SET HeatProfileCode = -1, HeatProfile = ? WHERE IsUrban = 0", (NON_URBAN,))
con.execute("UPDATE DimGridCell SET HeatProfileCode = 0, HeatProfile = ? WHERE IsUrban = 1", (NOT_PROFILED,))
con.executemany("UPDATE DimGridCell SET HeatProfileCode = ?, HeatProfile = ? WHERE GridCellKey = ?",
                [(int(a), b, int(c)) for a, b, c in
                 model_cells[["HeatProfileCode", "HeatProfile", "GridCellKey"]].itertuples(index=False)])
con.commit()

out_cells = cells.merge(model_cells[["GridCellKey", "HeatProfileCode", "HeatProfile"]], on="GridCellKey", how="left")
out_cells["HeatProfileCode"] = out_cells.HeatProfileCode.fillna(0).astype(int)
out_cells["HeatProfile"] = out_cells.HeatProfile.fillna(NOT_PROFILED)
out_cells.round(4).to_csv(OUT / "cell_heat_profiles.csv", index=False)

# Checks
n_prof = con.execute("SELECT COUNT(*) FROM DimGridCell WHERE HeatProfileCode > 0").fetchone()[0]
n_null = con.execute("SELECT COUNT(*) FROM DimGridCell WHERE HeatProfile IS NULL").fetchone()[0]
n_urb = con.execute("SELECT COUNT(*) FROM DimGridCell WHERE IsUrban = 1").fetchone()[0]
n_urb_lab = con.execute("SELECT COUNT(*) FROM DimGridCell WHERE IsUrban = 1 AND HeatProfileCode >= 0").fetchone()[0]
print(f"\nCHECK profiled cells = modelled cells: {n_prof} vs {len(model_cells)} -> "
      f"{'PASSED' if n_prof == len(model_cells) else 'FAILED'}")
print(f"CHECK every urban cell labelled: {n_urb_lab} vs {n_urb} -> {'PASSED' if n_urb_lab == n_urb else 'FAILED'}")
print(f"CHECK no NULL HeatProfile: {n_null} -> {'PASSED' if n_null == 0 else 'FAILED'}")
con.close()

# ------------------------------------------------------------
# 6. Figures: elbow + silhouette for every model, profile centroids
# ------------------------------------------------------------
fig, axes = plt.subplots(1, 4, figsize=(18, 4))
for model in MODELS:
    d = comp[comp.Model == model]
    axes[0].plot(d.k, d.Inertia, marker="o", label=model)
    axes[1].plot(d.k, d.Silhouette, marker="o", label=model)
    axes[2].plot(d.k, d.DaviesBouldin, marker="o", label=model)
    axes[3].plot(d.k, d.Stability_ARI, marker="o", label=model)
for ax, t in zip(axes, ["Elbow: within-cluster SS", "Silhouette (higher better)",
                        "Davies-Bouldin (lower better)", "Bootstrap stability ARI (higher better)"]):
    ax.set_title(t, fontsize=10); ax.set_xlabel("k"); ax.grid(alpha=.3)
axes[0].legend(fontsize=8)
for ax in axes:
    ax.axvline(best_k, color="grey", ls="--", lw=1)
fig.suptitle(f"Clustering model comparison - selected: {best_model}, k = {best_k}")
fig.tight_layout(); fig.savefig(OUT / "model_comparison.png", dpi=150); plt.close(fig)

fig, ax = plt.subplots(figsize=(8, 0.6 * best_k + 2))
zz = summary.set_index("HeatProfile")[[f"z_{f}" for f in FEATURES]]
zz.columns = ["LST 2020", "log population", "Built-up", "Vegetation"]
im = ax.imshow(zz.values, cmap="RdBu_r", vmin=-2, vmax=2, aspect="auto")
ax.set_xticks(range(4), zz.columns); ax.set_yticks(range(len(zz)), zz.index)
for i in range(zz.shape[0]):
    for j in range(zz.shape[1]):
        ax.text(j, i, f"{zz.values[i, j]:+.2f}", ha="center", va="center", fontsize=9)
fig.colorbar(im, label="Centroid z-score"); ax.set_title("Heat profile centroids (standardised)")
fig.tight_layout(); fig.savefig(OUT / "profile_centroids.png", dpi=150); plt.close(fig)
print("Outputs written to", OUT)
