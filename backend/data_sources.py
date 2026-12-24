import hashlib
import json
import logging
import math
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from functools import lru_cache
from itertools import pairwise
from typing import Any

import httpx

from backend import config, database
from backend.schemas import Provenance
from backend.zones import ZONES, Zone

logger = logging.getLogger("uvicorn.error")

IST = timezone(timedelta(hours=5, minutes=30))
HOUR = 3600
HISTORY_HOURS = 72
FORECAST_HOURS = 24
WEATHER_VARIABLES = (
    "temperature_2m",
    "relative_humidity_2m",
    "precipitation",
    "pressure_msl",
    "wind_speed_10m",
    "wind_gusts_10m",
    "cape",
    "soil_moisture_9_to_27cm",
    "vapour_pressure_deficit",
)
OUTDOOR_VARIABLES = ("weather_code", "shortwave_radiation")
FORECAST_VARIABLES = (*WEATHER_VARIABLES, *OUTDOOR_VARIABLES)
SAMPLE_EARTHQUAKES = [
    {
        "id": "sample-bhuj-2001",
        "magnitude": 7.7,
        "depth_km": 16.0,
        "place": "SAMPLE: historical 2001 Bhuj earthquake, Gujarat",
        "time": 980478400.0,
        "lat": 23.419,
        "lon": 70.232,
        "url": "",
        "tsunami_flag": False,
    },
    {
        "id": "sample-nepal-2015",
        "magnitude": 7.8,
        "depth_km": 8.2,
        "place": "SAMPLE: historical 2015 Gorkha earthquake, Nepal",
        "time": 1429942285.0,
        "lat": 28.231,
        "lon": 84.731,
        "url": "",
        "tsunami_flag": False,
    },
]


@dataclass(frozen=True)
class Feed:
    payload: Any
    status: Provenance
    fetched_at: float | None
    from_visitor: bool = False

    @property
    def fetched_datetime(self) -> datetime | None:
        return None if self.fetched_at is None else datetime.fromtimestamp(self.fetched_at, UTC)

    @property
    def age_seconds(self) -> int | None:
        return None if self.fetched_at is None else max(0, int(time.time() - self.fetched_at))


_locks = {"weather": threading.Lock(), "earthquakes": threading.Lock()}
_last_failure: dict[str, float] = {}


def reset_failures() -> None:
    _last_failure.clear()


def create_client() -> httpx.Client:
    return httpx.Client(timeout=config.HTTP_TIMEOUT_SECONDS)


def request_json(url: str, parameters: dict[str, Any]) -> Any:
    with create_client() as client:
        for attempt in range(config.HTTP_ATTEMPTS):
            try:
                response = client.get(url, params=parameters)
                response.raise_for_status()
                return response.json()
            except (httpx.HTTPError, ValueError):
                if attempt == config.HTTP_ATTEMPTS - 1:
                    raise
    raise RuntimeError("No HTTP attempts were configured")


def describe_error(error: Exception) -> str:
    if isinstance(error, httpx.HTTPStatusError):
        return f"HTTP {error.response.status_code} {error.response.text[:160]}"
    return type(error).__name__


def load_feed(
    key: str,
    ttl_seconds: int,
    fetch: Callable[[], Any],
    is_usable: Callable[[Any], bool],
    sample: Callable[[], Any],
) -> Feed:
    with _locks[key]:
        cached = database.read_cache(key)
        usable_cache = cached if cached and is_usable(cached[0]) else None
        now = time.time()
        recently_failed = now - _last_failure.get(key, 0) < config.RETRY_AFTER_FAILURE_SECONDS
        if usable_cache and now - usable_cache[1] < ttl_seconds and not recently_failed:
            return Feed(usable_cache[0], Provenance.live_api, usable_cache[1])
        if not recently_failed:
            try:
                payload = fetch()
                if not is_usable(payload):
                    raise ValueError("Response does not cover the required period")
                database.write_cache(key, payload, now)
                _last_failure.pop(key, None)
                return Feed(payload, Provenance.live_api, now)
            except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError) as error:
                logger.warning("%s feed unavailable: %s", key, describe_error(error))
                _last_failure[key] = now
        if usable_cache:
            return Feed(usable_cache[0], Provenance.cached_api, usable_cache[1])
        return Feed(sample(), Provenance.sample_fallback, None)


def weather_query() -> dict[str, Any]:
    return {
        "latitude": ",".join(str(zone.lat) for zone in ZONES),
        "longitude": ",".join(str(zone.lon) for zone in ZONES),
        "hourly": ",".join(FORECAST_VARIABLES),
        "past_days": 7,
        "forecast_days": 3,
        "timeformat": "unixtime",
        "timezone": "GMT",
        "wind_speed_unit": "kmh",
    }


