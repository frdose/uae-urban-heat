# ============================================================
# Dimensional model diagram + data dictionary
# Reads the live warehouse (tables, columns, keys, row counts,
# example values) and writes:
#   docs/dimensional_model.png  - star-schema diagram, all 12 tables
#   docs/data_dictionary.csv    - one row per column
#   docs/dimensional_model.drawio - same diagram, editable in draw.io
# Run after run_pipeline.py.
# ============================================================
import csv
import sqlite3
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs"
con = sqlite3.connect(ROOT / "warehouse" / "uae_heat_warehouse.db")

# ------------------------------------------------------------
# Table metadata and column descriptions
# ------------------------------------------------------------
TABLES = {  # name: (kind, grain, loaded by)
    "DimDate": ("Dimension", "one calendar month (2020-01 to 2026-12) + 2020 baseline row", "03_transform"),
    "DimUrbanCenter": ("Dimension", "one GHSL UCDB urban centre + unknown member (-1)", "03_transform"),
    "DimEmirate": ("Dimension", "one emirate (geoBoundaries ADM1)", "03_transform"),
    "DimGridCell": ("Dimension", "one 1 km reference-grid cell in the study area", "03_transform; profile by 06_cluster"),
    "DimLandCover": ("Dimension", "one ESA WorldCover 2020 class", "03_transform"),
    "FactCellHeatMonthly": ("Fact", "one grid cell x one month, 2020-2025", "03_transform"),
    "FactPopulationExposure": ("Fact", "one grid cell, 2020 baseline", "03_transform"),
    "FactLandCover": ("Fact", "one grid cell x one land-cover class, 2020 snapshot", "03_transform"),
    "FactCentreLSTForecast": ("Analytics fact", "one urban centre x one month (2025 backtest, 2026 forecast)", "07_forecast_lst"),
    "FactEmirateLSTForecast": ("Analytics fact", "one emirate x area scope x one month (2025 backtest, 2026 forecast)", "07_forecast_lst"),
    "FactGreeningPlan": ("Analytics fact", "one profiled urban cell, 2020 baseline (recommended greening plan)", "08_prescriptive_greening"),
}
UNIT = {"Celsius": "°C"}
D = {
    ("DimDate", "DateKey"): "Month key YYYYMM; 202000 = 2020 annual baseline",
    ("DimDate", "MonthStartDate"): "First day of the month; NULL for the baseline row",
    ("DimDate", "Year"): "Calendar year, 2020-2026 (2026 = forecast months only)",
    ("DimDate", "MonthNumber"): "1-12; 0 for the baseline row",
    ("DimDate", "MonthName"): "January-December; '2020 baseline' for row 202000",
    ("DimDate", "Quarter"): "Q1-Q4; NULL for the baseline row",
    ("DimDate", "Season"): "UAE season: Winter Dec-Feb, Spring Mar-May, Summer Jun-Sep, Autumn Oct-Nov",
    ("DimDate", "YearMonth"): "Label YYYY-MM",
    ("DimDate", "IsCompleteYear"): "1 for 2020-2025 and the baseline row; 0 for 2026 forecast months",
    ("DimDate", "IsAnnualBaseline"): "1 only for row 202000",
    ("DimDate", "IsForecast"): "1 for the 12 forecast months of 2026, which hold no observed facts",
    ("DimDate", "HotMonthThreshold_Celsius"): "KPI 3 threshold: P90 of the six 2020-2025 UAE-wide means for this calendar month (°C)",
    ("DimEmirate", "EmirateKey"): "Surrogate key 1-7 (alphabetical)",
    ("DimEmirate", "EmirateName"): "geoBoundaries ADM1 name",
    ("DimEmirate", "ISOCode"): "ISO 3166-2 code (natural key)",
    ("DimEmirate", "PolygonAreaKm2"): "ADM1 polygon area (km²)",
    ("DimEmirate", "GridAreaKm2"): "Study-area 1 km cells assigned to the emirate (km²)",
    ("DimEmirate", "LandGridAreaKm2"): "Of those, cells with IsWaterCell = 0 (km²)",
    ("DimEmirate", "UrbanGridAreaKm2"): "Of those, cells inside urban centres (km²)",
    ("DimEmirate", "Population2020_GHSL"): "Sum of GHSL 2020 population in the emirate's cells",
    ("DimEmirate", "UrbanCentreCount"): "Urban centres whose main emirate this is",
    ("DimEmirate", "HasUrbanCentre"): "0 for Umm al-Quwain, else 1",
    ("DimUrbanCenter", "UrbanCenterKey"): "Surrogate key 1-16; -1 = Outside urban centres",
    ("DimUrbanCenter", "UrbanCenterID"): "UCDB ID_UC_G0 (natural key); NULL for -1",
    ("DimUrbanCenter", "UrbanCenterName"): "UCDB GC_UCN_MAI_2025",
    ("DimUrbanCenter", "ContainedLocalities"): "UCDB GC_UCN_LIS_2025",
    ("DimUrbanCenter", "UCDBCountry"): "UCDB GC_CNT_GAD_2025 (Oman for Al-Buraimi)",
    ("DimUrbanCenter", "UrbanAreaKm2"): "Polygon area within the study area (km²); density denominator",
    ("DimUrbanCenter", "GridAreaKm2"): "1 km cells assigned to the centre (km²); coverage denominator",
    ("DimUrbanCenter", "Population2020_GHSL"): "Sum of GHSL 2020 population",
    ("DimUrbanCenter", "PopulationSizeBand"): "Large / Medium / Small population tertile",
    ("DimUrbanCenter", "DensityBand"): "High / Medium / Low population-density tertile",
    ("DimUrbanCenter", "MainEmirateName"): "Emirate holding most of the centre's cells (text, not a key)",
    ("DimUrbanCenter", "EmiratesCovered"): "All emirates the centre spans",
    ("DimGridCell", "GridCellKey"): "Surrogate key",
    ("DimGridCell", "GridID"): "Natural key row_col on the reference raster",
    ("DimGridCell", "RowIndex"): "Raster row",
    ("DimGridCell", "ColIndex"): "Raster column",
    ("DimGridCell", "X_Mollweide"): "Cell-centre x, metres (ESRI:54009)",
    ("DimGridCell", "Y_Mollweide"): "Cell-centre y, metres (ESRI:54009)",
    ("DimGridCell", "Latitude"): "Cell-centre latitude, WGS84",
    ("DimGridCell", "Longitude"): "Cell-centre longitude, WGS84",
    ("DimGridCell", "AreaKm2"): "Cell area, always 1.0 km²",
    ("DimGridCell", "IsUrban"): "1 when the cell lies inside an urban centre (1,613 cells)",
    ("DimGridCell", "WaterFraction"): "WorldCover class 80 fraction, 0-1",
    ("DimGridCell", "IsWaterCell"): "1 when WaterFraction >= 0.5; excluded from all temperature measures",
    ("DimGridCell", "HeatProfileCode"): "Heat profile 1-4 (hottest first); 0 = urban cell without 2020 LST; -1 = non-urban",
    ("DimGridCell", "HeatProfile"): "Heat-profile label, e.g. P1 Hot dense built-up",
    ("DimLandCover", "LandCoverKey"): "Surrogate key",
    ("DimLandCover", "ClassCode"): "ESA WorldCover class code (natural key)",
    ("DimLandCover", "ClassName"): "WorldCover class name",
    ("DimLandCover", "ClassCategory"): "Grouping: Vegetation, Built-up, Bare, Water, ...",
    ("DimLandCover", "IsVegetation"): "1 for classes 10, 20, 30, 95 (KPI 8)",
    ("DimLandCover", "IsTree"): "1 for class 10 (KPI 9)",
    ("DimLandCover", "IsBuiltUp"): "1 for class 50 (KPI 7)",
}
FACT = {
    "DateKey": "Month or baseline key (DimDate)",
    "GridCellKey": "1 km cell (DimGridCell)",
    "UrbanCenterKey": "Containing urban centre, or -1 (DimUrbanCenter)",
    "EmirateKey": "Emirate of the cell or series (DimEmirate)",
    "LandCoverKey": "WorldCover class (DimLandCover)",
}
D.update({
    ("FactCellHeatMonthly", "LST_Sum"): "Sum of the cell's valid 8-day daytime LST values in the month (°C); additive",
    ("FactCellHeatMonthly", "ValidObs"): "Number of valid 8-day LST values behind LST_Sum; additive. Avg LST = SUM(LST_Sum)/SUM(ValidObs)",
    ("FactPopulationExposure", "Population_2020"): "GHSL 2020 population summed into the cell; additive",
    ("FactPopulationExposure", "MeanLST_2020"): "Mean of valid 2020 LST composites (°C); NULL for water cells; non-additive",
    ("FactPopulationExposure", "ValidComposites_2020"): "Valid 2020 composites for the cell",
    ("FactPopulationExposure", "HighTemperatureFlag"): "1 when MeanLST_2020 >= 42.85 °C hot-cell threshold; NULL if < 12 composites or water",
    ("FactPopulationExposure", "PopulationInHotCell"): "Population_2020 if hot, else 0 (KPI 4); additive",
    ("FactLandCover", "LandCoverFraction"): "Share of the cell in the class, 0-1; semi-additive (sums to 1 within a cell)",
    ("FactLandCover", "LandAreaKm2"): "LandCoverFraction x 1 km²; additive; basis of coverage KPIs",
    ("FactEmirateLSTForecast", "AreaScope"): "All land or Urban",
    ("FactGreeningPlan", "VegetationAddedPP"): "New vegetation the plan gives the cell, % of cell area (0 = not in the plan)",
    ("FactGreeningPlan", "ObservedLST_2020"): "Observed 2020 average LST (°C)",
    ("FactGreeningPlan", "PredictedChange_Celsius"): "Model(with plan) - model(2020), °C; never positive",
    ("FactGreeningPlan", "PlannedLST_2020"): "ObservedLST_2020 + PredictedChange_Celsius (°C)",
    ("FactGreeningPlan", "Population_2020"): "GHSL 2020 population of the cell",
    ("FactGreeningPlan", "HighTemperatureFlag"): "1 when PlannedLST_2020 >= 42.85 °C; same rule as FactPopulationExposure",
    ("FactGreeningPlan", "PopulationInHotCell"): "Population_2020 if still hot after the plan, else 0 (KPI 15)",
    ("FactGreeningPlan", "PersonDegreesCooled"): "Population_2020 x LST reduction; additive (KPI 16)",
})
for t in ("FactCentreLSTForecast", "FactEmirateLSTForecast"):
    D.update({
        (t, "ForecastType"): "Backtest (2025, from 2020-2024) or Forecast (2026, from 2020-2025)",
        (t, "Model"): "Selected forecasting model",
        (t, "ObservedLST_Celsius"): "Observed monthly mean LST (°C); NULL for 2026",
        (t, "ForecastLST_Celsius"): "Forecast monthly mean LST (°C)",
        (t, "Lower95_Celsius"): "Lower 95% bound: forecast - 1.96 x backtest RMSE (°C)",
        (t, "Upper95_Celsius"): "Upper 95% bound: forecast + 1.96 x backtest RMSE (°C)",
        (t, "HotMonthFlag"): "1 when the forecast exceeds DimDate.HotMonthThreshold_Celsius",
    })
