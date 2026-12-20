## Emerging analytics

### Heat-profile clustering of urban grid cells

Urban grid cells are grouped into four heat profiles with k-means (k = 4). The profile is stored on each cell as DimGridCell.HeatProfile, so every dashboard can filter and group by it. K-means was chosen over three other clustering models because it scored best on separation and was by far the most stable.

#### Business questions answered

| BQ | Question (short) | Answer |
| --- | --- | --- |
| 16 (new) | Which heat profiles emerge, and how many people live in each? | Four: P1 hot dense built-up (3.23 M people), P2 hot sparse / open land (0.63 M), P3 cooler green (0.13 M) and P4 cooler dense built-up (2.62 M). P1 and P2 hold 99 % of the 531,283 people in high-temperature cells. |
| 17 (new) | How does the profile mix differ by centre and emirate? | Bani Yas (96 %), Al-Buraimi (89 %), Al Falah (88 %) and Al Dhahir (82 %) have most of their population in P1. Abu Dhabi city (98 %) and Khor Fakkan (91 %) are mostly P4. Among emirates, Ajman has the highest P1 share (65 %). |
| 7, 9 (supports) | Does built-up coverage set heat? | Not on its own: P1 and P4 are both about 70 % built-up but differ by 5.7 °C. |
| 8, 12, 14 (supports) | Where do high built-up, density, low vegetation and heat combine? | The P1 share per centre answers this at cell level. Among large centres, Al Ain (66 %) and Dubai (51 %) stand out. |

#### Data and features

The model uses the 1,436 urban cells that have all four features. All four come from the warehouse facts:

| Feature | Source | Preparation |
| --- | --- | --- |
| 2020 average LST (°C) | FactCellHeatMonthly: SUM(LST_Sum) / SUM(ValidObs), Jan–Dec 2020 | z-score |
| Population 2020 | FactPopulationExposure.Population_2020 | log(1 + x), then z-score |
| Built-up fraction | FactLandCover, classes with IsBuiltUp = 1 | z-score |
| Vegetation fraction | FactLandCover, classes with IsVegetation = 1 | z-score |

Population is log-transformed first because it is heavily right-skewed; without this, a few very dense cells would dominate the distances.

177 of the 1,613 urban cells have no 2020 LST and are not clustered:
- 106 water cells
- 71 land cells with no valid 2020 composite, including all 21 Khalifa City cells

#### Models compared

Four models were each fitted for k = 2 to 8:
- k-means
- Gaussian mixture (full covariance)
- agglomerative clustering (Ward linkage)
- BIRCH

Each solution was scored on four measures:
- silhouette (higher is better)
- Calinski–Harabasz (higher is better)
- Davies–Bouldin (lower is better)
- bootstrap stability: the mean adjusted Rand index between the full-data clusters and clusters refitted on 30 resamples (higher is better)

The within-cluster sum of squares gives the elbow curve.

Solutions with any cluster under 3 % of cells were dropped as unusable for profiling. The rest were ranked on each of the four measures, and the lowest mean rank wins.

| Model | Best k | Silhouette | Calinski–Harabasz | Davies–Bouldin | Stability (ARI) |
| --- | --- | --- | --- | --- | --- |
| K-means (selected) | 4 | 0.305 | 613.6 | 1.07 | 0.85 |
| Agglomerative (Ward) | 4 | 0.282 | 518.1 | 1.15 | 0.46 |
| BIRCH | 3 | 0.476 | 341.7 | 0.87 | 0.34 |
| Gaussian mixture | 2 | 0.135 | 187.9 | 2.43 | 0.71 |

BIRCH has the highest silhouette, but its clusters change a lot when the data is resampled (ARI 0.31–0.48). Ward is also unstable (ARI about 0.46). The Gaussian mixture separates the cells poorly (silhouette ≤ 0.14 at every k). The k-means elbow falls at k = 4, which matches the rank-based choice.

#### The four heat profiles

| Code | Heat profile | Cells | Avg LST 2020 (°C) | Mean population per cell | Built-up % | Vegetation % |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | P1 Hot dense built-up | 625 | 41.3 | 5,168 | 69.6 | 1.9 |
| 2 | P2 Hot sparse / open land | 340 | 41.2 | 1,865 | 33.2 | 2.9 |
| 3 | P3 Cooler green | 88 | 38.3 | 1,485 | 28.6 | 34.4 |
| 4 | P4 Cooler dense built-up | 383 | 35.6 | 6,852 | 68.2 | 3.3 |

Profiles are numbered from hottest to coolest. Each name comes from the cluster centre's z-scores, where more than 0.3 standard deviations from the mean counts as high or low.

P1 and P4 are equally built-up but differ by 5.7 °C. P4 cells are concentrated in Abu Dhabi, Dubai and Ras Al Khaimah, so built form alone does not set heat.

#### Integration with the warehouse

Script 06_cluster_heat_profiles.py writes two columns to DimGridCell:
- HeatProfileCode (INTEGER)
- HeatProfile (TEXT)

Cells outside the model get these values:

| Cells | HeatProfileCode | HeatProfile |
| --- | --- | --- |
| Non-urban | -1 | Non-urban |
| Urban, no 2020 LST | 0 | Not profiled (no 2020 LST) |

Because the profile is a cell attribute, any fact joined to DimGridCell can be sliced by it, for example monthly LST, population exposure or land cover by profile. The script must be re-run after each warehouse reload, since 04_load.py rebuilds the database.

The script runs three checks, and all passed:
- 1,436 profiled cells = 1,436 modelled cells
- all 1,613 urban cells are labelled
- no NULL HeatProfile

Outputs are in clustering/:
- model_comparison.csv and model_comparison.png
- profile_summary.csv
- profile_centroids.png
- cell_heat_profiles.csv
