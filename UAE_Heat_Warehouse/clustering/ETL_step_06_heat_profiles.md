## ETL step 6 — Heat-profile clustering (06_cluster_heat_profiles.py)

This step runs after 04_load.py and must be re-run after every reload. It changes the data as follows:

1. It reads 2020 average LST, population, built-up fraction and vegetation fraction for the 1,613 urban cells.
2. It drops the 177 cells with no 2020 LST, leaving 1,436.
3. It log-transforms population, then z-scores all four features.
4. It clusters the cells with k-means, k = 4.
5. It adds HeatProfileCode and HeatProfile to DimGridCell:
   - Profiled cells get codes 1–4.
   - Urban cells without 2020 LST get 0.
   - Non-urban cells get -1.

Model choice and results are in Emerging analytics, "Heat-profile clustering of urban grid cells".
