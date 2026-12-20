-- ============================================================
-- UAE Urban Heat Warehouse - star schema (SQLite)
-- Requirement 3, section 10.
-- 5 dimensions, 3 atomic fact tables, 4 reporting views.
-- Urban centres and emirates are dimensions; every KPI for
-- either unit is aggregated from the cell-level facts.
-- Pure star: only fact tables hold foreign keys; dimensions
-- never reference each other.
-- ============================================================
PRAGMA foreign_keys = ON;

DROP VIEW IF EXISTS vw_CentreGreeningPlan;
DROP VIEW IF EXISTS vw_EmirateProfile2020;
DROP VIEW IF EXISTS vw_CentreProfile2020;
DROP VIEW IF EXISTS vw_EmirateMonthly;
DROP VIEW IF EXISTS vw_CentreMonthly;
DROP TABLE IF EXISTS FactEmirateLSTForecast;
DROP TABLE IF EXISTS FactCentreLSTForecast;
DROP TABLE IF EXISTS FactGreeningPlan;
DROP TABLE IF EXISTS FactLandCover;
DROP TABLE IF EXISTS FactPopulationExposure;
DROP TABLE IF EXISTS FactCellHeatMonthly;
DROP TABLE IF EXISTS DimLandCover;
DROP TABLE IF EXISTS DimGridCell;
DROP TABLE IF EXISTS DimUrbanCenter;
DROP TABLE IF EXISTS DimEmirate;
DROP TABLE IF EXISTS DimDate;

-- ------------------------------------------------------------
-- Dimensions
-- ------------------------------------------------------------
CREATE TABLE DimDate (
  DateKey                   INTEGER PRIMARY KEY,   -- YYYYMM; 202000 = 2020 baseline
  MonthStartDate            TEXT,
  Year                      INTEGER NOT NULL,
  MonthNumber               INTEGER NOT NULL,      -- 0 for baseline row
  MonthName                 TEXT    NOT NULL,
  Quarter                   TEXT,
  Season                    TEXT,
  YearMonth                 TEXT,
  IsCompleteYear            INTEGER NOT NULL CHECK (IsCompleteYear IN (0,1)),
  IsAnnualBaseline          INTEGER NOT NULL CHECK (IsAnnualBaseline IN (0,1)),
  IsForecast                INTEGER NOT NULL CHECK (IsForecast IN (0,1)),  -- 1 = 2026 forecast month, no observations
  HotMonthThreshold_Celsius REAL                   -- P90 of the six UAE-wide means for this calendar month
);

CREATE TABLE DimEmirate (
  EmirateKey          INTEGER PRIMARY KEY,
  EmirateName         TEXT NOT NULL,
  ISOCode             TEXT NOT NULL UNIQUE,
  PolygonAreaKm2      REAL,
  GridAreaKm2         REAL,
  LandGridAreaKm2     REAL,
  UrbanGridAreaKm2    REAL,
  Population2020_GHSL REAL,
  UrbanCentreCount    INTEGER,
  HasUrbanCentre      INTEGER NOT NULL CHECK (HasUrbanCentre IN (0,1))
);

CREATE TABLE DimUrbanCenter (
  UrbanCenterKey      INTEGER PRIMARY KEY,  -- -1 = Outside urban centres
  UrbanCenterID       TEXT,
  UrbanCenterName     TEXT NOT NULL,
  ContainedLocalities TEXT,
  UCDBCountry         TEXT,
  UrbanAreaKm2        REAL,
  GridAreaKm2         REAL,
  Population2020_GHSL REAL,
  PopulationSizeBand  TEXT,
  DensityBand         TEXT,
  MainEmirateName     TEXT,                 -- emirate holding most of the centre's cells (descriptive, not a key)
  EmiratesCovered     TEXT
);

CREATE TABLE DimGridCell (
  GridCellKey    INTEGER PRIMARY KEY,
  GridID         TEXT    NOT NULL UNIQUE,
  RowIndex       INTEGER NOT NULL,
  ColIndex       INTEGER NOT NULL,
  X_Mollweide    REAL,
  Y_Mollweide    REAL,
  Latitude       REAL,
  Longitude      REAL,
  AreaKm2        REAL    NOT NULL DEFAULT 1.0,
  IsUrban       INTEGER NOT NULL CHECK (IsUrban IN (0,1)),
  WaterFraction  REAL,
  IsWaterCell    INTEGER NOT NULL CHECK (IsWaterCell IN (0,1)),
  -- Filled after the load by 06_cluster_heat_profiles.py (NULL until then):
  -- 1..k = heat profile (hottest first), 0 = urban cell without 2020 LST, -1 = non-urban
  HeatProfileCode INTEGER CHECK (HeatProfileCode >= -1),
  HeatProfile     TEXT
);