def arrange_weather(results: list[dict[str, Any]]) -> dict[str, dict[str, list]]:
    if len(results) != len(ZONES):
        raise ValueError("Weather response has the wrong number of zones")
    return {
        zone.id: {
            "time": result["hourly"]["time"],
            **{name: result["hourly"][name] for name in FORECAST_VARIABLES},
        }
        for zone, result in zip(ZONES, results, strict=True)
    }


def fetch_weather() -> dict[str, dict[str, list]]:
    return arrange_weather(request_json(config.WEATHER_URL, weather_query()))


# The widest values a reading can have. Anything outside is refused.
PLAUSIBLE = {
    "temperature_2m": (-60, 60),
    "relative_humidity_2m": (0, 100),
    "precipitation": (0, 400),
    "pressure_msl": (850, 1100),
    "wind_speed_10m": (0, 400),
    "wind_gusts_10m": (0, 500),
    "cape": (0, 15000),
    "soil_moisture_9_to_27cm": (0, 1),
    "vapour_pressure_deficit": (0, 20),
    "weather_code": (0, 99),
    "shortwave_radiation": (0, 1500),
}
_visitor_weather: OrderedDict[str, Feed] = OrderedDict()
_visitor_lock = threading.Lock()


def is_reading(value: Any, low: float, high: float) -> bool:
    if value is None:
        return True
    return isinstance(value, int | float) and not isinstance(value, bool) and low <= value <= high


def keep_visitor_weather(results: Any) -> str:
    """Keep weather that a visitor's browser fetched, and return the key that unlocks it.

    Only requests with that key use it, so one visitor can never change what others see.
    """
    try:
        payload = arrange_weather(results)
        for series in payload.values():
            hours = len(series["time"])
            if hours > 400 or any(
                later - earlier != HOUR for earlier, later in pairwise(series["time"])
            ):
                raise ValueError("The times are not hourly")
            for name, (low, high) in PLAUSIBLE.items():
                if not all(is_reading(value, low, high) for value in series[name]):
                    raise ValueError(f"{name} has a value that cannot be real")
        usable = weather_is_usable(payload)
    except (KeyError, TypeError, IndexError, AttributeError) as error:
        raise ValueError("The weather is not in the expected form") from error
    if not usable:
        raise ValueError("The weather does not cover the required period")
    key = secrets.token_urlsafe(24)
    with _visitor_lock:
        _visitor_weather[key] = Feed(
            payload, Provenance.live_api, time.time(), from_visitor=True
        )
        while len(_visitor_weather) > config.VISITOR_WEATHER_LIMIT:
            _visitor_weather.popitem(last=False)
    return key


def weather_for(key: str | None) -> Feed:
    """Use the server's own live weather, or else what this visitor's browser sent."""
    own = get_weather()
    if own.status == Provenance.live_api or key is None:
        return own
    with _visitor_lock:
        sent = _visitor_weather.get(key)
    if sent and time.time() - sent.fetched_at < config.VISITOR_WEATHER_SECONDS:
        return sent
    return own