POST_LOAD = {("DimGridCell", "HeatProfileCode"), ("DimGridCell", "HeatProfile"), ("DimDate", "IsForecast")}

# ------------------------------------------------------------
# Read the schema from the database
# ------------------------------------------------------------
schema, rows_out = {}, []
for t, (kind, grain, by) in TABLES.items():
    fks = {r[3]: r[2] for r in con.execute(f"PRAGMA foreign_key_list({t})")}
    n = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    cols = []
    for _, name, typ, notnull, _, pk in con.execute(f"PRAGMA table_info({t})"):
        key = ", ".join(k for k in (("PK" if pk else ""), (f"FK > {fks[name]}" if name in fks else "")) if k)
        nulls = con.execute(f"SELECT COUNT(*) FROM {t} WHERE {name} IS NULL").fetchone()[0]
        nn = n - nulls          # example = the middle non-null value in key order (a typical row)
        ex = con.execute(f"SELECT {name} FROM {t} WHERE {name} IS NOT NULL "
                         f"ORDER BY rowid LIMIT 1 OFFSET {nn // 2}").fetchone()
        ex = ex[0] if ex else ""
        if isinstance(ex, float):
            ex = f"{ex:,.4g}" if abs(ex) < 1e5 else f"{ex:,.0f}"
        desc = D.get((t, name)) or FACT.get(name, "")
        if not desc:
            raise KeyError(f"no description for {t}.{name}")
        cols.append(dict(name=name, type=typ, pk=bool(pk), fk=fks.get(name), post=(t, name) in POST_LOAD))
        rows_out.append({"Table": t, "TableType": kind, "Grain": grain, "Rows": n, "Column": name,
                         "DataType": typ, "Key": key, "Nullable": "Yes" if nulls else "No",
                         "Description": desc, "ExampleValue": ex, "LoadedBy": by})
    schema[t] = dict(kind=kind, rows=n, cols=cols)

