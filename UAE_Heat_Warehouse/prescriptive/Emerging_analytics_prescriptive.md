### Prescriptive analytics: where to add vegetation

The recommended greening plan places 137.5 km² of new vegetation in 958 urban cells. It cools 1.95 times as many person-degrees as spreading the same area evenly, and cuts the population living in high-temperature cells from 531,283 to 30,213. The plan is stored per cell in FactGreeningPlan and summarised by urban centre in vw_CentreGreeningPlan.

#### Business questions answered

| BQ | Question (short) | Answer |
| --- | --- | --- |
| 20 (new) | Which cells should receive a fixed area of new vegetation, and how much better is targeting than spreading it evenly? | 958 cells receive the 137.5 km². The plan cools 7.2 million person-°C, against 3.7 million for the same area spread evenly. |
| 21 (new) | How is the plan distributed across centres and heat profiles, and how many people leave high-temperature cells? | Dubai gets 55% of the area, Al Ain 21% and ICAD I 6%. P1 hot dense built-up cells get 92.9 km². Population in hot cells falls from 531k to 30k, and 125 of 144 hot cells drop below the threshold. |
| 11 (supports) | Vegetation vs LST | Vegetation is the second strongest driver in the response model, after distance to water. |
| 13 (supports) | Which centres to prioritise | The plan adds a "where greening helps most people" view next to the heat-priority score. |

#### Response model

The model predicts each urban cell's 2020 average LST from five features:
- built-up fraction
- vegetation fraction
- water fraction
- log population
- distance to the nearest permanent-water cell

It uses the 1,436 urban cells that have 2020 LST. Five regression models were compared with spatial cross-validation (whole urban centres held out):

| Model | Spatial CV R² | Spatial CV RMSE (°C) | Random CV R² |
| --- | --- | --- | --- |
| Gradient boosting (selected) | 0.65 | 1.83 | 0.80 |
| Random forest | 0.65 | 1.85 | 0.81 |
| k-nearest neighbours | 0.21 | 2.75 | 0.51 |
| Linear regression | 0.16 | 2.84 | 0.38 |
| Mean (benchmark) | −0.02 | 3.13 | 0.00 |

Permutation importance ranks distance to water first (2.95 °C RMSE increase), then vegetation (1.01 °C), built-up (0.55 °C), population (0.53 °C) and water fraction (0.43 °C).

#### Optimisation

- **Budget:** 137.5 km² of new vegetation, equal to 10% of every profiled urban cell capped at its bare land.
- **Choices:** each cell can receive 0–30% new vegetation on its bare land, in 5-point steps.
- **Objective:** maximise population-weighted cooling, measured in person-°C (population × predicted LST reduction).
- **Method:** a greedy allocation with look-ahead. At each step it funds the cell and level with the highest extra cooling per km².
- **Planned LST** = observed 2020 LST + the model's predicted change. Hot cells use the 42.85 °C threshold of FactPopulationExposure.

| Allocation of the 137.5 km² | Cells greened | Avg LST change (°C) | Person-°C cooled | Population in hot cells |
| --- | --- | --- | --- | --- |
| 2020 baseline (no new vegetation) | 0 | 0.00 | 0 | 531,283 |
| Recommended plan | 958 | −1.08 | 7.2 M | 30,213 |
| Benchmark: same area spread evenly | 1,430 | −0.70 | 3.7 M | 47,389 |

The five centres receiving the most area:

| Urban centre | Cells greened | Vegetation (km²) | Share of plan | Hot cells before → after | Population in hot cells before → after |
| --- | --- | --- | --- | --- | --- |
| Dubai | 538 | 75.8 | 55% | 62 → 9 | 246,495 → 12,851 |
| Al Ain | 152 | 28.8 | 21% | 20 → 3 | 60,845 → 6,279 |
| ICAD I | 80 | 8.4 | 6% | 8 → 0 | 21,862 → 0 |
| Al Aamerah | 22 | 4.7 | 3% | 22 → 0 | 73,593 → 0 |
| Ras Al Khaimah | 36 | 4.6 | 3% | 0 → 0 | 0 → 0 |

#### Limitations

- The model explains 65% of LST variation in centres it has not seen and is fitted on one year of cells. It shows associations, not tested causal effects, so cell-level cooling is indicative.
- Results are only valid within the land-cover range observed in 2020.
- Costs, water availability and land ownership are outside the data.

#### Warehouse integration

Script 08_prescriptive_greening.py writes two objects:
- **FactGreeningPlan:** one row per profiled urban cell (1,436 rows). It holds the vegetation added, observed and planned LST, the predicted change, population, the hot flag and population in hot cells after the plan, and person-°C cooled.
- **vw_CentreGreeningPlan:** one row per urban centre, comparing hot cells and population in hot cells before (FactPopulationExposure) and after (FactGreeningPlan).

The script runs four checks, and all passed:
- plan rows = profiled cells
- allocated area within the budget
- no cell warms under the plan
- no orphan keys

Outputs are in prescriptive/:
- model_comparison.csv and model_comparison.png
- feature_importance.csv
- greening_plan_summary.csv
- greening_plan_by_centre.csv and greening_plan_by_heat_profile.csv
- greening_plan_cells.csv
- greening_plan.png
