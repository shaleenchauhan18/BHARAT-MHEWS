import math
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from statistics import median
from typing import Any

from backend import alerts, config, database, hazards
from backend.data_sources import (
    FORECAST_HOURS,
    Feed,
    current_index,
    get_earthquakes,
    get_weather,
    load_normals,
)
from backend.schemas import (
    EarthquakeEvent,
    EarthquakeFeed,
    FeedState,
    FeedSummary,
    ForecastPoint,
    HazardFilter,
    InputValue,
    LocalRain,
    Provenance,
    SimulatedZoneRisk,
    SimulationFeed,
    SimulationRequest,
    ZoneFeed,
    ZoneForecast,
    ZoneRisk,
)
from backend.zones import ZONES, ZONES_BY_ID, Zone

INPUT_DETAILS = {
    "rain_24h_mm": ("Rainfall, 24h", "mm", "weather"),
    "rain_72h_mm": ("Rainfall, 72h", "mm", "weather"),
    "basin_saturation": ("Basin saturation", "0–1", "sensor"),
    "drainage_proximity": ("Drainage proximity", "0–1", "static"),
    "wind_speed_kmh": ("Wind speed", "km/h", "weather"),
    "wind_gust_kmh": ("Wind gust", "km/h", "weather"),
    "pressure_fall_24h_hpa": ("Pressure fall, 24h", "hPa", "weather"),
    "surge_exposure": ("Surge exposure", "0–1", "static"),
    "coast_distance_km": ("Distance to coast", "km", "static"),
    "slope_deg": ("Slope angle", "°", "static"),
    "soil_moisture": ("Soil moisture", "m³/m³", "weather"),
    "terrain_susceptibility": ("Terrain susceptibility", "0–1", "static"),
    "pore_pressure_kpa": ("Slope pore pressure", "kPa", "sensor"),
    "temperature_c": ("Temperature", "°C", "weather"),
    "temperature_anomaly_c": ("24h maximum vs normal", "°C", "weather"),
    "heat_index_c": ("Heat index", "°C", "weather"),
    "humidity_pct": ("Relative humidity", "%", "weather"),
    "cape_jkg": ("Storm energy (CAPE)", "J/kg", "weather"),
    "vapour_pressure_deficit_kpa": ("Vapour pressure deficit", "kPa", "weather"),
    "vegetation_index": ("Vegetation index", "0–1", "static"),
    "days_since_rain": ("Days since rain (max 7)", "days", "weather"),
}
OVERRIDDEN_INPUTS = {
    "rainfall_24h_mm": {"rain_24h_mm", "rain_72h_mm", "days_since_rain"},
    "temperature_c": {
        "temperature_c",
        "temperature_anomaly_c",
        "heat_index_c",
        "humidity_pct",
        "vapour_pressure_deficit_kpa",
    },
    "wind_speed_kmh": {"wind_speed_kmh", "wind_gust_kmh"},
    "soil_moisture": {"soil_moisture"},
}


def feed_state(feed: Feed) -> FeedState:
    return FeedState(
        status=feed.status, fetched_at=feed.fetched_datetime, age_seconds=feed.age_seconds
    )


def describe_inputs(
    zone: Zone, conditions: dict[str, float], weather: Provenance, overrides: dict[str, float]
) -> dict[str, InputValue]:
    sources = {
        "weather": weather,
        "sensor": Provenance.simulated_sensor,
        "static": Provenance.static_reference,
    }
    changed = set().union(*(OVERRIDDEN_INPUTS.get(name, set()) for name in overrides))
    result = {}
    for key, (label, unit, group) in INPUT_DETAILS.items():
        value = conditions[key]
        result[key] = InputValue(
            label=label,
            value="unavailable" if math.isnan(value) else round(value, 2),
            unit=unit,
            source=Provenance.scenario_override if key in changed else sources[group],
        )
    result["seismic_zone"] = InputValue(
        label="Seismic zone", value=zone.seismic_zone, unit="", source=Provenance.static_reference
    )
    if "seismic_magnitude" in overrides:
        result["seismic_magnitude"] = InputValue(
            label="Scenario magnitude",
            value=overrides["seismic_magnitude"],
            unit="M",
            source=Provenance.scenario_override,
        )
    return result


def assess_zones(
    weather: Feed,
    earthquakes: Feed,
    now: float,
    hazard: HazardFilter,
    overrides: dict[str, float] | None = None,
    affected: set[str] | None = None,
) -> list[ZoneRisk]:
    return assess_moments(weather, earthquakes, [now], hazard, ZONES, overrides, affected)[0]