CREATE TABLE DimLandCover (
  LandCoverKey  INTEGER PRIMARY KEY,
  ClassCode     INTEGER NOT NULL UNIQUE,
  ClassName     TEXT    NOT NULL,
  ClassCategory TEXT,
  IsVegetation  INTEGER NOT NULL CHECK (IsVegetation IN (0,1)),
  IsTree        INTEGER NOT NULL CHECK (IsTree IN (0,1)),
  IsBuiltUp     INTEGER NOT NULL CHECK (IsBuiltUp IN (0,1))
);

-- ------------------------------------------------------------
-- Facts (atomic, cell level)
-- ------------------------------------------------------------
-- One row per non-water grid cell per month with >= 1 valid LST value.
CREATE TABLE FactCellHeatMonthly (
  DateKey        INTEGER NOT NULL REFERENCES DimDate(DateKey),
  GridCellKey    INTEGER NOT NULL REFERENCES DimGridCell(GridCellKey),
  UrbanCenterKey INTEGER NOT NULL REFERENCES DimUrbanCenter(UrbanCenterKey),
  EmirateKey     INTEGER NOT NULL REFERENCES DimEmirate(EmirateKey),
  LST_Sum        REAL    NOT NULL,   -- sum of valid 8-day LST values (degC)
  ValidObs       INTEGER NOT NULL,   -- number of valid 8-day LST values
  PRIMARY KEY (GridCellKey, DateKey)
);
CREATE INDEX ix_cellheat_centre  ON FactCellHeatMonthly (UrbanCenterKey, DateKey);
CREATE INDEX ix_cellheat_emirate ON FactCellHeatMonthly (EmirateKey, DateKey);

CREATE TABLE FactPopulationExposure (
  GridCellKey          INTEGER NOT NULL REFERENCES DimGridCell(GridCellKey),
  UrbanCenterKey       INTEGER NOT NULL REFERENCES DimUrbanCenter(UrbanCenterKey),
  EmirateKey           INTEGER NOT NULL REFERENCES DimEmirate(EmirateKey),
  DateKey              INTEGER NOT NULL REFERENCES DimDate(DateKey),
  Population_2020      REAL,
  MeanLST_2020         REAL,
  ValidComposites_2020 INTEGER,
  HighTemperatureFlag  INTEGER CHECK (HighTemperatureFlag IN (0,1)),
  PopulationInHotCell  REAL,
  PRIMARY KEY (GridCellKey, DateKey)
);

CREATE TABLE FactLandCover (
  GridCellKey       INTEGER NOT NULL REFERENCES DimGridCell(GridCellKey),
  UrbanCenterKey    INTEGER NOT NULL REFERENCES DimUrbanCenter(UrbanCenterKey),
  EmirateKey        INTEGER NOT NULL REFERENCES DimEmirate(EmirateKey),
  LandCoverKey      INTEGER NOT NULL REFERENCES DimLandCover(LandCoverKey),
  DateKey           INTEGER NOT NULL REFERENCES DimDate(DateKey),
  LandCoverFraction REAL    NOT NULL CHECK (LandCoverFraction BETWEEN 0 AND 1),
  LandAreaKm2       REAL    NOT NULL,
  PRIMARY KEY (GridCellKey, LandCoverKey, DateKey)
);

