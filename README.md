# Bharat-MHEWS

[![Tests](https://github.com/shaleenchauhan18/BHARAT-MHEWS/actions/workflows/tests.yml/badge.svg)](https://github.com/shaleenchauhan18/BHARAT-MHEWS/actions/workflows/tests.yml)

**An all-India multi-hazard early-warning dashboard, built as a portfolio demonstration.**

**Live site: <https://bharat-mhews.onrender.com>**

It runs on free hosting, so the first visit after a quiet period can take about a minute.

![A walkthrough: checking an area, replaying Cyclone Fani and trying an earthquake](docs/walkthrough.gif)

It scores flood, cyclone, landslide, heatwave, earthquake and wildfire risk in 24 monitoring zones, then turns those scores into alerts, field verification and a printable situation report.

> **This is not an official warning service.** It is not connected to SACHET or any government system, and it sends no messages. For real alerts, follow [SACHET](https://sachet.ndma.gov.in/), IMD, NCS, INCOIS, CWC and NDMA. In an emergency in India, call 112.

## What it does

Each page answers one question:

| Page | Question |
|---|---|
| **Right now** | Is my area at risk, and what should I do? |
| **Working outside** | Which hours are too hot or stormy for farm, building or delivery work? |
| **Past disasters** | How did the scores change before Cyclone Fani, the Himachal floods and the North India heatwave, all in 2019? |
| **What if?** | Which places would a cyclone, extreme rain, severe heat or an earthquake hit hardest? |
| **About** | Why this exists, how it works and what testing showed. Links to data, terms and privacy |

The map shows NASA satellite pictures: a clear view, today's clouds, or the day of a past disaster. Selecting a place shows its alerts with advice, an SMS preview in English, Hindi, Tamil, Bengali and Assamese, its scores and the next 24 hours.

The whole site is in English and Hindi. Advice can be read aloud or shared on WhatsApp, always marked as a demo. It can be installed on a phone and opens without a connection.

Anyone can report a hazard or a rain measurement, even while offline. A one- or two-page situation report prints for India or one state.

## Screenshots

**Right now:** check one area, with a satellite map and a photo card for each place

![The home page: an area check beside a satellite map of India, with photo cards for each place](docs/dashboard.jpg)

| Past disasters, with the satellite picture from that day | What if? Trying a cyclone, in dark mode |
|---|---|
| ![Cyclone Fani two hours before landfall. Puri is at Take action](docs/past.jpg) | ![An imaginary cyclone puts four east coast places at Take action](docs/whatif.jpg) |

| Photo cards and hazard filters | Working outside, hour by hour |
|---|---|
| ![A grid of places with photos, scores and levels](docs/places.jpg) | ![Heat and lightning advice for outdoor work in Puri](docs/outside.jpg) |

| Tested on real disasters | On a phone, in Hindi | Cyclone Fani on a phone |
|---|---|---|
| ![The share of real events each model caught, from 2014 to 2023](docs/tests.jpg) | <img src="docs/phone-hi.jpg" alt="The home page in Hindi on a phone" width="240"> | <img src="docs/phone-past.jpg" alt="The Cyclone Fani replay on a phone" width="240"> |

## How it relates to SACHET

[SACHET](https://pib.gov.in/PressReleasePage.aspx?PRID=2140843) is India's Integrated Alert System, developed by C-DOT for NDMA. It uses the Common Alerting Protocol (CAP), a standard format for emergency alerts. [Agencies such as IMD, CWC, INCOIS, DGRE and FSI](https://www.moes.gov.in/sites/default/files/PIB2159342.pdf) issue the warnings, which reach people by SMS and other channels.

This project imitates the shape of that workflow:

| Step | In this project |
|---|---|
| Detect | Models and rules score each zone |
| Classify | Four colour tiers: Green, Yellow, Orange, Red |
| Verify | A field official confirms; citizen reports are supporting evidence |
| Format | CAP-style fields: event, urgency, severity, certainty, area and expiry |
| Send | **Preview only.** Nothing is sent |

CAP status is always `Test` or `Exercise`, never `Actual`. The fields follow CAP naming, but the app does not produce CAP XML.

## What is live and what is simulated

| Data | Status | Source |
|---|---|---|
| Weather and soil moisture | **Live**, from weather models rather than local instruments | Open-Meteo |
| Recent earthquakes | **Live** | USGS |
| Replay weather | **Real archive**, modelled and saved in this repository | Open-Meteo |
| Temperature normals | **Reference**, 2021–2025 means, not IMD's 30-year climatology | Open-Meteo |
| Satellite pictures | **Live** for clouds, today or yesterday. The clear view is a composite | NASA GIBS |
| Borders | **Reference**, public domain | Natural Earth |
| Photos of places | Wikimedia Commons, credited on the About page | See `frontend/photos/credits.json` |
| Terrain, coast, vegetation, seismic zone | **Reference**, hand-curated approximations | This project |
| Basin saturation, slope pore pressure | **Simulated examples.** They do not affect any score | This project |
| Training data | **Real events**, 2014–2023 | IIT Delhi, NOAA and NASA |

If a live feed fails, the app uses its last saved response. Every value is tagged with its source.

**When the weather service refuses the server,** which can happen on free hosting because many sites share an address, the visitor's browser fetches the weather and sends it for scoring. Those scores are shown only to that visitor. If that fails too, the site says live weather is unavailable and shows no scores.

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        OM[Open-Meteo weather]
        US[USGS earthquakes]
        AR[Saved archive weather]
        RE[Real events 2014 to 2023]
        NA[NASA satellite pictures]
    end
    subgraph Backend["FastAPI backend"]
        FD[Feeds with cache and fallback]
        ML[Five hazard models]
        EQ[Earthquake rules]
        RK[Risk scores and tiers]
        AL[Alerts and SMS text]
        DB[(SQLite)]
    end
    subgraph Browser["Browser dashboard"]
        UI[Area check, map and alerts]
        QU[Offline report queue]
        PDF[Situation report PDF]
    end
    OM -->|hourly weather| FD
    US -->|recent events| FD
    FD <-->|cached responses| DB
    FD -->|zone conditions| ML
    FD -->|magnitude and distance| EQ
    AR -->|replay hours| ML
    RE -->|trained in advance| ML
    NA -->|map| UI
    ML -->|hazard scores| RK
    EQ -->|shaking score| RK
    RK -->|scores of 30 or more| AL
    DB -->|field reports| AL
    AL -->|JSON| UI
    QU -->|sends when online| DB
    UI -->|print| PDF
```

## Scores and tiers

Each hazard scores 0–100. The overall score is `max + 0.15 × (second − 30) × (100 − max) / 100`. One severe hazard is never averaged away, and a second one only counts when it is at Watch or above.

| Score | Tier | Alert stage |
|---|---|---|
| 0–29 | Green, Normal | None |
| 30–49 | Yellow | Watch |
| 50–74 | Orange | Alert |
| 75–100 | Red | Take action |

An alert counts as confirmed only when an official reports the same hazard and zone within 24 hours and 100 km. Unverified alerts are never hidden or lowered.

## Lightning, heat and local rain

**Lightning** is *likely* when the weather model forecasts a thunderstorm, and *possible* when it forecasts rain with high storm energy (CAPE of 1,000 J/kg or more). The second rule is this project's own and has not been checked against real strikes. Safety advice follows the [India Meteorological Department](https://mausam.imd.gov.in/ahmedabad/docs/thunderstorm-en.pdf).

**Heat** uses an estimated wet-bulb globe temperature from [Ono and Tonouchi (2014)](https://www.jstage.jst.go.jp/article/seikisho/50/4/50_147/_article/-char/en), which was fitted to Japanese cities. The limits come from the [NIOSH (2016)](https://www.cdc.gov/niosh/docs/2016-106/) formula: 26.6 °C for heavy work and 30.8 °C for light work, for healthy workers used to the heat.

**Local rain** readings within 30 km and 24 hours are used to rescore flood and landslide risk.

- Volunteer readings show what the risk would be, but never raise an alert.
- An official reading can raise a confirmed alert.
- Each live alert shows when it first appeared and whether an official has marked it as seen. If the alert becomes more serious, it must be marked again.

Lightning and working heat sit beside the six hazard scores and do not change them.

## Offline use and Hindi

**Offline:** a service worker (`frontend/sw.js`) keeps the pages and the latest scores. The network always comes first. Saved scores show the time they were saved, and scores over 6 hours old are not shown. Offline use needs HTTPS or localhost.

**Hindi:** each English sentence is the key to its translation in `frontend/hi.json`. `tests/test_translations.py` fails if any sentence on the site has no Hindi version. The Hindi is a draft and needs review by a fluent speaker.

## The models

Five models were trained on **ten years of real events in India, 2014–2023**. Each year was then scored by a model trained on the other nine, so no result comes from a year the model had seen.

| Hazard | Real events | Caught at Watch | First version, synthetic data | One reading alone | AUC | First version AUC |
|---|---|---|---|---|---|---|
| **Cyclone** | 59 | **55 (93%)** | 46 (78%) | 47 (80%), gust speed | 0.99 | 0.95 |
| **Heatwave** | 821 | **552 (67%)** | 359 (44%) | 511 (62%), temperature | 0.95 | 0.86 |
| **Wildfire** | 1,013 | **569 (56%)** | 371 (37%) | 129 (13%), air dryness | 0.94 | 0.89 |
| **Landslide** | 55 | **21 (38%)** | 21 (38%) | 21 (38%), 72-hour rain | 0.90 | 0.85 |
| **Flood** | 265 | **90 (34%)** | 74 (28%) | 84 (32%), 24-hour rain | 0.82 | 0.76 |

Every method was allowed to flag the same share of days: 3% for Watch, 1% for Alert and 0.3% for Take action. That is also what the levels mean: Watch is the most extreme 3 days in 100.

| Hazard | Caught at Alert (first version) | Caught at Take action (first version) | Precision at Watch | Quiet days flagged at Watch |
|---|---|---|---|---|
| Cyclone | 52 (42) | 47 (35) | 0.02 | 2.9% |
| Heatwave | 333 (249) | 157 (144) | 0.23 | 2.8% |
| Wildfire | 316 (166) | 126 (63) | 0.30 | 1.6% |
| Landslide | 18 (8) | 10 (2) | 0.01 | 2.3% |
| Flood | 47 (32) | 17 (11) | 0.05 | 2.3% |

What this shows:

- **All five models rank dangerous days better than the first version.** The largest gains are for heatwaves, wildfires and cyclones.
- **Landslides are caught no more often at Watch,** but more than twice as often at Alert.
- **Floods stay hard.** The model misses about two in three, and is only a little better than watching rain. Adding rain intensity, weekly rain or rain compared with local normals did not help. One weather point per district misses local cloudbursts.
- **Precision is low because disasters are rare.** Most days at Watch pass without a recorded event.
- **Live results will be worse.** The test used past weather, which is more exact than a forecast.

The [model card](docs/MODEL_CARD.md) covers what the models should not be used for and how sure these results are.

### How they work

Flood, landslide, cyclone and heatwave are logistic regressions on four to six weather and terrain inputs, so each one is a formula. Wildfire uses 150 small decision trees, which caught 17 points more of the real fire days than a formula. For the other four, trees gave no clear gain, so the formula was kept.

Every input is held to its physical direction: more rain can never lower a flood score. The models are stored as numbers in `backend/data/hazard_models.json`, so the running app needs no machine learning library and no training at startup.

### What counts as an event

| Hazard | Event | Source |
|---|---|---|
| Flood, landslide | A damage record that names the district, up to 3 days long | [India Flood Inventory](https://doi.org/10.5281/zenodo.4742142), IIT Delhi (CC BY-NC 4.0) |
| Cyclone | A storm of 34 knots or more within 200 km | [IBTrACS](https://www.ncei.noaa.gov/products/international-best-track-archive), NOAA |
| Heatwave | A station maximum that meets the IMD definition | [Global Summary of the Day](https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc:C00516), NOAA |
| Wildfire | Five or more satellite fire detections within 50 km, including crop burning | [FIRMS](https://firms.modaps.eosdis.nasa.gov/), NASA |

Limits to know:

- Damage records depend on reporting. Some false alarms may be events nobody recorded.
- Records longer than 3 days are left out because their dates are too vague. This removes some major disasters.
- Several heatwave or cyclone days can belong to one event, so they are not fully independent.
- The models know these 24 places. They have not been tested anywhere else.

### Train them again

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\venv\Scripts\python.exe -m scripts.hazard_data
.\venv\Scripts\python.exe -m scripts.train_models
```

The download takes about 20 minutes, because it stays within the weather archive's limits. If it reaches the hourly limit it waits and continues. Training takes two to three minutes and gives the same models every time.

Earthquakes cannot be predicted. That score combines a seismic-zone baseline with events that have already happened.

## Run it locally

You need Python 3.12 or later. These commands use PowerShell, from the project folder:

```powershell
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\venv\Scripts\python.exe -m uvicorn backend.main:app --port 8000
```

Open <http://127.0.0.1:8000>. The API reference is at `/docs`. The models are already trained, so it starts in a few seconds.

### Settings

All are optional environment variables.

| Name | Purpose |
|---|---|
| `MHEWS_OFFICIAL_CODE` | Code for field officials, at least 8 characters. Without it, only citizen reports are accepted |
| `MHEWS_CORS_ORIGINS` | Other websites allowed to call the API, separated by commas. The dashboard itself needs none |

## Test it

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\venv\Scripts\python.exe -m pytest tests -q
```

Tests use fake API responses and a temporary database, so they need no network and leave your data alone.

To suggest a change or correct a translation, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Deploy to Render

1. Push this repository to GitHub.
2. In Render, choose **New → Blueprint** and select the repository. Render reads `render.yaml`.
3. Copy the generated `MHEWS_OFFICIAL_CODE` from the service's environment settings.

The trained models are part of the repository, so nothing is trained on the server. Render checks `/api/ready`, which fails if the models cannot be loaded and does not depend on outside feeds.

**On the free plan, reports and photos are lost** whenever the service restarts, redeploys or sleeps, because the disk is temporary. The first visit after 15 idle minutes takes about a minute. To keep reports, use a paid plan with a persistent disk or an external database.

## API

| Endpoint | Purpose |
|---|---|
| `GET /api/zones?hazard=all` | Zones ranked by risk, with alerts |
| `GET /api/zones/{zone_id}/forecast` | Next 24 hours for one zone |
| `POST /api/simulate` | Recalculate risk for a scenario |
| `GET /api/outdoors` | Heat and lightning for the next 24 hours |
| `POST /api/rain` | Send a rain reading |
| `POST /api/alerts/seen` | An official marks an alert as seen |
| `GET /api/earthquakes/live` | Recent earthquakes |
| `GET /api/replays`, `GET /api/replays/{id}` | Past events, with 25 hourly frames each |
| `POST /api/reports`, `GET /api/reports` | Citizen and official reports |
| `GET /api/model/metrics` | How each model did on real events |
| `GET /api/metadata`, `GET /api/health`, `GET /api/ready` | Sources, feed status and startup check |

## Before any real use

- Have experts validate every model, using real forecasts instead of past weather.
- Check licences. The flood and landslide records are for non-commercial use only.
- Have occupational health and weather experts check the heat and lightning rules.
- Have a lawyer review the terms and privacy pages.
- Have fluent speakers review `frontend/hi.json` and the translations in `backend/data/messages.json`.
- Replace the shared official code with individual sign-in, and add rate limits and moderation. Reports are open to anyone.
- Strip photo metadata on the server. The form removes it, but photos sent straight to the API keep it.
- Use Survey of India boundaries. The borders on the main map use Natural Earth's India-perspective outline, which is public domain but not certified. The report form uses OpenStreetMap, whose borders differ.
- Check Open-Meteo's terms. Its free tier is for non-commercial use.

Replays are scored by a second set of models that never saw 2019. Their scores are not adjusted, so some places start above Normal or go up and down.

To rebuild the saved data, run `scripts.build_normals` (about six minutes), `scripts.build_replays` or `scripts.build_map` with `python -m`.
