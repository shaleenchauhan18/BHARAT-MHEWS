import hmac
import json
import secrets
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

import httpx
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AwareDatetime

from backend import config, database, hazard_models, outdoors, replays, services
from backend.data_sources import (
    FEED_METADATA,
    Feed,
    get_earthquakes,
    get_weather,
    keep_visitor_weather,
    weather_for,
    weather_query,
)
from backend.schemas import (
    AlertSeen,
    EarthquakeFeed,
    Hazard,
    HazardFilter,
    OutdoorFeed,
    Provenance,
    RainReading,
    Replay,
    ReplayList,
    Report,
    ReportList,
    Severity,
    SimulationFeed,
    SimulationRequest,
    ZoneFeed,
    ZoneForecast,
)
from backend.zones import ZONES, ZONES_BY_ID

Latitude = Annotated[
    float, Form(ge=config.INDIA_BOUNDS["south"], le=config.INDIA_BOUNDS["north"])
]
Longitude = Annotated[
    float, Form(ge=config.INDIA_BOUNDS["west"], le=config.INDIA_BOUNDS["east"])
]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    database.initialise()
    config.UPLOADS_PATH.mkdir(parents=True, exist_ok=True)
    await run_in_threadpool(hazard_models.load_models)
    yield


app = FastAPI(
    title="Bharat-MHEWS",
    description=config.DISCLAIMER,
    version="3.0.0",
    lifespan=lifespan,
)


def allow_origins(application: FastAPI, origins: list[str]) -> None:
    if origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST"],
            allow_headers=["Content-Type", "X-Weather-Key"],
        )


allow_origins(app, config.CORS_ORIGINS)


