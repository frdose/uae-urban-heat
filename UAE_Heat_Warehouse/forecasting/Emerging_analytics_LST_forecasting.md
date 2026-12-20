### Predictive analytics: forecasting monthly LST for 2026

Monthly land surface temperature (LST) for 2026 is forecast with a model of calendar-month means plus a linear trend. It is applied to every urban centre and emirate and beat four other models on two backtest years. Forecasts are stored in FactCentreLSTForecast and FactEmirateLSTForecast, keyed to 12 forecast months in DimDate (IsForecast = 1).

#### Business questions answered

| BQ | Question (short) | Answer |
| --- | --- | --- |
| 18 (new) | What LST is forecast for 2026, and which centres stay hottest? | All 28 series are forecast 0.1–0.6 °C below 2025, with no hot months. Al Saja'a Industrial (38.6 °C), Al Aamerah (38.3 °C) and Al Dhahir (37.6 °C) stay hottest. Among emirates (all land), Umm al-Quwain leads at 39.0 °C. |
| 19 (new) | How accurate is the forecast, and where is it least reliable? | Backtest MAE is 1.67 °C, against 2.09 °C for the naive benchmark. It is best for Abu Dhabi (1.16 °C) and worst for Al-Buraimi (2.03 °C) and Al Dhahir (2.00 °C). |
| 1, 3 (extends) | Rankings and change over time | The forecast carries the 2020–2025 series into 2026. Read it together with the orbit-drift limitation below. |

#### Series

The forecast covers 28 monthly series. Each one has 72 observed months (January 2020 to December 2025) and comes from the existing reporting views:

| Unit | Source view | Series |
| --- | --- | --- |
| Urban centre | vw_CentreMonthly | 15 |
| Emirate, all land | vw_EmirateMonthly | 7 |
| Emirate, urban cells | vw_EmirateMonthly | 6 |

#### Models compared

Each series is forecast 12 months ahead by five models:

| Model | Description |
| --- | --- |
| Seasonal naive | Repeats the same month of the previous year |
| Seasonal means + trend | Least-squares fit of 12 calendar-month means plus a linear trend |
| Holt-Winters | Additive seasonality with a damped additive trend |
| SARIMA(1,0,0)(0,1,1)12 | With drift |
| Ensemble | Mean of the trend, Holt-Winters and SARIMA forecasts |

#### Backtest and selection

Each model is backtested twice:
- trained on 2020–2023, then forecasting 2024
- trained on 2020–2024, then forecasting 2025

The model with the lowest mean absolute error (MAE) across all 28 series and both years is selected.

| Model | MAE (°C) | RMSE (°C) | Bias (°C) | MAPE (%) | MAE 2024 | MAE 2025 |
| --- | --- | --- | --- | --- | --- | --- |
| Seasonal means + trend (selected) | 1.67 | 2.02 | +1.05 | 4.9 | 1.72 | 1.62 |
| Ensemble | 1.69 | 2.06 | +1.09 | 5.0 | 1.73 | 1.66 |
| SARIMA | 1.74 | 2.13 | +0.93 | 5.1 | 1.72 | 1.76 |
| Holt-Winters (damped) | 1.76 | 2.15 | +1.27 | 5.2 | 1.81 | 1.71 |
| Seasonal naive | 2.09 | 2.47 | +1.32 | 6.1 | 1.81 | 2.36 |

The top four models are within 0.1 °C of each other. All of them beat the seasonal-naive benchmark by about 0.4 °C. Per-series MAE for the selected model ranges from 1.16 °C (Abu Dhabi) to 2.03 °C (Al-Buraimi).

#### Forecast

The selected model is refitted on all 72 months to forecast each month of 2026. The 95 % interval is ± 1.96 × that series' backtest RMSE.

Each forecast month is compared with DimDate.HotMonthThreshold_Celsius, the P90 of the 2020–2025 UAE-wide means for that calendar month. The result is stored as HotMonthFlag.

#### Results

The 2026 forecast is 0.1–0.6 °C below 2025 for every series, and no 2026 month is forecast as a hot month. Abu Dhabi changes least (−0.11 °C). Al Saja'a Industrial remains the hottest centre (38.6 °C annual mean).

#### Limitation: falling trend in the source data

Urban LST in the warehouse falls from 40.5 °C in 2021 to 35.9 °C in 2025. The input is MOD11A2 from the Terra satellite, whose orbit has drifted since 2020 so that it passes over earlier in the morning. An earlier overpass records cooler daytime surfaces, so part of this decline, and therefore part of the forecast cooling, is likely a sensor artefact, not a real change.

The positive backtest bias (+1.05 °C) shows the same effect: each year came in cooler than the previous years predicted. The 2026 forecast should be read as "if the 2020–2025 pattern continues", not as a climate projection.

#### Warehouse integration

Each table holds two kinds of row:

| ForecastType | Months | Content |
| --- | --- | --- |
| Backtest | 2025 | Predicted from 2020–2024, stored next to the observed value |
| Forecast | 2026 | Predicted from 2020–2025, no observed value |

Dashboards can show forecast against actual for 2025 and the 2026 outlook on one time axis. Script 07_forecast_lst.py runs five checks, and all passed:
- centre rows = 15 × 24
- emirate rows = 13 × 24
- forecast rows only in forecast months
- backtest observed = vw_CentreMonthly
- no orphan keys

Outputs are in forecasting/:
- model_comparison.csv and model_comparison.png
- backtest_accuracy_by_series.csv
- forecasts.csv
- forecast_2026_annual.csv
- forecast_2026_centres.png