-- ------------------------------------------------------------
-- Forecasts (filled after the load by 07_forecast_lst.py)
-- 'Backtest' rows = 2025 predicted from 2020-2024 (observed kept for
-- comparison); 'Forecast' rows = 2026 predicted from 2020-2025.
-- ------------------------------------------------------------
CREATE TABLE FactCentreLSTForecast (
  DateKey             INTEGER NOT NULL REFERENCES DimDate(DateKey),
  UrbanCenterKey      INTEGER NOT NULL REFERENCES DimUrbanCenter(UrbanCenterKey),
  ForecastType        TEXT    NOT NULL CHECK (ForecastType IN ('Backtest','Forecast')),
  Model               TEXT    NOT NULL,
  ObservedLST_Celsius REAL,              -- NULL for forecast months
  ForecastLST_Celsius REAL    NOT NULL,
  Lower95_Celsius     REAL    NOT NULL,
  Upper95_Celsius     REAL    NOT NULL,
  HotMonthFlag        INTEGER NOT NULL CHECK (HotMonthFlag IN (0,1)),  -- forecast > DimDate threshold
  PRIMARY KEY (DateKey, UrbanCenterKey)
);

CREATE TABLE FactEmirateLSTForecast (
  DateKey             INTEGER NOT NULL REFERENCES DimDate(DateKey),
  EmirateKey          INTEGER NOT NULL REFERENCES DimEmirate(EmirateKey),
  AreaScope           TEXT    NOT NULL CHECK (AreaScope IN ('All land','Urban')),
  ForecastType        TEXT    NOT NULL CHECK (ForecastType IN ('Backtest','Forecast')),
  Model               TEXT    NOT NULL,
  ObservedLST_Celsius REAL,
  ForecastLST_Celsius REAL    NOT NULL,
  Lower95_Celsius     REAL    NOT NULL,
  Upper95_Celsius     REAL    NOT NULL,
  HotMonthFlag        INTEGER NOT NULL CHECK (HotMonthFlag IN (0,1)),
  PRIMARY KEY (DateKey, EmirateKey, AreaScope)
);

-- ------------------------------------------------------------
-- Prescriptive analysis (filled after the load by 08_prescriptive_greening.py)
-- ------------------------------------------------------------
-- Recommended greening plan: one row per profiled urban cell (2020 baseline).
CREATE TABLE FactGreeningPlan (
  GridCellKey             INTEGER NOT NULL PRIMARY KEY REFERENCES DimGridCell(GridCellKey),
  UrbanCenterKey          INTEGER NOT NULL REFERENCES DimUrbanCenter(UrbanCenterKey),
  EmirateKey              INTEGER NOT NULL REFERENCES DimEmirate(EmirateKey),
  DateKey                 INTEGER NOT NULL REFERENCES DimDate(DateKey),
  VegetationAddedPP       REAL NOT NULL,    -- new vegetation, % of the cell (0 = not in the plan)
  ObservedLST_2020        REAL NOT NULL,    -- degC, from FactCellHeatMonthly
  PredictedChange_Celsius REAL NOT NULL,    -- model(with plan) - model(2020)
  PlannedLST_2020         REAL NOT NULL,    -- observed + predicted change
  Population_2020         REAL NOT NULL,
  HighTemperatureFlag     INTEGER CHECK (HighTemperatureFlag IN (0,1)),  -- after the plan
  PopulationInHotCell     REAL NOT NULL,    -- after the plan
  PersonDegreesCooled     REAL NOT NULL     -- Population_2020 x LST reduction
);

-- ------------------------------------------------------------
-- Reporting views (computed on query, nothing stored)
-- ------------------------------------------------------------
-- Monthly LST and hot-month flag per urban centre (KPI 1, 3)
CREATE VIEW vw_CentreMonthly AS
SELECT f.DateKey, f.UrbanCenterKey,
       SUM(f.LST_Sum) / SUM(f.ValidObs)                                AS AvgLST_Celsius,
       SUM(f.ValidObs)                                                 AS ValidObs,
       d.HotMonthThreshold_Celsius,
       CASE WHEN SUM(f.LST_Sum) / SUM(f.ValidObs) > d.HotMonthThreshold_Celsius
            THEN 1 ELSE 0 END                                          AS HotMonthFlag
FROM FactCellHeatMonthly f JOIN DimDate d USING (DateKey)
WHERE f.UrbanCenterKey > 0
GROUP BY f.DateKey, f.UrbanCenterKey;

