# ============================================================
# 04. LOAD
# Creates the schema and views (01_create_schema.sql) and loads
# the staged tables: dimensions first, then the three facts,
# so every foreign key already exists when a fact row arrives.
# ============================================================
import shutil
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / "staging"
DB = ROOT / "warehouse" / "uae_heat_warehouse.db"
DB.parent.mkdir(exist_ok=True)
CHUNK = 200_000

LOAD_ORDER = ["DimDate", "DimEmirate", "DimUrbanCenter", "DimLandCover", "DimGridCell",
              "FactCellHeatMonthly", "FactPopulationExposure", "FactLandCover"]

if DB.exists():
    DB.unlink()                       # rebuild from scratch (drops old 6-fact tables too)
con = sqlite3.connect(DB)
con.execute("PRAGMA foreign_keys = ON")
con.executescript((ROOT / "scripts" / "01_create_schema.sql").read_text(encoding="utf-8"))

# Columns the schema declares but a later step fills in (not staged)
POST_LOAD = {"DimGridCell": {"HeatProfileCode", "HeatProfile"}}   # 06_cluster_heat_profiles.py
# Forecast tables (07_forecast_lst.py) and FactGreeningPlan
# (08_prescriptive_greening.py) are created empty here and filled after the load.

for name in LOAD_ORDER:
    df = pd.read_pickle(STAGE / f"{name}.pkl")
    cols = [r[1] for r in con.execute(f"PRAGMA table_info({name})")
            if r[1] not in POST_LOAD.get(name, set())]
    missing = set(cols) - set(df.columns)
    if missing:
        raise ValueError(f"{name}: staged table lacks {missing}")
    sql = f"INSERT INTO {name} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
    for start in range(0, len(df), CHUNK):
        part = df.iloc[start:start + CHUNK][cols]
        part = part.astype(object).where(part.notna(), None)
        con.executemany(sql, [tuple(v.item() if isinstance(v, np.generic) else v for v in r)
                              for r in part.itertuples(index=False)])
    con.commit()
    print(f"Loaded {name:24} {len(df):>10,} rows")

con.execute("ANALYZE")
# VACUUM needs a temporary copy of the whole file; on a freshly rebuilt
# database it reclaims little, so skip it when the disk is short of space.
if shutil.disk_usage(DB.parent).free > 2 * DB.stat().st_size:
    con.execute("VACUUM")
else:
    print("VACUUM skipped: not enough free disk space")
con.close()
print("Warehouse:", DB, f"({DB.stat().st_size / 1e6:.0f} MB)")