with open(OUT / "data_dictionary.csv", "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=list(rows_out[0]))
    w.writeheader(); w.writerows(rows_out)
print(f"data_dictionary.csv: {len(rows_out)} columns in {len(schema)} tables")

# ------------------------------------------------------------
# Diagram (drawn at print size: 6.5 in wide, portrait page)
# Facts in the middle column, dimensions on both sides, so every
# link runs sideways from a foreign-key row to the primary-key
# row it references, through an empty channel between columns.
# ------------------------------------------------------------
from xml.sax.saxutils import escape

COLORS = {"Fact": "#1F4E79", "Dimension": "#2E7D6B", "Analytics fact": "#C55A11", "Analytics dimension": "#C55A11"}
FILL = {"Fact": "#EEF3F8", "Dimension": "#EEF6F3", "Analytics fact": "#FBF0E8", "Analytics dimension": "#FBF0E8"}
EDGE = {"FactCellHeatMonthly": "#257de0", "FactPopulationExposure": "#6a4ce2", "FactLandCover": "#008a17",
        "FactGreeningPlan": "#e24d8b", "FactCentreLSTForecast": "#f47230", "FactEmirateLSTForecast": "#d28e05"}
MIDDLE = ["FactCellHeatMonthly", "FactPopulationExposure", "FactLandCover",
          "FactGreeningPlan", "FactCentreLSTForecast", "FactEmirateLSTForecast"]
LEFT = ["DimDate", "DimGridCell", "DimLandCover"]
RIGHT = ["DimUrbanCenter", "DimEmirate"]
links = [(f, c["name"], c["fk"]) for f in MIDDLE for c in schema[f]["cols"] if c["fk"]]
pk_of = {t: next(c["name"] for c in schema[t]["cols"] if c["pk"]) for t in LEFT + RIGHT}


def layout(boxw, head, row, gap, top, width):
    """Return {table: (x0, y0, h)} for the three-column layout (y grows downward)."""
    pos, chan = {}, (width - 3 * boxw) / 2
    y = top
    for t in MIDDLE:
        h = head + row * len(schema[t]["cols"])
        pos[t] = (boxw + chan, y, h); y += h + gap
    total = y - gap - top
    for x0, col in ((0, LEFT), (2 * (boxw + chan), RIGHT)):
        # put each dimension's PK row at the mean height of the FK rows that reference it,
        # then push boxes apart (top to bottom) so they never overlap, and keep them on the page
        want = {}
        for t in col:
            ys = [row_y(pos, f, c, head, row) for f, c, d in links if d == t]
            want[t] = sum(ys) / len(ys) - head - row / 2
        order = sorted(col, key=lambda t: want[t])
        hs = {t: head + row * len(schema[t]["cols"]) for t in col}
        yy, placed = top, {}
        for t in order:
            yy = max(yy, want[t]); placed[t] = yy; yy += hs[t] + gap
        over = (yy - gap) - (top + total)
        if over > 0:
            for t in reversed(order):
                placed[t] = min(placed[t], top + total - hs[t]) if t == order[-1] else min(placed[t], nxt - gap - hs[t])
                nxt = placed[t]
        for t in col:
            pos[t] = (x0, placed[t], hs[t])
    return pos, top + total


def row_y(pos, t, col, head, row):
    i = [c["name"] for c in schema[t]["cols"]].index(col)
    return pos[t][1] + head + row * (i + 0.5)


# ---- PNG ---------------------------------------------------------------
W, BOXW, HEAD, ROW, FS = 6.5, 1.55, 0.16, 0.1, 5.3
pos, bottom = layout(BOXW, HEAD, ROW, 0.14, 0.64, W)
H = bottom + 0.32
fig = plt.figure(figsize=(W, H))
ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(-0.04, W + 0.04); ax.set_ylim(H, -0.02); ax.axis("off")
for t, (x0, y0, h) in pos.items():
    kind = schema[t]["kind"]
    ax.add_patch(Rectangle((x0, y0), BOXW, h, fc=FILL[kind], ec=COLORS[kind], lw=0.8, zorder=3))
    ax.add_patch(Rectangle((x0, y0), BOXW, HEAD, fc=COLORS[kind], ec=COLORS[kind], lw=0.8, zorder=3))
    ax.text(x0 + 0.05, y0 + HEAD / 2, t, color="white", fontsize=FS + 0.6, weight="bold", va="center", zorder=4)
    ax.text(x0 + BOXW - 0.04, y0 + HEAD / 2, f"{schema[t]['rows']:,}", color="white", fontsize=FS - 1,
            va="center", ha="right", zorder=4)
    for i, c in enumerate(schema[t]["cols"]):
        yy = y0 + HEAD + ROW * (i + 0.5)
        tag = "PK FK" if c["pk"] and c["fk"] else "PK" if c["pk"] else "FK" if c["fk"] else ""
        ax.text(x0 + 0.04, yy, tag, fontsize=FS - 1.6, weight="bold", color=COLORS[kind], va="center", zorder=4)
        ax.text(x0 + 0.27, yy, c["name"] + (" *" if c["post"] else ""), fontsize=FS, va="center", zorder=4,
                color="#C55A11" if c["post"] else "#191919", style="italic" if c["post"] else "normal",
                weight="bold" if c["pk"] else "normal")

STUB = 0.07
for f, col, dim in links:
    fx0, _, _ = pos[f]; dx0, _, _ = pos[dim]
    y1, y2 = row_y(pos, f, col, HEAD, ROW), row_y(pos, dim, pk_of[dim], HEAD, ROW)
    if dim in LEFT:                    # leave the fact's left side, enter the dimension's right side
        x1, x2, s1, s2 = fx0, dx0 + BOXW, fx0 - STUB, dx0 + BOXW + STUB
    else:
        x1, x2, s1, s2 = fx0 + BOXW, dx0, fx0 + BOXW + STUB, dx0 - STUB
    ax.plot([x1, s1, s2], [y1, y1, y2], color=EDGE[f], lw=0.75, zorder=2, solid_joinstyle="round")
    ax.annotate("", xy=(x2, y2), xytext=(s2, y2), zorder=5,
                arrowprops=dict(arrowstyle="-|>,head_length=0.35,head_width=0.18", color=EDGE[f], lw=0.75,
                                shrinkA=0, shrinkB=0))
    lx = x1 - 0.045 if dim in LEFT else x1 + 0.045
    ax.text(lx, y1 - 0.035, "N", fontsize=4.6, weight="bold", color=EDGE[f], ha="center", va="center", zorder=6)
for dim in LEFT + RIGHT:                 # one "1" at each referenced primary key
    dx0, _, _ = pos[dim]; y2 = row_y(pos, dim, pk_of[dim], HEAD, ROW)
    lx = dx0 + BOXW + 0.05 if dim in LEFT else dx0 - 0.05
    ax.text(lx, y2 - 0.045, "1", fontsize=4.8, weight="bold", color="#333333", ha="center", va="center", zorder=6)

ax.text(0, 0.16, "UAE Urban Heat warehouse: dimensional model", fontsize=9, weight="bold", va="center")
ax.text(0, 0.37, "Pure star: 6 facts (middle) and 5 dimensions (sides). Each arrow runs from a foreign key (FK) to the "
        "primary key (PK) it references.\nCardinality N:1 = many fact rows to one dimension row. Row counts in headers.",
        fontsize=5.6, color="#555555", va="center", linespacing=1.4)
ly = H - 0.13
for lx, kind, label in [(0, "Fact", "Core fact"), (1.0, "Dimension", "Dimension (conformed)"),
                        (2.45, "Analytics fact", "Analytics fact (steps 07-08)")]:
    ax.add_patch(Rectangle((lx, ly - 0.05), 0.14, 0.1, fc=COLORS[kind], ec=COLORS[kind]))
    ax.text(lx + 0.19, ly, label, fontsize=5.4, va="center")
ax.text(4.75, ly, "* column added for the analytics", fontsize=5.4, va="center", color="#C55A11", style="italic")
fig.savefig(OUT / "dimensional_model.png", dpi=300)
print("dimensional_model.png:", f"{W} x {H:.2f} in")

# ---- draw.io (editable; links attached to the FK and PK rows) ----------
DW, DHEAD, DROW = 260, 30, 20
dpos, dbottom = layout(DW, DHEAD, DROW, 30, 70, 3 * DW + 2 * 230)
cells, rid = [], {}
for t, (x0, y0, h) in dpos.items():
    kind, tid = schema[t]["kind"], f"t_{t}"
    style = (f"swimlane;fontStyle=1;childLayout=stackLayout;horizontal=1;startSize={DHEAD};horizontalStack=0;"
             f"resizeParent=1;resizeParentMax=0;resizeLast=0;collapsible=0;marginBottom=0;html=1;fontSize=12;"
             f"fillColor={COLORS[kind]};fontColor=#FFFFFF;strokeColor={COLORS[kind]};swimlaneFillColor={FILL[kind]};")
    cells.append(f'<mxCell id="{tid}" value="{escape(t)} ({schema[t]["rows"]:,})" style="{style}" vertex="1" '
                 f'parent="1"><mxGeometry x="{40 + x0}" y="{y0}" width="{DW}" height="{h}" as="geometry"/></mxCell>')
    for i, c in enumerate(schema[t]["cols"]):
        tag = "PK FK" if c["pk"] and c["fk"] else "PK" if c["pk"] else "FK" if c["fk"] else ""
        name = f"<b>{c['name']}</b>" if c["pk"] else c["name"]
        if c["post"]:
            name = f'<i><font color="#C55A11">{c["name"]} *</font></i>'
        tagh = f'<font color="{COLORS[kind]}" style="font-size:9px"><b>{tag}</b></font>' if tag else ""
        html = (f'<table style="width:100%;font-size:11px"><tr><td style="width:38px">{tagh}</td><td>{name}</td>'
                f'<td style="text-align:right;color:#777777">{c["type"]}</td></tr></table>')
        rstyle = ("text;html=1;strokeColor=none;fillColor=none;align=left;verticalAlign=middle;spacingLeft=4;"
                  "spacingRight=4;overflow=hidden;rotatable=0;points=[[0,0.5],[1,0.5]];portConstraint=eastwest;")
        rid[(t, c["name"])] = f"{tid}_{i}"
        cells.append(f'<mxCell id="{tid}_{i}" value="{escape(html, {chr(34): "&quot;"})}" style="{rstyle}" '
                     f'vertex="1" parent="{tid}"><mxGeometry y="{DHEAD + i * DROW}" width="{DW}" height="{DROW}" '
                     f'as="geometry"/></mxCell>')
for n, (f, col, dim) in enumerate(links):
    cells.append(f'<mxCell id="e{n}" style="edgeStyle=entityRelationEdgeStyle;html=1;endArrow=block;endSize=6;'
                 f'startArrow=none;endFill=1;strokeColor={EDGE[f]};strokeWidth=1.5;" edge="1" '
                 f'parent="1" source="{rid[(f, col)]}" target="{rid[(dim, pk_of[dim])]}">'
                 f'<mxGeometry relative="1" as="geometry"/></mxCell>')
    for suffix, label, xpos in (("n", "N", -0.75), ("one", "1", 0.75)):
        cells.append(f'<mxCell id="e{n}{suffix}" value="{label}" style="edgeLabel;html=1;align=center;'
                     f'verticalAlign=middle;resizable=0;points=[];fontSize=11;fontStyle=1;fontColor={EDGE[f]};" '
                     f'vertex="1" connectable="0" parent="e{n}"><mxGeometry x="{xpos}" y="-8" relative="1" '
                     f'as="geometry"><mxPoint as="offset"/></mxGeometry></mxCell>')
cells.append('<mxCell id="title" value="&lt;b&gt;UAE Urban Heat warehouse: dimensional model&lt;/b&gt;&lt;br&gt;'
             'Pure star: 6 facts (middle; blue = core, orange = analytics) and 5 dimensions (sides). Each arrow runs '
             'from a foreign key to the primary key it references; cardinality N:1. * = column added for the analytics." '
             'style="text;html=1;align=left;verticalAlign=top;fontSize=13;" vertex="1" parent="1">'
             '<mxGeometry x="40" y="5" width="1200" height="50" as="geometry"/></mxCell>')
xml = ('<mxfile host="app.diagrams.net"><diagram id="model" name="Dimensional model">'
       f'<mxGraphModel dx="1400" dy="900" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" '
       f'fold="1" page="1" pageScale="1" pageWidth="1340" pageHeight="{int(dbottom) + 60}" math="0" shadow="0">'
       '<root><mxCell id="0"/><mxCell id="1" parent="0"/>' + "".join(cells) + "</root></mxGraphModel></diagram></mxfile>")
(OUT / "dimensional_model.drawio").write_text(xml, encoding="utf-8")
import xml.etree.ElementTree as ET
ET.fromstring(xml)   # fails loudly if the XML is malformed
print("dimensional_model.drawio:", len(schema), "tables,", len(links), "FK -> PK links")