@app.exception_handler(RequestValidationError)
async def reject_invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:
    # Submitted values are left out: NaN cannot be encoded as JSON, and one may be an official code.
    detail = [{key: item[key] for key in ("type", "loc", "msg")} for item in error.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


def official_reports_enabled() -> bool:
    return len(config.OFFICIAL_CODE) >= config.OFFICIAL_CODE_MIN_LENGTH


@app.get("/api/ready")
def ready() -> dict[str, str]:
    try:
        hazard_models.load_models()
    except (OSError, ValueError, KeyError) as error:
        raise HTTPException(503, "The models could not be loaded") from error
    return {"status": "ready"}


@app.get("/api/health")
def health() -> dict[str, Any]:
    weather, earthquakes = get_weather(), get_earthquakes()
    return {
        "status": "ok",
        "model_trained_at": hazard_models.load_models()["trained_at"],
        "feeds": {
            "weather": services.feed_state(weather),
            "earthquakes": services.feed_state(earthquakes),
        },
    }


@app.get("/api/metadata")
def metadata() -> dict[str, Any]:
    return {
        "name": "Bharat-MHEWS",
        "disclaimer": config.DISCLAIMER,
        "zone_count": len(ZONES),
        "data_feeds": FEED_METADATA,
        "provenance_tags": {
            Provenance.live_api: "Fetched from an open API within its refresh interval",
            Provenance.cached_api: "Last successful API response, used while the API is unavailable",
            Provenance.static_reference: "Curated approximate reference value",
            Provenance.simulated_sensor: "Computed stand-in for a ground sensor that does not exist",
            Provenance.sample_fallback: "Bundled sample, used without network or cached data",
            Provenance.scenario_override: "Value entered in the scenario simulator",
            Provenance.historical_archive: "Modelled past weather from the Open-Meteo archive",
        },
        "official_reports_enabled": official_reports_enabled(),
        "tiers": [
            {"tier": tier, "minimum_score": threshold, "label": config.TIER_LABELS[tier]}
            for threshold, tier in config.TIER_THRESHOLDS
        ],
        "map": {"tile_url": config.MAP_TILE_URL, "attribution": config.MAP_ATTRIBUTION},
    }


def choose_weather(x_weather_key: Annotated[str | None, Header(max_length=100)] = None) -> Feed:
    return weather_for(x_weather_key)


Weather = Annotated[Feed, Depends(choose_weather)]


@app.get("/api/weather/source")
def weather_source() -> dict[str, str]:
    """Where a browser can get the weather itself when this server is refused."""
    return {"url": str(httpx.URL(config.WEATHER_URL, params=weather_query()))}


@app.post("/api/weather", status_code=201)
async def accept_weather(request: Request) -> dict[str, str]:
    content = bytearray()
    async for part in request.stream():
        content += part
        if len(content) > config.VISITOR_WEATHER_MAX_BYTES:
            raise HTTPException(413, "The weather is too large")
    try:
        key = await run_in_threadpool(lambda: keep_visitor_weather(json.loads(bytes(content))))
    except (ValueError, RecursionError) as error:
        raise HTTPException(422, "The weather could not be used") from error
    return {"key": key}


@app.get("/api/zones")
def zones(weather: Weather, hazard: HazardFilter = HazardFilter.all) -> ZoneFeed:
    return services.zone_feed(hazard, weather, from_visitor=weather.from_visitor)


@app.get("/api/zones/{zone_id}/forecast")
def forecast(zone_id: str, weather: Weather) -> ZoneForecast:
    zone = ZONES_BY_ID.get(zone_id)
    if zone is None:
        raise HTTPException(404, "Unknown zone")
    return services.zone_forecast(zone, weather)


@app.get("/api/outdoors")
def outdoor_hours(weather: Weather) -> OutdoorFeed:
    return outdoors.outdoor_feed(weather, datetime.now(UTC).timestamp())


@app.get("/api/replays")
def replay_list() -> ReplayList:
    return ReplayList(replays=list(replays.SCENARIOS.values()))


@app.get("/api/replays/{replay_id}")
def replay(replay_id: str) -> Replay:
    if replay_id not in replays.SCENARIOS:
        raise HTTPException(404, "Unknown replay")
    return replays.build_replay(replay_id)


@app.get("/api/earthquakes/live")
def earthquakes(
    days: Annotated[int, Query(ge=1, le=config.EARTHQUAKE_LOOKBACK_DAYS)] = 7,
    min_magnitude: Annotated[float, Query(ge=config.EARTHQUAKE_MIN_MAGNITUDE, le=10)] = 3.0,
) -> EarthquakeFeed:
    return services.earthquake_feed(days, min_magnitude)


@app.post("/api/simulate")
def simulate(request: SimulationRequest, weather: Weather) -> SimulationFeed:
    unknown = sorted(set(request.zone_ids or []) - set(ZONES_BY_ID))
    if unknown:
        raise HTTPException(422, f"Unknown zones: {', '.join(unknown)}")
    return services.simulate(request, weather)


@app.get("/api/model/metrics")
def model_metrics() -> dict[str, Any]:
    models = hazard_models.load_models()
    return {
        "trained_at": models["trained_at"],
        "training_data": "real_events",
        "training_period": models["period"],
        "caveat": config.MODEL_CAVEAT,
        "tests": {name: model["test"] for name, model in models["hazards"].items()},
        "hazards": {
            **{
                name: {"method": "ml", **hazard_models.metrics(name)} for name in models["hazards"]
            },
            "earthquake": {
                "method": "rule_based",
                "note": "Seismic-zone baseline plus observed events. No prediction and no ML metrics.",
            },
        },
    }


def photo_extension(content: bytes) -> str | None:
    if content.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return ".webp"
    return None


def to_report(row: Any) -> Report:
    return Report(
        id=row["id"],
        hazard=row["hazard"],
        description=row["description"],
        lat=round(row["lat"], 2),
        lon=round(row["lon"], 2),
        has_photo=row["photo_name"] is not None,
        status=row["status"],
        zone_id=row["zone_id"] or services.nearest_zone(row)[0].id,
        severity=row["severity"],
        reporter_role=row["reporter_role"],
        observed_at=row["observed_at"],
        created_at=row["created_at"],
    )


def check_official_code(code: str) -> None:
    if not official_reports_enabled():
        raise HTTPException(403, "Field official reports are not enabled on this server")
    if not hmac.compare_digest(code.encode(), config.OFFICIAL_CODE.encode()):
        raise HTTPException(403, "The field official code is not correct")


def check_submission(
    zone_id: str | None, observed_at: datetime | None, official_code: str | None
) -> None:
    if official_code is not None:
        check_official_code(official_code)
    if zone_id is not None and zone_id not in ZONES_BY_ID:
        raise HTTPException(422, "Unknown zone")
    latest = datetime.now(UTC) + timedelta(seconds=config.CLOCK_SKEW_SECONDS)
    if observed_at is not None and observed_at > latest:
        raise HTTPException(422, "The report time is in the future. Check the device clock")


@app.post("/api/rain", status_code=201)
def create_rain_reading(
    rain_mm: Annotated[float, Form(ge=0, le=config.RAIN_READING_MAX_MM)],
    lat: Latitude,
    lon: Longitude,
    zone_id: Annotated[str | None, Form()] = None,
    client_id: Annotated[UUID | None, Form()] = None,
    observed_at: Annotated[AwareDatetime | None, Form()] = None,
    official_code: Annotated[str | None, Form(max_length=200)] = None,
) -> RainReading:
    check_submission(zone_id, observed_at, official_code)
    row = database.add_rain_reading(
        zone_id=zone_id or services.nearest_zone({"lat": lat, "lon": lon})[0].id,
        lat=lat,
        lon=lon,
        rain_mm=rain_mm,
        official=official_code is not None,
        client_id=str(client_id) if client_id else None,
        observed_at=observed_at,
    )
    distance = services.rain_distance_km(row)
    return RainReading(
        id=row["id"],
        zone_id=row["zone_id"],
        rain_mm=row["rain_mm"],
        official=bool(row["official"]),
        distance_km=round(distance, 1),
        used=distance <= config.RAIN_READING_RADIUS_KM,
        observed_at=row["observed_at"],
    )


@app.post("/api/alerts/seen")
def mark_alert_seen(
    zone_id: Annotated[str, Form()],
    hazard: Annotated[Hazard, Form()],
    official_code: Annotated[str, Form(max_length=200)],
) -> AlertSeen:
    check_official_code(official_code)
    now = datetime.now(UTC)
    if not database.mark_alert_seen(zone_id, hazard.value, now):
        raise HTTPException(404, "There is no current alert for this place and hazard")
    return AlertSeen(zone_id=zone_id, hazard=hazard, seen_at=now)


@app.post("/api/reports", status_code=201)
def create_report(
    response: Response,
    hazard: Annotated[Hazard, Form()],
    description: Annotated[str, Form(max_length=1000)],
    lat: Latitude,
    lon: Longitude,
    zone_id: Annotated[str | None, Form()] = None,
    severity: Annotated[Severity, Form()] = Severity.moderate,
    client_id: Annotated[UUID | None, Form()] = None,
    observed_at: Annotated[AwareDatetime | None, Form()] = None,
    official_code: Annotated[str | None, Form(max_length=200)] = None,
    photo: Annotated[UploadFile | None, File()] = None,
) -> Report:
    report_key = str(client_id) if client_id else None
    if report_key and (existing := database.find_report(report_key)):
        response.status_code = 200
        return to_report(existing)
    check_submission(zone_id, observed_at, official_code)
    text = description.strip()
    if len(text) < 5:
        raise HTTPException(422, "Description must have at least 5 characters")
    photo_path = None
    if photo is not None:
        content = photo.file.read(config.MAX_PHOTO_BYTES + 1)
        if len(content) > config.MAX_PHOTO_BYTES:
            raise HTTPException(413, "Photo must be 5 MB or smaller")
        extension = photo_extension(content)
        if extension is None:
            raise HTTPException(415, "Photo must be JPEG, PNG or WebP")
        photo_path = config.UPLOADS_PATH / f"{secrets.token_hex(16)}{extension}"
        photo_path.write_bytes(content)
    try:
        row = database.add_report(
            hazard=hazard.value,
            description=text,
            lat=lat,
            lon=lon,
            photo_name=photo_path.name if photo_path else None,
            zone_id=zone_id or services.nearest_zone({"lat": lat, "lon": lon})[0].id,
            severity=severity.value,
            official=official_code is not None,
            client_id=report_key,
            observed_at=observed_at,
        )
    except sqlite3.IntegrityError:
        if photo_path:
            photo_path.unlink(missing_ok=True)
        existing = database.find_report(report_key) if report_key else None
        if existing is None:
            raise
        response.status_code = 200
        return to_report(existing)
    except Exception:
        if photo_path:
            photo_path.unlink(missing_ok=True)
        raise
    return to_report(row)


@app.get("/api/reports")
def reports(
    hazard: Hazard | None = None, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> ReportList:
    rows = database.list_reports(hazard.value if hazard else None, limit)
    return ReportList(count=len(rows), reports=[to_report(row) for row in rows])


class PageFiles(StaticFiles):
    """Serve page files so that browsers check for a newer version every time."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/", PageFiles(directory=config.FRONTEND, html=True, check_dir=False), name="frontend")
