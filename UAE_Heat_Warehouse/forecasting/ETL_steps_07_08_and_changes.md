## ETL changes for the emerging-analytics steps (2026-12-01)

**Step 3 (03_transform.py), changed.**
- DimDate gets 12 forecast months (202601–202612) with a new column IsForecast = 1. Every other row has IsForecast = 0.
- Forecast months have IsCompleteYear = 0 and reuse the hot-month threshold of their calendar month.
- No fact rows are created for forecast months. DimDate now has 85 rows: 72 observed months, 12 forecast months and the 2020 baseline row.

**Step 1 (01_create_schema.sql), changed.** The schema now declares everything the later steps fill in:
- DimGridCell.HeatProfileCode and DimGridCell.HeatProfile
- FactCentreLSTForecast and FactEmirateLSTForecast
- FactGreeningPlan
- view vw_CentreGreeningPlan

**Step 4 (04_load.py), changed.**
- The load creates these tables empty and skips the columns that later steps fill in.
- VACUUM runs only when there is free disk space of at least twice the database size. It reclaims little on a freshly rebuilt database.

**Step 5 (05_validate.py), changed.** The DimDate check now expects 85 rows, including 12 forecast months. A new check confirms there are no observed facts in forecast months.

**Step 7 (07_forecast_lst.py), new.**
1. Reads the 28 monthly series from vw_CentreMonthly and vw_EmirateMonthly.
2. Backtests five models on 2024 and 2025.
3. Selects seasonal means + trend.
4. Loads the 2025 backtest rows and the 2026 forecast rows, with 95 % intervals and hot-month flags, into FactCentreLSTForecast (360 rows) and FactEmirateLSTForecast (312 rows).

**Step 8 (08_prescriptive_greening.py), new.**
1. Builds cell features from the warehouse. Distance to water is computed on the grid from cells with IsWaterCell = 1.
2. Selects gradient boosting by spatial cross-validation.
3. Allocates 137.5 km² of new vegetation with the optimiser (the recommended greening plan).
4. Loads FactGreeningPlan (1,436 rows, one per profiled urban cell).

**Order.** run_pipeline.py runs steps 02–08 in order. Any run that rebuilds the database also refills the clustering, forecast and greening-plan tables.

Clustering, forecasting and prescriptive outputs are written to clustering/, forecasting/ and prescriptive/, outside warehouse/.
