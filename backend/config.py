import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
DB_PATH = BACKEND / "mhews.db"
NORMALS_PATH = BACKEND / "data" / "normals.json"
UPLOADS_PATH = BACKEND / "uploads"
HAZARD_MODELS_PATH = BACKEND / "data" / "hazard_models.json"
REPLAY_MODELS_PATH = BACKEND / "data" / "replay_models.json"
REPLAYS_PATH = BACKEND / "data" / "replays.json"
MESSAGES_PATH = BACKEND / "data" / "messages.json"

WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
EARTHQUAKE_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"

WEATHER_TTL_SECONDS = 15 * 60
EARTHQUAKE_TTL_SECONDS = 2 * 60
RETRY_AFTER_FAILURE_SECONDS = 60
VISITOR_WEATHER_SECONDS = 60 * 60
VISITOR_WEATHER_LIMIT = 20
VISITOR_WEATHER_MAX_BYTES = 3 * 1024 * 1024
HTTP_TIMEOUT_SECONDS = 8.0
HTTP_ATTEMPTS = 2

EARTHQUAKE_LOOKBACK_DAYS = 30
EARTHQUAKE_MIN_MAGNITUDE = 3.0
EARTHQUAKE_BOUNDS = {
    "minlatitude": -12,
    "maxlatitude": 40,
    "minlongitude": 55,
    "maxlongitude": 105,
}
INDIA_BOUNDS = {"south": 6.0, "north": 37.5, "west": 68.0, "east": 97.5}

TIER_THRESHOLDS = ((75.0, "red"), (50.0, "orange"), (30.0, "yellow"), (0.0, "green"))
TIER_LABELS = {
    "green": "Normal",
    "yellow": "Watch / Be Updated",
    "orange": "Alert / Be Prepared",
    "red": "Action / Take Action",
}

MAX_PHOTO_BYTES = 5 * 1024 * 1024
OFFICIAL_CODE = os.environ.get("MHEWS_OFFICIAL_CODE", "")
OFFICIAL_CODE_MIN_LENGTH = 8
CLOCK_SKEW_SECONDS = 5 * 60

CORS_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in os.environ.get("MHEWS_CORS_ORIGINS", "").split(",")
    if origin.strip()
]

ALERT_MINIMUM_SCORE = 30.0
ALERT_VALID_HOURS = 6
CONFIRMATION_HOURS = 24
CONFIRMATION_RADIUS_KM = 100.0
RAIN_READING_HOURS = 24
RAIN_READING_RADIUS_KM = 30.0
RAIN_READING_MAX_MM = 1000.0
ALERT_EPISODE_HOURS = 6
RANDOM_SEED = 42

MAP_TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
MAP_ATTRIBUTION = "© OpenStreetMap contributors"

DISCLAIMER = (
    "Decision-support demonstration, not an official warning service. "
    "Follow IMD, NCS, INCOIS, CWC and NDMA for official alerts."
)
MODEL_CAVEAT = (
    "Each year was scored by a model that had not seen it. The test used past weather, which is "
    "more exact than a forecast, so live results will be worse."
)
