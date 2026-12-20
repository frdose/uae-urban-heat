# ============================================================
# 07. FORECAST - monthly land surface temperature, 2026
# Predictive analytics. Forecasts monthly average LST for every
# urban centre and emirate (both area scopes) from the 72
# observed months (2020-2025). Five models are compared on two
# backtest years (train to 2023 -> predict 2024, train to 2024
# -> predict 2025); the model with the lowest mean absolute error
# across all series is refitted on 2020-2025 to forecast 2026.
# Results go to FactCentreLSTForecast / FactEmirateLSTForecast.
# Run after 04_load.py. Outputs: forecasting/*.csv, *.png
# ============================================================
import sqlite3
import warnings
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from statsmodels.tools.sm_exceptions import ConvergenceWarning
from statsmodels.tsa.holtwinters import ExponentialSmoothing
from statsmodels.tsa.statespace.sarimax import SARIMAX

warnings.simplefilter("ignore", ConvergenceWarning)
warnings.simplefilter("ignore", UserWarning)

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "warehouse" / "uae_heat_warehouse.db"
OUT = ROOT / "forecasting"
OUT.mkdir(exist_ok=True)
FORECAST_YEAR = 2026
BACKTEST_YEARS = [2024, 2025]
H = 12                      # forecast horizon (months)
Z95 = 1.96

# ------------------------------------------------------------
# 1. Monthly series from the reporting views
# ------------------------------------------------------------
con = sqlite3.connect(DB)
con.execute("PRAGMA foreign_keys = ON")
centre = pd.read_sql("""SELECT v.DateKey, v.UrbanCenterKey, u.UrbanCenterName AS Name, v.AvgLST_Celsius
                        FROM vw_CentreMonthly v JOIN DimUrbanCenter u USING (UrbanCenterKey)""", con)
emirate = pd.read_sql("""SELECT v.DateKey, v.EmirateKey, v.AreaScope, e.EmirateName AS Name, v.AvgLST_Celsius
                         FROM vw_EmirateMonthly v JOIN DimEmirate e USING (EmirateKey)""", con)
thresholds = dict(con.execute("SELECT DateKey, HotMonthThreshold_Celsius FROM DimDate WHERE IsAnnualBaseline = 0"))

series = {}   # id -> (label, unit, keys, monthly Series indexed by DateKey)
for k, g in centre.groupby("UrbanCenterKey"):
    series[("Centre", k, None)] = g.set_index("DateKey").AvgLST_Celsius.sort_index()
for (k, scope), g in emirate.groupby(["EmirateKey", "AreaScope"]):
    series[("Emirate", k, scope)] = g.set_index("DateKey").AvgLST_Celsius.sort_index()
names = {**{("Centre", k, None): n for k, n in centre.groupby("UrbanCenterKey").Name.first().items()},
         **{("Emirate", k, s): f"{n} ({s})" for (k, s), n in emirate.groupby(["EmirateKey", "AreaScope"]).Name.first().items()}}
for sid, s in series.items():
    if len(s) != 72:
        raise ValueError(f"{names[sid]}: {len(s)} months, expected 72")
print(f"Series: {sum(1 for s in series if s[0] == 'Centre')} urban centres, "
      f"{sum(1 for s in series if s[0] == 'Emirate')} emirate x scope; 72 months each")

# ------------------------------------------------------------
# 2. Candidate models (each takes a monthly array, returns the next 12)
# ------------------------------------------------------------
def seasonal_naive(y):
    return y[-12:].copy()

def seasonal_trend(y):
    """OLS on calendar-month dummies + linear trend."""
    n = len(y); t = np.arange(n); m = t % 12
    X = np.column_stack([np.eye(12)[m], t])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    tf = np.arange(n, n + H)
    return np.column_stack([np.eye(12)[tf % 12], tf]) @ beta

def holt_winters(y):
    fit = ExponentialSmoothing(y, trend="add", damped_trend=True, seasonal="add",
                               seasonal_periods=12, initialization_method="estimated").fit()
    return fit.forecast(H)

def sarima(y):
    fit = SARIMAX(y, order=(1, 0, 0), seasonal_order=(0, 1, 1, 12), trend="c").fit(disp=False)
    return fit.forecast(H)

def ensemble(y):
    return np.mean([seasonal_trend(y), holt_winters(y), sarima(y)], axis=0)

MODELS = {"Seasonal naive": seasonal_naive, "Seasonal means + trend": seasonal_trend,
          "Holt-Winters (damped)": holt_winters, "SARIMA(1,0,0)(0,1,1)12": sarima,
          "Ensemble (trend, HW, SARIMA)": ensemble}

