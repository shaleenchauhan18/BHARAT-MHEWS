# Model card: hazard scores

What the five weather hazard models in Bharat-MHEWS are for, how well they work and where they fail.

| | |
|---|---|
| **Hazards** | Flood, landslide, cyclone, heatwave and wildfire, for 24 places in India |
| **Type** | Logistic regression for four hazards, 150 small decision trees for wildfire |
| **Output** | A score from 0 to 100. Watch starts at 30, Alert at 50 and Take action at 75 |
| **Trained on** | Real events in India, 2014–2023 |
| **Saved in** | `backend/data/hazard_models.json` |
| **Code** | `scripts/hazard_data.py`, `scripts/train_models.py` and `backend/hazard_models.py` |

Earthquake scores do not come from a model. Earthquakes cannot be predicted, so that score combines a seismic-zone baseline with earthquakes that have already happened.

## What it is for

- Learning how weather turns into hazard risk, and showing how a warning dashboard can work.
- Comparing the 24 places, and replaying past disasters.

## What it is not for

**Do not use these scores to decide whether you are safe.** This is a student demo. Do not use it to:

- issue public warnings, or decide whether to evacuate
- replace [SACHET](https://sachet.ndma.gov.in/), IMD, NDMA or local officials
- score places other than these 24, which has never been tested
- set insurance prices, or make other decisions about people or property

A score is not a probability. A score of 60 does not mean a 60% chance of a disaster. It means the conditions are rare: only about 1 day in 100 reaches Alert.

## Training data

| Data | Used for | Source |
|---|---|---|
| Past weather | All inputs that change with time | [Open-Meteo archive](https://open-meteo.com/en/docs/historical-weather-api) (CC BY 4.0) |
| District damage records | Flood and landslide events | [India Flood Inventory](https://doi.org/10.5281/zenodo.4742142), IIT Delhi (CC BY-NC 4.0) |
| Storm tracks | Cyclone events | [IBTrACS](https://www.ncei.noaa.gov/products/international-best-track-archive), NOAA |
| Weather station temperatures | Heatwave events | [Global Summary of the Day](https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc:C00516), NOAA |
| Satellite fire detections | Wildfire events | [FIRMS](https://firms.modaps.eosdis.nasa.gov/), NASA |

The India Flood Inventory is for **non-commercial use only**. The flood and landslide models were trained on it, so check its licence before using them for anything commercial.

The [README](../README.md#what-counts-as-an-event) says exactly what counts as an event for each hazard.

## Inputs

| Hazard | Inputs | Given no weight |
|---|---|---|
| Cyclone | `wind_speed_kmh`, `wind_gust_kmh`, `pressure_fall_24h_hpa`, `pressure_deficit_hpa`, `rain_24h_mm`, `coast_distance_km` | `pressure_deficit_hpa` |
| Heatwave | `temperature_max_24h_c`, `temperature_anomaly_c`, `humidity_pct`, `elevation_m` | None |
| Wildfire | `temperature_max_24h_c`, `humidity_pct`, `wind_speed_kmh`, `vapour_pressure_deficit_kpa`, `days_since_rain`, `soil_moisture`, `vegetation_index` | None |
| Landslide | `rain_24h_mm`, `rain_72h_mm`, `soil_moisture`, `slope_deg`, `terrain_susceptibility` | `slope_deg` |
| Flood | `rain_24h_mm`, `rain_72h_mm`, `soil_moisture`, `drainage_proximity` | `rain_72h_mm` |

Each input can only push a score in its physically sensible direction, so more rain can never lower a flood score. Some inputs ended up with no weight in training, so changing them does not change the score. For landslides this includes slope. Terrain still counts through a separate susceptibility rating for each place.

## How it was tested

Each year from 2014 to 2023 was scored by a model trained on the other nine. The levels were set so that 3%, 1% and 0.3% of training days reach Watch, Alert and Take action.

| Hazard | Real events | Caught at Watch | At Alert | At Take action | Quiet days flagged at Watch | AUC |
|---|---|---|---|---|---|---|
| Cyclone | 59 | 55 (93%) | 52 | 47 | 2.9% | 0.99 |
| Heatwave | 821 | 552 (67%) | 333 | 157 | 2.8% | 0.95 |
| Wildfire | 1,013 | 569 (56%) | 316 | 126 | 1.6% | 0.94 |
| Landslide | 55 | 21 (38%) | 18 | 10 | 2.3% | 0.90 |
| Flood | 265 | 90 (34%) | 47 | 17 | 2.3% | 0.82 |

AUC is how often the model ranks a day with an event above a quiet day. A random guess scores 0.50.

The next table shows how many more events in every 100 the model caught at Watch, as a likely range (95%). If a range includes zero, the test does not show a clear gain.

| Hazard | Against the first version, trained on invented data | Against watching one reading |
|---|---|---|
| Cyclone | +6.8 to +25.4 | +3.4 to +23.7 |
| Heatwave | +19.7 to +27.4 | +2.1 to +8.0 |
| Wildfire | +16.7 to +22.4 | +40.2 to +46.9 |
| Landslide | -7.3 to +7.3 | -14.5 to +12.8 |
| Flood | +1.9 to +10.2 | -1.1 to +5.3 |

So at Watch:

- **Cyclone, heatwave and wildfire** clearly beat both alternatives.
- **Flood** beats the first version, but not clearly the 24-hour rain total alone.
- **Landslide** does not clearly beat either one. At Alert it caught 18 events and the first version 8, which is a small sample.

## Known limits

- **Most floods and landslides are missed.** One weather point per district misses local cloudbursts, and the models do not see river levels or dams.
- **Most Watch days pass without a recorded disaster,** because disasters are rare.
- **Live results will be worse.** The test used past weather, which is more exact than a forecast.
- **The test is slightly generous.** Formulas and trees were compared on the same years, and the choice between them used those results.
- **The ranges above may be too narrow.** They treat events as separate, but several heatwave, cyclone or fire days can belong to one event.
- **Records are incomplete.** Damage in remote places may go unreported, so some false alarms may be real events, and some missed events are not counted.
- **Wildfire includes crop burning,** because satellites detect any large fire.
- **The climate is changing.** Training ends in 2023, so newer extremes may fall outside what the models have seen.

## Who could be harmed

A missed flood could make someone feel safe when they are not, and too many false alarms could teach people to ignore warnings. For this reason the site says it is a demo, tells people that Normal does not mean safe, and points to official sources.

## Train it again

Follow the steps in the [README](../README.md#train-them-again). Then update the numbers here: `tests/test_model_card.py` fails if they do not match the saved models.
