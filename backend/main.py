import logging
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles

from backend import config, database, ml_model, services
from backend.data_sources import FEED_METADATA, get_earthquakes, get_weather
from backend.schemas import (
    EarthquakeFeed,
    Hazard,
    HazardFilter,
    Provenance,
    Report,
    ReportList,
    SimulationFeed,
    SimulationRequest,
    ZoneFeed,
    ZoneForecast,
)
from backend.zones import ZONES, ZONES_BY_ID

logger = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    database.initialise()
    config.UPLOADS_PATH.mkdir(parents=True, exist_ok=True)
    if not config.MODEL_PATH.exists():
        logger.info("No trained models found. Training them now.")
    await run_in_threadpool(ml_model.get_bundle)
    yield


app = FastAPI(
    title="Bharat-MHEWS",
    description=config.DISCLAIMER,
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/api/health")
def health() -> dict[str, Any]:
    weather, earthquakes = get_weather(), get_earthquakes()
    return {
        "status": "ok",
        "model_trained_at": ml_model.get_bundle()["trained_at"],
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
        },
        "tiers": [
            {"tier": tier, "minimum_score": threshold, "label": config.TIER_LABELS[tier]}
            for threshold, tier in config.TIER_THRESHOLDS
        ],
        "map": {"tile_url": config.MAP_TILE_URL, "attribution": config.MAP_ATTRIBUTION},
    }


@app.get("/api/zones")
def zones(hazard: HazardFilter = HazardFilter.all) -> ZoneFeed:
    return services.zone_feed(hazard)


@app.get("/api/zones/{zone_id}/forecast")
def forecast(zone_id: str) -> ZoneForecast:
    zone = ZONES_BY_ID.get(zone_id)
    if zone is None:
        raise HTTPException(404, "Unknown zone")
    return services.zone_forecast(zone)


@app.get("/api/earthquakes/live")
def earthquakes(
    days: Annotated[int, Query(ge=1, le=config.EARTHQUAKE_LOOKBACK_DAYS)] = 7,
    min_magnitude: Annotated[float, Query(ge=config.EARTHQUAKE_MIN_MAGNITUDE, le=10)] = 3.0,
) -> EarthquakeFeed:
    return services.earthquake_feed(days, min_magnitude)


@app.post("/api/simulate")
def simulate(request: SimulationRequest) -> SimulationFeed:
    unknown = sorted(set(request.zone_ids or []) - set(ZONES_BY_ID))
    if unknown:
        raise HTTPException(422, f"Unknown zones: {', '.join(unknown)}")
    return services.simulate(request)


@app.get("/api/model/metrics")
def model_metrics() -> dict[str, Any]:
    bundle = ml_model.get_bundle()
    return {
        "trained_at": bundle["trained_at"],
        "training_data": "synthetic",
        "caveat": config.MODEL_CAVEAT,
        "decision_threshold": 0.5,
        "hazards": {
            **{name: {"method": "ml", **values} for name, values in bundle["metrics"].items()},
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
        created_at=row["created_at"],
    )


@app.post("/api/reports", status_code=201)
def create_report(
    hazard: Annotated[Hazard, Form()],
    description: Annotated[str, Form(max_length=1000)],
    lat: Annotated[float, Form(ge=config.INDIA_BOUNDS["south"], le=config.INDIA_BOUNDS["north"])],
    lon: Annotated[float, Form(ge=config.INDIA_BOUNDS["west"], le=config.INDIA_BOUNDS["east"])],
    photo: Annotated[UploadFile | None, File()] = None,
) -> Report:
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
            hazard.value, text, lat, lon, photo_path.name if photo_path else None
        )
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


app.mount("/", StaticFiles(directory=config.FRONTEND, html=True, check_dir=False), name="frontend")