-- Monthly LST and hot-month flag per emirate, two area scopes
CREATE VIEW vw_EmirateMonthly AS
WITH scoped AS (
  SELECT DateKey, EmirateKey, 'All land' AS AreaScope, LST_Sum, ValidObs FROM FactCellHeatMonthly
  UNION ALL
  SELECT DateKey, EmirateKey, 'Urban', LST_Sum, ValidObs FROM FactCellHeatMonthly WHERE UrbanCenterKey > 0
)
SELECT s.DateKey, s.EmirateKey, s.AreaScope,
       SUM(s.LST_Sum) / SUM(s.ValidObs)                                AS AvgLST_Celsius,
       SUM(s.ValidObs)                                                 AS ValidObs,
       d.HotMonthThreshold_Celsius,
       CASE WHEN SUM(s.LST_Sum) / SUM(s.ValidObs) > d.HotMonthThreshold_Celsius
            THEN 1 ELSE 0 END                                          AS HotMonthFlag
FROM scoped s JOIN DimDate d USING (DateKey)
GROUP BY s.DateKey, s.EmirateKey, s.AreaScope;

-- 2020 KPI profile and heat-priority score per urban centre (KPI 1, 4-10)
CREATE VIEW vw_CentreProfile2020 AS
WITH lst AS (
  SELECT UrbanCenterKey, SUM(LST_Sum) / SUM(ValidObs) AS AvgLST_2020
  FROM FactCellHeatMonthly WHERE DateKey BETWEEN 202001 AND 202012 AND UrbanCenterKey > 0
  GROUP BY UrbanCenterKey),
pop AS (
  SELECT UrbanCenterKey, SUM(Population_2020) AS TotalPopulation_2020,
         SUM(PopulationInHotCell) AS PopulationInHotCells,
         SUM(CASE WHEN HighTemperatureFlag IS NOT NULL THEN Population_2020 END) AS FlaggedPopulation
  FROM FactPopulationExposure WHERE UrbanCenterKey > 0 GROUP BY UrbanCenterKey),
lc AS (
  SELECT f.UrbanCenterKey,
         SUM(CASE WHEN l.IsBuiltUp = 1 THEN f.LandAreaKm2 ELSE 0 END)    AS BuiltKm2,
         SUM(CASE WHEN l.IsVegetation = 1 THEN f.LandAreaKm2 ELSE 0 END) AS VegKm2,
         SUM(CASE WHEN l.IsTree = 1 THEN f.LandAreaKm2 ELSE 0 END)       AS TreeKm2
  FROM FactLandCover f JOIN DimLandCover l USING (LandCoverKey)
  WHERE f.UrbanCenterKey > 0 GROUP BY f.UrbanCenterKey),
base AS (
  SELECT u.UrbanCenterKey, u.UrbanCenterName, u.MainEmirateName, lst.AvgLST_2020,
         pop.TotalPopulation_2020, pop.PopulationInHotCells,
         100.0 * pop.PopulationInHotCells / NULLIF(pop.FlaggedPopulation, 0) AS ExposureRatePct,
         pop.TotalPopulation_2020 / u.UrbanAreaKm2                           AS PopulationDensity,
         100.0 * lc.BuiltKm2 / u.GridAreaKm2                                 AS BuiltUpPct,
         100.0 * lc.VegKm2 / u.GridAreaKm2                                   AS VegetationPct,
         100.0 * lc.TreeKm2 / u.GridAreaKm2                                  AS TreePct
  FROM DimUrbanCenter u
  LEFT JOIN lst USING (UrbanCenterKey) LEFT JOIN pop USING (UrbanCenterKey) LEFT JOIN lc USING (UrbanCenterKey)
  WHERE u.UrbanCenterKey > 0),
norm AS (
  SELECT UrbanCenterKey,
         100.0 * (AvgLST_2020     - MIN(AvgLST_2020)     OVER ()) / NULLIF(MAX(AvgLST_2020)     OVER () - MIN(AvgLST_2020)     OVER (), 0) AS H_Norm,
         100.0 * (ExposureRatePct - MIN(ExposureRatePct) OVER ()) / NULLIF(MAX(ExposureRatePct) OVER () - MIN(ExposureRatePct) OVER (), 0) AS P_Norm,
         100.0 * (BuiltUpPct      - MIN(BuiltUpPct)      OVER ()) / NULLIF(MAX(BuiltUpPct)      OVER () - MIN(BuiltUpPct)      OVER (), 0) AS B_Norm,
         100.0 * (VegetationPct   - MIN(VegetationPct)   OVER ()) / NULLIF(MAX(VegetationPct)   OVER () - MIN(VegetationPct)   OVER (), 0) AS V_Norm
  FROM base
  WHERE AvgLST_2020 IS NOT NULL AND ExposureRatePct IS NOT NULL),
