# Bharat-MHEWS

An all-India dashboard that scores six natural hazards in 24 monitoring zones.

**This is a decision-support demonstration, not an official warning service.** Follow IMD, NCS, INCOIS, CWC and NDMA for official alerts.

## Run it

You need Python 3.11 or later. These commands use PowerShell, from the project folder:

```powershell
py -V:3.14 -m venv venv
.\venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\venv\Scripts\python.exe -m backend.ml_model
.\venv\Scripts\python.exe -m uvicorn backend.main:app --port 8000
```

Open <http://127.0.0.1:8000>. The API reference is at `/docs`.

## Test it

```powershell
.\venv\Scripts\python.exe -m pytest tests -q
```

Tests use fake API responses and a temporary database, so they need no network and leave your data alone.

## Where the data comes from

| Data | Source |
|---|---|
| Weather and modelled soil moisture | Live, Open-Meteo |
| Recent earthquakes | Live, USGS |
| Basin saturation and slope pore pressure | **Simulated.** No physical sensors exist. |
| Terrain, coast, vegetation and seismic zone | Curated approximations |
| Monthly temperature normals | Open-Meteo archive, 2021–2025 means |

If an API fails, the app uses its last saved response, then bundled sample data. Every value carries a tag showing which one it is. `GET /api/metadata` lists the sources and tags.

## How scores work

- **Flood, cyclone, landslide, heatwave and wildfire** scores are calibrated probabilities from gradient-boosted models, scaled to 0–100.
- **Earthquake** scores follow rules: a baseline for the seismic zone, plus the effect of events that have already happened. They predict nothing.
- **Composite** is `max + 0.15 × second × (100 − max) / 100`, so one severe hazard is never averaged away.

| Score | Tier |
|---|---|
| 0–29 | Green, Normal |
| 30–49 | Yellow, Watch |
| 50–74 | Orange, Alert |
| 75–100 | Red, Take action |

**The models are trained on synthetic data.** Their metrics show how well they recover the rules in `backend/data_generator.py`, not how well they forecast real disasters. Real use would need labelled historical events and expert validation.

Data is split by site before anything is fitted, so no preprocessing step sees test rows.

## API

| Endpoint | Purpose |
|---|---|
| `GET /api/zones?hazard=all` | Zones ranked by risk |
| `GET /api/zones/{zone_id}/forecast` | Next 24 hours for one zone |
| `GET /api/earthquakes/live` | Recent earthquakes |
| `POST /api/simulate` | Recalculate risk for a scenario |
| `GET /api/model/metrics` | Model metrics and feature importances |
| `POST /api/reports`, `GET /api/reports` | Citizen reports |
| `GET /api/metadata`, `GET /api/health` | Sources and status |

## Before public use

- Replace the map tiles (`MAP_TILE_URL` in `backend/config.py`). OpenStreetMap's borders differ from the Survey of India's.
- Check Open-Meteo's terms. Its free tier is for non-commercial use.
- Add sign-in, rate limits and moderation to citizen reports. They are open and unverified, and uploaded photos keep their embedded metadata.

To rebuild the temperature normals, run `.\venv\Scripts\python.exe -m scripts.build_normals`. It takes about six minutes because it stays within the archive's request limits.
