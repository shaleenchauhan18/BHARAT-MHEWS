# Bharat-MHEWS

**An all-India multi-hazard early-warning dashboard, built as a portfolio demonstration.**

![The home page, showing a check of one area beside the map of India](docs/dashboard.png)

It scores flood, cyclone, landslide, heatwave, earthquake and wildfire risk in 24 monitoring zones, then turns those scores into alerts, field verification and a printable situation report.

> **This is not an official warning service.** It is not connected to SACHET or any government system, and it sends no messages. For real alerts, follow [SACHET](https://sachet.ndma.gov.in/), IMD, NCS, INCOIS, CWC and NDMA. In an emergency in India, call 112.

## What it does

Each page answers one question:

| Page | Question |
|---|---|
| **Right now** | Is my area at risk, and what should I do? |
| **Working outside** | Which hours are too hot or stormy for farm, building or delivery work? |
| **Past disasters** | How did the scores change before Cyclone Fani (2019), the Uttarakhand disaster (2021) and the North India heatwave (2024)? |
| **What if?** | Which places would a cyclone, extreme rain, severe heat or an earthquake hit hardest? |
| **About** | Why this exists, how it works and what testing showed. Links to data, terms and privacy |

Selecting a place shows its alerts with advice, an SMS preview in English, Hindi, Tamil, Bengali and Assamese, its scores and the next 24 hours.

The whole site is in English and Hindi. Advice can be read aloud or shared on WhatsApp, always marked as a demo. It can be installed on a phone and opens without a connection.

Anyone can report a hazard or a rain measurement, even while offline. A one- or two-page situation report prints for India or one state.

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
| Map outline | **Reference**, public domain | Natural Earth |
| Terrain, coast, vegetation, seismic zone | **Reference**, hand-curated approximations | This project |
| Basin saturation, slope pore pressure | **Simulated.** No physical sensors exist | This project |
| Flood training data | **Real**, 126 recorded floods | India Flood Inventory, IIT Delhi |
| Other training data | **Synthetic**, not real disasters | This project |

If a live feed fails, the app uses its last saved response, then bundled sample data. Every value is tagged with its source.

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        OM[Open-Meteo weather]
        US[USGS earthquakes]
        AR[Saved archive weather]
        SY[Synthetic training data]
        IF[Recorded floods 2018 to 2021]
    end
    subgraph Backend["FastAPI backend"]
        FD[Feeds with cache and fallback]
        ML[Flood model and four synthetic-data models]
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
    SY -->|trains four models| ML
    IF -->|trains flood model| ML
    ML -->|hazard scores| RK
    EQ -->|shaking score| RK
    RK -->|scores of 30 or more| AL
    DB -->|field reports| AL
    AL -->|JSON| UI
    QU -->|sends when online| DB
    UI -->|print| PDF
```

## Scores and tiers

Each hazard scores 0–100. The composite is `max + 0.15 × second × (100 − max) / 100`, so one severe hazard is never averaged away.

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

## Model metrics

| Hazard | Method | Tested on | Recall | Precision | F1 | ROC AUC |
|---|---|---|---|---|---|---|
| **Flood** | Logistic regression | **72 recorded floods** | 0.47 | 0.09 | 0.15 | 0.88 |
| Cyclone | Gradient boosting | Synthetic data | 0.69 | 0.80 | 0.74 | 0.92 |
| Landslide | Gradient boosting | Synthetic data | 0.65 | 0.78 | 0.71 | 0.92 |
| Heatwave | Gradient boosting | Synthetic data | 0.82 | 0.88 | 0.85 | 0.95 |
| Wildfire | Gradient boosting | Synthetic data | 0.66 | 0.77 | 0.71 | 0.94 |
| Earthquake | Rules | – | – | – | – | – |

**Do not compare flood with the others.** The synthetic figures only show how well a model recovers the invented rules in `backend/data_generator.py`. Flood looks worst because it is the only one tested on reality. Its precision compares floods caught with quiet days wrongly flagged.

### How the flood model was tested

It was trained on 126 floods from 2018–2021 and tested once on 72 floods from 2022–2023, using the [India Flood Inventory](https://doi.org/10.5281/zenodo.4742142) (IIT Delhi, CC BY-NC 4.0) and Open-Meteo archive weather. Alarm levels were set on quiet training days, so each method raises a similar number of false alarms.

| Method | Caught at Watch | Quiet days flagged | ROC AUC |
|---|---|---|---|
| **New flood model** | 34 of 72 | 2.0% | 0.88 |
| First model, trained on synthetic data | 25 of 72 | 2.0% | 0.80 |
| Rain in 24 hours, nothing else | 32 of 72 | 2.2% | 0.87 |

- **Better than the first model.** The gain in AUC is 0.05–0.11 (95% range).
- **Not proven better than rain alone.** The difference is −0.01 to 0.03, which could be chance.
- **It still misses more than half of recorded floods.** Six other designs, including gradient boosting, gave similar results on the training years. One caught a few more floods at the strictest level, but not at the others. This suggests the weather data is the limit, so the simplest design was kept.

How a flood was counted:

- It is caught if the score reached the level between the day before the record and its end.
- Records longer than 3 days are left out because their dates are too vague. This removes some major disasters.
- Records depend on reporting, so some false alarms may be floods nobody recorded.

Run `python -m scripts.train_floods` to repeat the training and test. The first run takes about eight minutes because it stays within the archive's request limits. `python -m scripts.evaluate_floods` tests the first model on all six years, where it caught 32 of 198.

Earthquakes cannot be predicted. That score combines a seismic-zone baseline with events that have already happened.

## Run it locally

You need Python 3.11 or later. These commands use PowerShell, from the project folder:

```powershell
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\venv\Scripts\python.exe -m uvicorn backend.main:app --port 8000
```

Open <http://127.0.0.1:8000>. The API reference is at `/docs`. The first start trains the models, which takes under a minute on a typical laptop.

### Settings

All are optional environment variables.

| Name | Purpose |
|---|---|
| `MHEWS_OFFICIAL_CODE` | Code for field officials, at least 8 characters. Without it, only citizen reports are accepted |
| `MHEWS_CORS_ORIGINS` | Other websites allowed to call the API, separated by commas. The dashboard itself needs none |
| `MHEWS_TRAIN_WORKERS` | Models to train at once. Use 1 on small servers |

## Test it

```powershell
.\venv\Scripts\python.exe -m pytest tests -q
```

Tests use fake API responses and a temporary database, so they need no network and leave your data alone.

## Deploy to Render

1. Push this repository to GitHub.
2. In Render, choose **New → Blueprint** and select the repository. Render reads `render.yaml`.
3. Copy the generated `MHEWS_OFFICIAL_CODE` from the service's environment settings.

The models are trained during the build. If they are missing, unreadable or out of date at startup, the app trains them again before it accepts traffic. Render checks `/api/ready`, which does not depend on outside feeds.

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
| `GET /api/model/metrics` | Model metrics and feature importances |
| `GET /api/metadata`, `GET /api/health`, `GET /api/ready` | Sources, feed status and startup check |

## Before any real use

- Train the other hazards on real events, and have experts validate every model.
- Check licences. The flood records are for non-commercial use only.
- Have occupational health and weather experts check the heat and lightning rules.
- Have a lawyer review the terms and privacy pages.
- Have fluent speakers review `frontend/hi.json` and the translations in `backend/data/messages.json`.
- Replace the shared official code with individual sign-in, and add rate limits and moderation. Reports are open to anyone.
- Strip photo metadata on the server. The form removes it, but photos sent straight to the API keep it.
- Use Survey of India boundaries. The main map uses Natural Earth's India-perspective outline, which is public domain but not certified. The report form uses OpenStreetMap, whose borders differ.
- Check Open-Meteo's terms. Its free tier is for non-commercial use.

Replay scores are not adjusted, so some zones start above Green or dip overnight. The archive has no storm energy (CAPE), so the heatwave model uses its training median.

To rebuild the saved data, run `scripts.build_normals` (about six minutes), `scripts.build_replays` or `scripts.build_map` with `python -m`.