scored AS (
  SELECT UrbanCenterKey, H_Norm, P_Norm, B_Norm, V_Norm,
         0.35 * H_Norm AS H_Contribution, 0.30 * P_Norm AS P_Contribution,
         0.20 * B_Norm AS B_Contribution, 0.15 * (100 - V_Norm) AS V_Contribution
  FROM norm)
SELECT b.*, s.H_Norm, s.P_Norm, s.B_Norm, s.V_Norm,
       s.H_Contribution, s.P_Contribution, s.B_Contribution, s.V_Contribution,
       s.H_Contribution + s.P_Contribution + s.B_Contribution + s.V_Contribution AS HeatPriorityScore,
       CASE WHEN s.UrbanCenterKey IS NOT NULL THEN
         RANK() OVER (ORDER BY (s.H_Contribution + s.P_Contribution + s.B_Contribution + s.V_Contribution) IS NULL,
                               (s.H_Contribution + s.P_Contribution + s.B_Contribution + s.V_Contribution) DESC) END AS PriorityRank,
       CASE MAX(s.H_Contribution, s.P_Contribution, s.B_Contribution, s.V_Contribution)
         WHEN s.H_Contribution THEN 'Temperature'      WHEN s.P_Contribution THEN 'Population exposure'
         WHEN s.B_Contribution THEN 'Built-up coverage' WHEN s.V_Contribution THEN 'Low vegetation' END AS TopContributor
FROM base b LEFT JOIN scored s USING (UrbanCenterKey);

-- 2020 KPI profile and heat-priority score per emirate x area scope
CREATE VIEW vw_EmirateProfile2020 AS
WITH cells AS (  -- emirate of each cell comes from Fact 2 (one row per cell), not from DimGridCell
  SELECT p.GridCellKey, p.EmirateKey, 'All land' AS AreaScope
  FROM FactPopulationExposure p JOIN DimGridCell g USING (GridCellKey) WHERE g.IsWaterCell = 0
  UNION ALL
  SELECT p.GridCellKey, p.EmirateKey, 'Urban'
  FROM FactPopulationExposure p JOIN DimGridCell g USING (GridCellKey) WHERE g.IsUrban = 1),
area AS (
  SELECT EmirateKey, AreaScope, COUNT(*) * 1.0 AS GridAreaKm2 FROM cells GROUP BY EmirateKey, AreaScope),
lst AS (
  SELECT c.EmirateKey, c.AreaScope, SUM(f.LST_Sum) / SUM(f.ValidObs) AS AvgLST_2020
  FROM FactCellHeatMonthly f JOIN cells c USING (GridCellKey)
  WHERE f.DateKey BETWEEN 202001 AND 202012 GROUP BY c.EmirateKey, c.AreaScope),
pop AS (
  SELECT c.EmirateKey, c.AreaScope, SUM(p.Population_2020) AS TotalPopulation_2020,
         SUM(p.PopulationInHotCell) AS PopulationInHotCells,
         SUM(CASE WHEN p.HighTemperatureFlag IS NOT NULL THEN p.Population_2020 END) AS FlaggedPopulation
  FROM FactPopulationExposure p JOIN cells c USING (GridCellKey) GROUP BY c.EmirateKey, c.AreaScope),
lc AS (
  SELECT c.EmirateKey, c.AreaScope,
         SUM(CASE WHEN l.IsBuiltUp = 1 THEN f.LandAreaKm2 ELSE 0 END)    AS BuiltKm2,
         SUM(CASE WHEN l.IsVegetation = 1 THEN f.LandAreaKm2 ELSE 0 END) AS VegKm2,
         SUM(CASE WHEN l.IsTree = 1 THEN f.LandAreaKm2 ELSE 0 END)       AS TreeKm2
  FROM FactLandCover f JOIN DimLandCover l USING (LandCoverKey) JOIN cells c USING (GridCellKey)
  GROUP BY c.EmirateKey, c.AreaScope),
