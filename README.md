# UAE Urban Heat and Climate Resilience

A business intelligence project that shows where heat, people and land cover overlap in UAE cities, so planners can decide where cooling measures would help most. It combines satellite, population and land-cover data in a star-schema warehouse, with Power BI dashboards and machine-learning models on top.

Built for INS 402, Business Intelligence & Data Warehousing (Fall 2026–2027), by Frdose Babiker and Rana Alsattari.

![Overview page of the Power BI dashboard, with heat and exposure figures, a map of hot cells and residents in hot cells by emirate](dashboards/overview.png)

## Key findings

- **Hottest centres (2020):** Al Saja'a Industrial (44.4 °C) and Al Aamerah (43.9 °C) had the highest average daytime land surface temperature (LST).
- **Exposure:** 531,283 residents live in high-temperature urban cells, 246,495 of them in the Dubai urban centre.
- **Priority:** Al Aamerah, Al Saja'a Industrial and Al Dhahir rank highest on the heat-priority score.
- **Targeted greening:** the model predicts that placing 137.5 km² of new vegetation where it helps most would cut the population in hot cells to 30,213. It cools almost twice as many person-degrees as spreading the same area evenly.

LST falls between 2020 and 2025 in the source data. Part of that is probably caused by the Terra satellite's drifting orbit, so the 2026 forecast is not a climate projection. The greening results are model associations, not tested causal effects.

## What's in the repository

| Path | Contents |
| --- | --- |
| `dashboards/` | Power BI file (`.pbix`) and a screenshot |
| `01_`–`05_*.py` | Scripts that turn raw data into aligned 1 km rasters and verify them |
| `processed_data/` | The processed rasters and tables, ready for the warehouse |
| `UAE_Heat_Warehouse/scripts/` | Schema, ETL, validation and analytics |
| `UAE_Heat_Warehouse/docs/` | Dimensional model, data dictionary and diagrams |
| `UAE_Heat_Warehouse/clustering/`, `forecasting/`, `prescriptive/` | Model write-ups and results |

## Data warehouse

The warehouse is a star schema with six fact tables and five shared dimensions, built on a 1 km grid of the UAE. Blue tables hold the core data, and orange tables hold the forecast and greening results. Row counts are in brackets.

![Dimensional model showing six fact tables linked to the date, grid cell, land cover, urban centre and emirate dimensions](UAE_Heat_Warehouse/docs/dimensional_model.png)

Every column is described in the [data dictionary](UAE_Heat_Warehouse/docs/data_dictionary.csv).

## Rebuild the warehouse

You need conda and about 2 GB of free disk space. The processed data is included, so no downloads are needed.

```
conda env create -f environment.yml
conda activate uae_heat
python UAE_Heat_Warehouse/scripts/run_pipeline.py
```

This creates the SQLite database `UAE_Heat_Warehouse/warehouse/uae_heat_warehouse.db` (about 400 MB, not stored in Git), runs the validation checks, and refreshes the clustering, forecasting and greening results. A full run takes about 15 minutes. To open the dashboards, use Power BI Desktop.

## Reprocess the raw data (optional)

The raw files are about 3 GB and are not included. Download them into `raw_data/`, then run the numbered scripts in this order: `02`, `03`, `04`, `04b`, `05`.

| Dataset | Used for | Folder |
| --- | --- | --- |
| NASA MODIS MOD11A2 v061, tiles h22v06 and h23v06, 2020–2025 | Daytime LST | `raw_data/MODIS_HDF/` |
| GHSL GHS-POP R2023A, 2020 | Population | `raw_data/GHSL_Population/` |
| GHSL Urban Centre Database R2024A | Urban centres | `raw_data/UCDB/` |
| ESA WorldCover 10 m 2020 v100 | Land cover | `raw_data/WorldCover/` |
| geoBoundaries | Country and emirate boundaries | Downloaded by the scripts |

The datasets belong to their providers and are subject to their licences.