# ------------------------------------------------------------
# 3. Backtest: train up to year-1, predict the 12 months of year
# ------------------------------------------------------------
bt = []
for sid, s in series.items():
    for year in BACKTEST_YEARS:
        train = s[s.index // 100 < year].to_numpy()
        test = s[s.index // 100 == year]
        for mname, f in MODELS.items():
            pred = f(train)
            bt.append(pd.DataFrame({"Unit": sid[0], "Key": sid[1], "AreaScope": sid[2], "Series": names[sid],
                                    "Model": mname, "TestYear": year, "DateKey": test.index,
                                    "Observed": test.to_numpy(), "Predicted": pred}))
bt = pd.concat(bt, ignore_index=True)
bt["Error"] = bt.Predicted - bt.Observed

summary = (bt.groupby("Model")
           .agg(MAE=("Error", lambda e: e.abs().mean()), RMSE=("Error", lambda e: np.sqrt((e ** 2).mean())),
                Bias=("Error", "mean"),
                MAPE_pct=("Error", lambda e: 100 * (e.abs() / bt.loc[e.index, "Observed"]).mean()))
           .reset_index())
by_year = bt.groupby(["Model", "TestYear"]).Error.apply(lambda e: e.abs().mean()).unstack()
by_year.columns = [f"MAE_{c}" for c in by_year.columns]
summary = summary.merge(by_year, left_on="Model", right_index=True).sort_values("MAE")
best = summary.iloc[0].Model
summary["Selected"] = (summary.Model == best).astype(int)
summary.round(4).to_csv(OUT / "model_comparison.csv", index=False)
print("\n", summary.round(3).to_string(index=False))
print(f"\nSelected: {best} (MAE {summary.iloc[0].MAE:.2f} C over {len(series)} series x 2 backtest years)")

per_series = (bt[bt.Model == best].groupby(["Unit", "Series"])
              .agg(MAE=("Error", lambda e: e.abs().mean()), RMSE=("Error", lambda e: np.sqrt((e ** 2).mean())))
              .reset_index())
per_series.round(4).to_csv(OUT / "backtest_accuracy_by_series.csv", index=False)

# ------------------------------------------------------------
# 4. Forecast 2026 with the selected model, 95 % interval from
#    that series' backtest RMSE (same for every model, so fair)
# ------------------------------------------------------------
best_bt = bt[bt.Model == best]
rmse = best_bt.groupby("Series").Error.apply(lambda e: np.sqrt((e ** 2).mean()))   # series names are unique
fkeys = [FORECAST_YEAR * 100 + m for m in range(1, 13)]
rows = []
for sid, s in series.items():
    r = rmse[names[sid]]
    # backtest rows (2025 predicted from 2020-2024)
    b = best_bt[(best_bt.Series == names[sid]) & (best_bt.TestYear == 2025)]
    for dk, obs, pr in zip(b.DateKey, b.Observed, b.Predicted):
        rows.append((sid, int(dk), "Backtest", obs, pr, r))
    for dk, pr in zip(fkeys, MODELS[best](s.to_numpy())):
        rows.append((sid, dk, "Forecast", None, float(pr), r))

fc = pd.DataFrame([dict(Unit=sid[0], Key=sid[1], AreaScope=sid[2], Series=names[sid], DateKey=dk,
                        ForecastType=t, Model=best, ObservedLST_Celsius=obs,
                        ForecastLST_Celsius=round(pr, 4),
                        Lower95_Celsius=round(pr - Z95 * r, 4), Upper95_Celsius=round(pr + Z95 * r, 4),
                        HotMonthFlag=int(pr > thresholds[dk]))
                   for sid, dk, t, obs, pr, r in rows])
fc.to_csv(OUT / "forecasts.csv", index=False)

# ------------------------------------------------------------
# 5. Load
# ------------------------------------------------------------
def insert(table, df):
    cols = list(df.columns)
    vals = df.astype(object).where(df.notna(), None)
    con.executemany(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                    [tuple(v.item() if isinstance(v, np.generic) else v for v in r) for r in vals.itertuples(index=False)])

COLS = ["DateKey", "ForecastType", "Model", "ObservedLST_Celsius", "ForecastLST_Celsius",
        "Lower95_Celsius", "Upper95_Celsius", "HotMonthFlag"]
con.execute("DELETE FROM FactCentreLSTForecast"); con.execute("DELETE FROM FactEmirateLSTForecast")
insert("FactCentreLSTForecast", fc[fc.Unit == "Centre"].rename(columns={"Key": "UrbanCenterKey"})[["UrbanCenterKey"] + COLS])
insert("FactEmirateLSTForecast", fc[fc.Unit == "Emirate"].rename(columns={"Key": "EmirateKey"})[["EmirateKey", "AreaScope"] + COLS])
con.commit()

q = lambda sql: con.execute(sql).fetchone()[0]
n_c, n_e = sum(1 for s in series if s[0] == "Centre"), sum(1 for s in series if s[0] == "Emirate")
for name, ok, d in [
    ("Centre forecast rows = centres x 24", q("SELECT COUNT(*) FROM FactCentreLSTForecast") == n_c * 24,
     q("SELECT COUNT(*) FROM FactCentreLSTForecast")),
    ("Emirate forecast rows = series x 24", q("SELECT COUNT(*) FROM FactEmirateLSTForecast") == n_e * 24,
     q("SELECT COUNT(*) FROM FactEmirateLSTForecast")),
    ("Forecast rows only in forecast months",
     q("SELECT COUNT(*) FROM FactCentreLSTForecast f JOIN DimDate d USING (DateKey) "
       "WHERE (f.ForecastType = 'Forecast') <> (d.IsForecast = 1)") == 0, "0 expected"),
    ("Backtest observed = centre view",
     q("SELECT MAX(ABS(f.ObservedLST_Celsius - v.AvgLST_Celsius)) FROM FactCentreLSTForecast f "
       "JOIN vw_CentreMonthly v USING (DateKey, UrbanCenterKey) WHERE f.ForecastType = 'Backtest'") < 1e-9, "max diff 0"),
    ("No orphan foreign keys", len(con.execute("PRAGMA foreign_key_check").fetchall()) == 0, "0 expected"),
]:
    print(f"CHECK {name}: {d} -> {'PASSED' if ok else 'FAILED'}")

ann = (fc[fc.ForecastType == "Forecast"].groupby(["Unit", "Series"])
       .agg(Forecast2026_AvgLST=("ForecastLST_Celsius", "mean"), HotMonths2026=("HotMonthFlag", "sum")).reset_index())
obs25 = pd.DataFrame([dict(Series=names[sid], Observed2025_AvgLST=s[s.index // 100 == 2025].mean(),
                           Observed2020_25_AvgLST=s.mean()) for sid, s in series.items()])
ann = ann.merge(obs25, on="Series")
ann["Change_vs_2025"] = ann.Forecast2026_AvgLST - ann.Observed2025_AvgLST
ann.sort_values(["Unit", "Forecast2026_AvgLST"], ascending=[True, False]).round(3).to_csv(OUT / "forecast_2026_annual.csv", index=False)
print("\n", ann[ann.Unit == "Centre"].sort_values("Forecast2026_AvgLST", ascending=False).round(2).to_string(index=False))
con.close()

# ------------------------------------------------------------
# 6. Figures
# ------------------------------------------------------------
fig, ax = plt.subplots(figsize=(8, 3.6))
sm = summary.sort_values("MAE", ascending=False)
yy = np.arange(len(sm))
ax.barh(yy - 0.2, sm.MAE_2024, 0.4, label="Backtest 2024")
ax.barh(yy + 0.2, sm.MAE_2025, 0.4, label="Backtest 2025")
ax.set_yticks(yy, sm.Model); ax.set_xlabel("Mean absolute error (°C)")
ax.set_title(f"Forecast model comparison ({len(series)} series) - selected: {best}"); ax.legend(fontsize=8)
fig.tight_layout(); fig.savefig(OUT / "model_comparison.png", dpi=150); plt.close(fig)

show =[sid for sid in series if sid[0] == "Centre" and names[sid] in ("Dubai", "Abu Dhabi", "Al Ain", "Ras Al Khaimah")]
fig, axes = plt.subplots(len(show), 1, figsize=(11, 2.6 * len(show)), sharex=True)
for ax, sid in zip(np.atleast_1d(axes), show):
    s = series[sid]
    x = pd.to_datetime(s.index.astype(str), format="%Y%m")
    f = fc[(fc.Unit == "Centre") & (fc.Key == sid[1]) & (fc.ForecastType == "Forecast")]
    xf = pd.to_datetime(f.DateKey.astype(str), format="%Y%m")
    ax.plot(x, s.values, color="#444", lw=1.2, label="Observed 2020-2025")
    ax.plot(xf, f.ForecastLST_Celsius, color="#c4452f", lw=1.6, label=f"Forecast 2026 ({best})")
    ax.fill_between(xf, f.Lower95_Celsius, f.Upper95_Celsius, color="#c4452f", alpha=.18, label="95 % interval")
    ax.set_title(names[sid], fontsize=10, loc="left"); ax.set_ylabel("LST (°C)"); ax.grid(alpha=.3)
np.atleast_1d(axes)[0].legend(fontsize=8, loc="upper left", ncol=3)
fig.tight_layout(); fig.savefig(OUT / "forecast_2026_centres.png", dpi=150); plt.close(fig)
print("Outputs written to", OUT)