base AS (
  SELECT a.EmirateKey, e.EmirateName, a.AreaScope, a.GridAreaKm2, lst.AvgLST_2020,
         pop.TotalPopulation_2020, pop.PopulationInHotCells,
         100.0 * pop.PopulationInHotCells / NULLIF(pop.FlaggedPopulation, 0) AS ExposureRatePct,
         pop.TotalPopulation_2020 / a.GridAreaKm2                            AS PopulationDensity,
         100.0 * lc.BuiltKm2 / a.GridAreaKm2                                 AS BuiltUpPct,
         100.0 * lc.VegKm2 / a.GridAreaKm2                                   AS VegetationPct,
         100.0 * lc.TreeKm2 / a.GridAreaKm2                                  AS TreePct,
         e.UrbanCentreCount
  FROM area a JOIN DimEmirate e USING (EmirateKey)
  LEFT JOIN lst USING (EmirateKey, AreaScope) LEFT JOIN pop USING (EmirateKey, AreaScope)
  LEFT JOIN lc USING (EmirateKey, AreaScope)),
norm AS (
  SELECT EmirateKey, AreaScope,
         100.0 * (AvgLST_2020     - MIN(AvgLST_2020)     OVER w) / NULLIF(MAX(AvgLST_2020)     OVER w - MIN(AvgLST_2020)     OVER w, 0) AS H_Norm,
         100.0 * (ExposureRatePct - MIN(ExposureRatePct) OVER w) / NULLIF(MAX(ExposureRatePct) OVER w - MIN(ExposureRatePct) OVER w, 0) AS P_Norm,
         100.0 * (BuiltUpPct      - MIN(BuiltUpPct)      OVER w) / NULLIF(MAX(BuiltUpPct)      OVER w - MIN(BuiltUpPct)      OVER w, 0) AS B_Norm,
         100.0 * (VegetationPct   - MIN(VegetationPct)   OVER w) / NULLIF(MAX(VegetationPct)   OVER w - MIN(VegetationPct)   OVER w, 0) AS V_Norm
  FROM base
  WHERE AvgLST_2020 IS NOT NULL AND ExposureRatePct IS NOT NULL
  WINDOW w AS (PARTITION BY AreaScope)),
scored AS (
  SELECT EmirateKey, AreaScope, H_Norm, P_Norm, B_Norm, V_Norm,
         0.35 * H_Norm AS H_Contribution, 0.30 * P_Norm AS P_Contribution,
         0.20 * B_Norm AS B_Contribution, 0.15 * (100 - V_Norm) AS V_Contribution
  FROM norm)
SELECT b.*, s.H_Norm, s.P_Norm, s.B_Norm, s.V_Norm,
       s.H_Contribution, s.P_Contribution, s.B_Contribution, s.V_Contribution,
       s.H_Contribution + s.P_Contribution + s.B_Contribution + s.V_Contribution AS HeatPriorityScore,
       RANK() OVER (PARTITION BY b.AreaScope
                    ORDER BY (s.H_Contribution + s.P_Contribution + s.B_Contribution + s.V_Contribution) DESC) AS PriorityRank
FROM base b LEFT JOIN scored s USING (EmirateKey, AreaScope);

-- Greening plan per urban centre, before and after (filled by 08_prescriptive_greening.py)
CREATE VIEW vw_CentreGreeningPlan AS
SELECT g.UrbanCenterKey, u.UrbanCenterName,
       COUNT(*)                                              AS ProfiledCells,
       SUM(g.VegetationAddedPP > 0)                          AS CellsGreened,
       SUM(g.VegetationAddedPP) / 100.0                      AS VegetationAdded_km2,
       100.0 * SUM(g.VegetationAddedPP) / (SELECT SUM(VegetationAddedPP) FROM FactGreeningPlan) AS ShareOfPlanPct,
       AVG(g.PredictedChange_Celsius)                        AS AvgChange_Celsius,
       SUM(p.HighTemperatureFlag)                            AS HotCellsBefore,
       SUM(g.HighTemperatureFlag)                            AS HotCellsAfter,
       SUM(p.PopulationInHotCell)                            AS PopulationInHotCellsBefore,
       SUM(g.PopulationInHotCell)                            AS PopulationInHotCellsAfter,
       SUM(g.PersonDegreesCooled)                            AS PersonDegreesCooled
FROM FactGreeningPlan g
JOIN FactPopulationExposure p ON p.GridCellKey = g.GridCellKey
JOIN DimUrbanCenter u ON u.UrbanCenterKey = g.UrbanCenterKey
GROUP BY g.UrbanCenterKey;