def current_index(times: list[float], now: float | None = None) -> int:
    moment = time.time() if now is None else now
    return int((moment - times[0]) // HOUR)


def weather_is_usable(payload: Any) -> bool:
    if not isinstance(payload, dict) or set(payload) != {zone.id for zone in ZONES}:
        return False
    for series in payload.values():
        times = series["time"]
        if not times or any(
            len(series.get(name, ())) != len(times) for name in FORECAST_VARIABLES
        ):
            return False
        index = current_index(times)
        if index < HISTORY_HOURS or index + FORECAST_HOURS >= len(times):
            return False
        if series["temperature_2m"][index] is None:
            return False
    return True


@lru_cache(maxsize=1)
def load_normals() -> dict[str, dict[str, list[float]]]:
    return json.loads(config.NORMALS_PATH.read_text(encoding="utf-8"))["zones"]


def sample_weather() -> dict[str, dict[str, list]]:
    start = (int(time.time()) // HOUR - 7 * 24) * HOUR
    times = [start + hour * HOUR for hour in range(10 * 24)]
    payload = {}
    for zone in ZONES:
        normals = load_normals()[zone.id]
        temperatures, sunlight = [], []
        for moment in times:
            local = datetime.fromtimestamp(moment, IST)
            mean = normals["mean_c"][local.month - 1]
            amplitude = normals["max_c"][local.month - 1] - mean
            phase = math.cos((local.hour + local.minute / 60 - 14.5) * math.pi / 12)
            temperatures.append(round(mean + amplitude * phase, 1))
            sunlight.append(round(max(0.0, 700 * math.cos((local.hour - 12) * math.pi / 12))))
        size = len(times)
        payload[zone.id] = {
            "time": times,
            "temperature_2m": temperatures,
            "relative_humidity_2m": [60] * size,
            "precipitation": [0.0] * size,
            "pressure_msl": [1010.0] * size,
            "wind_speed_10m": [8.0] * size,
            "wind_gusts_10m": [16.0] * size,
            "cape": [100.0] * size,
            "weather_code": [0] * size,
            "shortwave_radiation": sunlight,
            "soil_moisture_9_to_27cm": [0.25] * size,
            "vapour_pressure_deficit": [
                round(saturation_vapour_pressure(value) * 0.4, 2) for value in temperatures
            ],
        }
    return payload


def saturation_vapour_pressure(temperature_c: float) -> float:
    return 0.6108 * math.exp(17.27 * temperature_c / (temperature_c + 237.3))


def get_weather() -> Feed:
    return load_feed(
        "weather", config.WEATHER_TTL_SECONDS, fetch_weather, weather_is_usable, sample_weather
    )


def fetch_earthquakes() -> list[dict[str, Any]]:
    start = datetime.now(UTC) - timedelta(days=config.EARTHQUAKE_LOOKBACK_DAYS)
    document = request_json(
        config.EARTHQUAKE_URL,
        {
            "format": "geojson",
            "starttime": start.strftime("%Y-%m-%dT%H:%M:%S"),
            "minmagnitude": config.EARTHQUAKE_MIN_MAGNITUDE,
            "orderby": "time",
            "limit": 2000,
            **config.EARTHQUAKE_BOUNDS,
        },
    )
    events = []
    for feature in document["features"]:
        properties = feature["properties"]
        longitude, latitude, depth = feature["geometry"]["coordinates"]
        if properties["mag"] is None or properties.get("type") != "earthquake":
            continue
        events.append(
            {
                "id": feature["id"],
                "magnitude": float(properties["mag"]),
                "depth_km": max(0.0, float(depth or 0)),
                "place": properties["place"] or "Location not named",
                "time": properties["time"] / 1000,
                "lat": float(latitude),
                "lon": float(longitude),
                "url": properties["url"] or "",
                "tsunami_flag": bool(properties.get("tsunami")),
            }
        )
    return events


def get_earthquakes() -> Feed:
    return load_feed(
        "earthquakes",
        config.EARTHQUAKE_TTL_SECONDS,
        fetch_earthquakes,
        lambda payload: isinstance(payload, list),
        lambda: SAMPLE_EARTHQUAKES,
    )


def sensor_offset(zone: Zone, sensor: str) -> float:
    digest = hashlib.sha256(f"{config.RANDOM_SEED}:{zone.id}:{sensor}".encode()).digest()
    return int.from_bytes(digest[:4]) / 2**32 * 0.1 - 0.05


def simulated_basin_saturation(zone: Zone, soil_moisture: float, rain_72h: float) -> float:
    level = 0.05 + 0.9 * soil_moisture + 0.4 * min(rain_72h / 300, 1)
    return min(1.0, max(0.0, level + sensor_offset(zone, "basin")))


def simulated_pore_pressure(zone: Zone, soil_moisture: float, rain_72h: float) -> float:
    level = 40 * soil_moisture + 25 * min(rain_72h / 250, 1.4)
    return max(0.0, level * (1 + 2 * sensor_offset(zone, "pore")))


FEED_METADATA = [
    {
        "name": "Weather and modelled soil moisture",
        "provider": "Open-Meteo Forecast API",
        "type": "live_open_api",
        "url": "https://open-meteo.com/",
        "licence": "CC BY 4.0; free tier is for non-commercial use",
        "used_for": ["flood", "cyclone", "landslide", "heatwave", "wildfire"],
        "note": "Values come from weather models, not zone-level instruments.",
    },
    {
        "name": "Recent earthquakes",
        "provider": "USGS Earthquake Catalog API",
        "type": "live_open_api",
        "url": "https://earthquake.usgs.gov/fdsnws/event/1/",
        "licence": "US public domain",
        "used_for": ["earthquake"],
        "note": "Covers India, neighbouring regions, Sumatra and Makran.",
    },
    {
        "name": "River-basin saturation gauge",
        "provider": "Bharat-MHEWS simulator",
        "type": "simulated_ground_sensor",
        "url": None,
        "licence": None,
        "used_for": [],
        "note": "No physical sensor exists. Shown as an example. It does not affect any score.",
    },
    {
        "name": "Slope pore-pressure sensor",
        "provider": "Bharat-MHEWS simulator",
        "type": "simulated_ground_sensor",
        "url": None,
        "licence": None,
        "used_for": [],
        "note": "No physical sensor exists. Shown as an example. It does not affect any score.",
    },
    {
        "name": "Terrain, coast, vegetation and seismic attributes",
        "provider": "Curated approximations",
        "type": "static_reference",
        "url": None,
        "licence": None,
        "used_for": ["flood", "cyclone", "landslide", "earthquake", "wildfire"],
        "note": "Representative values for each zone, not surveyed measurements.",
    },
    {
        "name": "Monthly temperature normals, 2021-2025",
        "provider": "Open-Meteo Historical Weather API",
        "type": "static_reference",
        "url": "https://open-meteo.com/en/docs/historical-weather-api",
        "licence": "CC BY 4.0",
        "used_for": ["heatwave"],
        "note": "Five-year means, not official 30-year IMD climatology.",
    },
]