def assess_moments(
    weather: Feed,
    earthquakes: Feed,
    moments: list[float],
    hazard: HazardFilter,
    zones: tuple[Zone, ...],
    overrides: dict[str, float] | None = None,
    affected: set[str] | None = None,
    for_replays: bool = False,
) -> list[list[ZoneRisk]]:
    normals = load_normals()
    zone_overrides = [
        (overrides or {}) if affected is None or zone.id in affected else {} for zone in zones
    ]
    conditions = [
        hazards.build_conditions(
            zone,
            weather.payload[zone.id],
            current_index(weather.payload[zone.id]["time"], now),
            normals[zone.id],
            values,
        )
        for now in moments
        for zone, values in zip(zones, zone_overrides, strict=True)
    ]
    seismic = [
        hazards.earthquake_score(
            zone, earthquakes.payload, now, values.get("seismic_magnitude")
        )
        for now in moments
        for zone, values in zip(zones, zone_overrides, strict=True)
    ]
    scores = hazards.score_conditions(
        conditions, [score for score, _ in seismic], for_replays
    )
    results = []
    for zone, row, values, zone_scores, (_, advisory) in zip(
        zones * len(moments),
        conditions,
        zone_overrides * len(moments),
        scores,
        seismic,
        strict=True,
    ):
        composite = round(hazards.composite_score(zone_scores), 2)
        zone_scores = {name: round(score, 2) for name, score in zone_scores.items()}
        display = composite if hazard == HazardFilter.all else zone_scores[hazard.value]
        tier = hazards.tier_for(display)
        results.append(
            ZoneRisk(
                id=zone.id,
                name=zone.name,
                state=zone.state,
                region=zone.region,
                lat=zone.lat,
                lon=zone.lon,
                seismic_zone=zone.seismic_zone,
                scores=zone_scores,
                composite=composite,
                dominant_hazard=hazards.dominant_hazard(zone_scores),
                display_score=display,
                tier=tier,
                tier_label=config.TIER_LABELS[tier],
                advisory=advisory,
                inputs=describe_inputs(zone, row, weather.status, values),
                data_sources={
                    "weather": weather.status,
                    "earthquakes": earthquakes.status,
                    "terrain": Provenance.static_reference,
                    "temperature_normals": Provenance.static_reference,
                    "basin_saturation": Provenance.simulated_sensor,
                    "slope_pore_pressure": Provenance.simulated_sensor,
                },
            )
        )
    return [
        sorted(
            results[start : start + len(zones)], key=lambda item: item.display_score, reverse=True
        )
        for start in range(0, len(results), len(zones))
    ]


def add_local_rain(
    zones: list[ZoneRisk], weather: Feed, earthquakes: Feed, now: datetime
) -> None:
    """Rescore flood and landslide with rain measured near each zone in the last 24 hours."""
    nearby: dict[str, list[Any]] = {}
    for row in database.rain_since(now - timedelta(hours=config.RAIN_READING_HOURS)):
        if rain_distance_km(row) <= config.RAIN_READING_RADIUS_KM:
            nearby.setdefault(row["zone_id"], []).append(row)
    for zone in zones:
        rows = nearby.get(zone.id)
        if not rows:
            continue
        official = [row for row in rows if row["official"]]
        used = official or rows
        # The newest official reading counts. Volunteer readings use the median, so that one
        # mistake among several does not decide the result.
        rain = official[0]["rain_mm"] if official else median(row["rain_mm"] for row in rows)
        rescored = assess_moments(
            weather,
            earthquakes,
            [now.timestamp()],
            HazardFilter.all,
            (ZONES_BY_ID[zone.id],),
            {"rainfall_24h_mm": rain},
        )[0][0]
        model_rain = zone.inputs["rain_24h_mm"].value
        zone.local_rain = LocalRain(
            official=bool(official),
            rain_mm=round(rain, 1),
            readings=len(used),
            latest_at=used[0]["observed_at"],
            model_rain_mm=model_rain if isinstance(model_rain, float) else None,
            scores={name: rescored.scores[name] for name in ("flood", "landslide")},
        )


def rain_distance_km(row: Any) -> float:
    zone = ZONES_BY_ID[row["zone_id"]]
    return hazards.distance_km(zone.lat, zone.lon, row["lat"], row["lon"])


def summarise(zones: list[ZoneRisk]) -> FeedSummary:
    tiers = Counter(zone.tier.value for zone in zones)
    dominant = Counter(zone.dominant_hazard.value for zone in zones)
    return FeedSummary(
        zone_count=len(zones),
        average_score=round(sum(zone.display_score for zone in zones) / len(zones), 2),
        highest_zone_id=zones[0].id,
        tier_counts={tier: tiers[tier] for tier in config.TIER_LABELS},
        dominant_hazard_counts={hazard: dominant[hazard] for hazard in hazards.HAZARDS},
    )


def zone_feed(
    hazard: HazardFilter, weather: Feed | None = None, from_visitor: bool = False
) -> ZoneFeed:
    weather, earthquakes = weather or get_weather(), get_earthquakes()
    now = datetime.now(UTC)
    zones = assess_zones(weather, earthquakes, now.timestamp(), hazard)
    add_local_rain(zones, weather, earthquakes, now)
    reports = database.reports_since(now - timedelta(hours=config.CONFIRMATION_HOURS))
    return ZoneFeed(
        generated_at=now,
        hazard=hazard,
        summary=summarise(zones),
        feeds={"weather": feed_state(weather), "earthquakes": feed_state(earthquakes)},
        zones=zones,
        alerts=alerts.track_alerts(
            alerts.build_alerts(zones, hazard, now, reports=reports), now, from_visitor
        ),
        disclaimer=config.DISCLAIMER,
    )


def simulation_assumptions(overrides: dict[str, float]) -> list[str]:
    notes = ["Values not set in the scenario stay at their current readings."]
    if "rainfall_24h_mm" in overrides:
        notes.append("The 72h rainfall total is the scenario rain plus rain from the earlier 48h.")
        if "soil_moisture" not in overrides:
            notes.append("Scenario rain also wets the soil, until the soil is full.")
    if "temperature_c" in overrides:
        notes.append(
            "The scenario temperature is treated as the 24h maximum. Air moisture stays the same, "
            "so relative humidity changes."
        )
    if "wind_speed_kmh" in overrides:
        notes.append(f"Gusts are set to {hazards.GUST_FACTOR} times the wind speed.")
    if "seismic_magnitude" in overrides:
        notes.append(
            f"The earthquake is assumed to be {hazards.SIMULATED_DEPTH_KM:.0f} km deep and "
            f"{hazards.SIMULATED_DISTANCE_KM:.0f} km from each affected zone, and offshore for "
            "coastal zones. This is not a prediction."
        )
    return notes


def simulate(request: SimulationRequest, weather: Feed | None = None) -> SimulationFeed:
    weather, earthquakes, now = weather or get_weather(), get_earthquakes(), time.time()
    overrides = request.model_dump(exclude={"hazard", "zone_ids"}, exclude_none=True)
    affected = set(request.zone_ids) if request.zone_ids else None
    baseline = {
        zone.id: zone.composite
        for zone in assess_zones(weather, earthquakes, now, request.hazard)
    }
    zones = [
        SimulatedZoneRisk(
            **zone.model_dump(),
            affected=affected is None or zone.id in affected,
            baseline_composite=baseline[zone.id],
            delta=round(zone.composite - baseline[zone.id], 2),
        )
        for zone in assess_zones(weather, earthquakes, now, request.hazard, overrides, affected)
    ]
    return SimulationFeed(
        generated_at=datetime.now(UTC),
        hazard=request.hazard,
        simulated=True,
        summary=summarise(zones),
        feeds={"weather": feed_state(weather), "earthquakes": feed_state(earthquakes)},
        zones=zones,
        alerts=alerts.build_alerts(
            zones, request.hazard, datetime.fromtimestamp(now, UTC), exercise=True
        ),
        disclaimer=config.DISCLAIMER,
        assumptions=simulation_assumptions(overrides),
    )


def zone_forecast(zone: Zone, weather: Feed | None = None) -> ZoneForecast:
    weather, earthquakes, now = weather or get_weather(), get_earthquakes(), time.time()
    series = weather.payload[zone.id]
    start = current_index(series["time"], now) + 1
    indices = range(start, start + FORECAST_HOURS)
    normals = load_normals()[zone.id]
    conditions = [hazards.build_conditions(zone, series, index, normals) for index in indices]
    seismic, _ = hazards.earthquake_score(zone, earthquakes.payload, now)
    points = []
    for index, scores in zip(
        indices, hazards.score_conditions(conditions, [seismic] * FORECAST_HOURS), strict=True
    ):
        composite = round(hazards.composite_score(scores), 2)
        points.append(
            ForecastPoint(
                time=datetime.fromtimestamp(series["time"][index], UTC),
                scores={name: round(score, 2) for name, score in scores.items()},
                composite=composite,
                tier=hazards.tier_for(composite),
            )
        )
    return ZoneForecast(
        zone_id=zone.id,
        zone_name=zone.name,
        source_status=weather.status,
        points=points,
        note="Earthquake risk is held at its current level. Earthquakes cannot be forecast.",
    )


def earthquake_feed(days: int, min_magnitude: float) -> EarthquakeFeed:
    feed = get_earthquakes()
    oldest = time.time() - days * 86400
    is_sample = feed.status == Provenance.sample_fallback
    events = []
    for event in feed.payload:
        if not is_sample and (event["time"] < oldest or event["magnitude"] < min_magnitude):
            continue
        nearest, distance = nearest_zone(event)
        events.append(
            EarthquakeEvent(
                **{**event, "time": datetime.fromtimestamp(event["time"], UTC)},
                nearest_zone_id=nearest.id,
                nearest_zone_km=round(distance, 1),
            )
        )
    note = (
        "No live or cached feed is available. These are historical samples and do not affect scores."
        if is_sample
        else "Observed events only. This feed does not predict earthquakes."
    )
    return EarthquakeFeed(
        source_status=feed.status,
        fetched_at=feed.fetched_datetime,
        count=len(events),
        events=events,
        note=note,
    )


def nearest_zone(event: dict[str, Any]) -> tuple[Zone, float]:
    distances = (
        (zone, hazards.distance_km(zone.lat, zone.lon, event["lat"], event["lon"]))
        for zone in ZONES
    )
    return min(distances, key=lambda item: item[1])
