import math
from datetime import datetime
from typing import Any

from backend import config, hazard_models
from backend.data_sources import (
    HOUR,
    IST,
    saturation_vapour_pressure,
    simulated_basin_saturation,
    simulated_pore_pressure,
)
from backend.zones import Zone

WEATHER_HAZARDS = ("flood", "cyclone", "landslide", "heatwave", "wildfire")
HAZARDS = ("flood", "cyclone", "landslide", "heatwave", "earthquake", "wildfire")
SEISMIC_BASELINE = {"I": 2.0, "II": 5.0, "III": 12.0, "IV": 20.0, "V": 28.0}
WET_HOUR_MM = 0.5
NORMAL_PRESSURE_HPA = 1010.0
GUST_FACTOR = 1.4
SOIL_DEPTH_MM = 500.0
FULL_SOIL_MOISTURE = 0.45
SIMULATED_DISTANCE_KM = 50.0
SIMULATED_DEPTH_KM = 10.0


def tier_for(score: float) -> str:
    return next(tier for threshold, tier in config.TIER_THRESHOLDS if score >= threshold)


def composite_score(scores: dict[str, float]) -> float:
    """Take the highest score, and add a little when a second hazard is at Watch or above."""
    highest, second = sorted(scores.values(), reverse=True)[:2]
    extra = max(0.0, second - config.ALERT_MINIMUM_SCORE)
    return highest + 0.15 * extra * (100 - highest) / 100


def dominant_hazard(scores: dict[str, float]) -> str:
    return max(HAZARDS, key=lambda hazard: scores[hazard])


def distance_km(lat_a: float, lon_a: float, lat_b: float, lon_b: float) -> float:
    phi_a, phi_b = math.radians(lat_a), math.radians(lat_b)
    delta_phi = phi_b - phi_a
    delta_lambda = math.radians(lon_b - lon_a)
    value = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi_a) * math.cos(phi_b) * math.sin(delta_lambda / 2) ** 2
    )
    return 2 * 6371 * math.asin(min(1.0, math.sqrt(value)))


def heat_index_c(temperature_c: float, humidity_pct: float) -> float:
    if math.isnan(temperature_c) or math.isnan(humidity_pct):
        return math.nan
    t = temperature_c * 9 / 5 + 32
    r = humidity_pct
    simple = 0.5 * (t + 61 + (t - 68) * 1.2 + r * 0.094)
    if (simple + t) / 2 < 80:
        return (simple - 32) * 5 / 9
    value = (
        -42.379
        + 2.04901523 * t
        + 10.14333127 * r
        - 0.22475541 * t * r
        - 0.00683783 * t * t
        - 0.05481717 * r * r
        + 0.00122874 * t * t * r
        + 0.00085282 * t * r * r
        - 0.00000199 * t * t * r * r
    )
    if r < 13 and 80 <= t <= 112:
        value -= (13 - r) / 4 * math.sqrt((17 - abs(t - 95)) / 17)
    elif r > 85 and 80 <= t <= 87:
        value += (r - 85) / 10 * (87 - t) / 5
    return (value - 32) * 5 / 9


def at(values: list[float | None], index: int) -> float:
    value = values[index]
    return math.nan if value is None else float(value)


def trailing_sum(values: list[float | None], index: int, hours: int) -> float:
    window = [value for value in values[max(0, index - hours + 1) : index + 1] if value is not None]
    return float(sum(window)) if window else math.nan


def days_since_rain(values: list[float | None], index: int) -> float:
    for offset in range(min(index + 1, 168)):
        value = values[index - offset]
        if value is not None and value >= WET_HOUR_MM:
            return offset / 24
    return 7.0


def build_conditions(
    zone: Zone,
    series: dict[str, list],
    index: int,
    normals: dict[str, list[float]],
    overrides: dict[str, float] | None = None,
) -> dict[str, float]:
    overrides = overrides or {}
    local = datetime.fromtimestamp(series["time"][index], IST)
    rain = series["precipitation"]
    temperatures = [
        value for value in series["temperature_2m"][max(0, index - 23) : index + 1] if value is not None
    ]
    conditions = {
        "temperature_c": at(series["temperature_2m"], index),
        "temperature_max_24h_c": max(temperatures, default=math.nan),
        "humidity_pct": at(series["relative_humidity_2m"], index),
        "wind_speed_kmh": at(series["wind_speed_10m"], index),
        "wind_gust_kmh": at(series["wind_gusts_10m"], index),
        "pressure_fall_24h_hpa": at(series["pressure_msl"], index - 24)
        - at(series["pressure_msl"], index),
        "pressure_deficit_hpa": NORMAL_PRESSURE_HPA - at(series["pressure_msl"], index),
        "rain_24h_mm": trailing_sum(rain, index, 24),
        "rain_72h_mm": trailing_sum(rain, index, 72),
        "days_since_rain": days_since_rain(rain, index),
        "cape_jkg": at(series["cape"], index),
        "soil_moisture": at(series["soil_moisture_9_to_27cm"], index),
        "vapour_pressure_deficit_kpa": at(series["vapour_pressure_deficit"], index),
        "drainage_proximity": zone.drainage_proximity,
        "surge_exposure": zone.surge_exposure,
        "coast_distance_km": zone.coast_distance_km,
        "slope_deg": zone.slope_deg,
        "terrain_susceptibility": zone.terrain_susceptibility,
        "vegetation_index": zone.vegetation_index,
        "elevation_m": float(zone.elevation_m),
    }
    if "rainfall_24h_mm" in overrides:
        rainfall = overrides["rainfall_24h_mm"]
        measured = conditions["rain_24h_mm"]
        earlier = conditions["rain_72h_mm"] - measured
        conditions["rain_24h_mm"] = rainfall
        conditions["rain_72h_mm"] = rainfall + (0 if math.isnan(earlier) else max(0, earlier))
        if rainfall >= 2.5:
            conditions["days_since_rain"] = 0.0
        # Extra rain soaks into the soil until it can hold no more.
        extra = rainfall - (0 if math.isnan(measured) else measured)
        soil = conditions["soil_moisture"]
        if extra > 0 and not math.isnan(soil):
            wetter = soil + extra / SOIL_DEPTH_MM
            conditions["soil_moisture"] = max(soil, min(FULL_SOIL_MOISTURE, wetter))
    if "temperature_c" in overrides:
        temperature = overrides["temperature_c"]
        original = conditions["temperature_c"]
        humidity = conditions["humidity_pct"]
        if not math.isnan(original) and not math.isnan(humidity):
            vapour = saturation_vapour_pressure(original) * humidity / 100
            humidity = min(100.0, 100 * vapour / saturation_vapour_pressure(temperature))
        conditions["temperature_c"] = temperature
        conditions["temperature_max_24h_c"] = temperature
        conditions["humidity_pct"] = humidity
        conditions["vapour_pressure_deficit_kpa"] = saturation_vapour_pressure(temperature) * (
            1 - humidity / 100
        )
    if "wind_speed_kmh" in overrides:
        conditions["wind_speed_kmh"] = overrides["wind_speed_kmh"]
        conditions["wind_gust_kmh"] = overrides["wind_speed_kmh"] * GUST_FACTOR
    if "soil_moisture" in overrides:
        conditions["soil_moisture"] = overrides["soil_moisture"]
    conditions["temperature_anomaly_c"] = (
        conditions["temperature_max_24h_c"] - normals["max_c"][local.month - 1]
    )
    conditions["heat_index_c"] = heat_index_c(conditions["temperature_c"], conditions["humidity_pct"])
    soil = 0.25 if math.isnan(conditions["soil_moisture"]) else conditions["soil_moisture"]
    rain_72h = 0.0 if math.isnan(conditions["rain_72h_mm"]) else conditions["rain_72h_mm"]
    conditions["basin_saturation"] = simulated_basin_saturation(zone, soil, rain_72h)
    conditions["pore_pressure_kpa"] = simulated_pore_pressure(zone, soil, rain_72h)
    return conditions


def shaking_severity(magnitude: float, distance: float, depth: float, age_hours: float) -> float:
    hypocentral = max(5.0, math.hypot(distance, depth))
    intensity = 1.5 * magnitude - 3.5 * math.log10(hypocentral) + 3
    return min(1.0, max(0.0, (intensity - 3) / 6)) * math.exp(-max(0.0, age_hours) / 72)


def tsunami_score(zone: Zone, event: dict[str, Any], distance: float, age_hours: float) -> float:
    eligible = (
        zone.is_coastal
        and event["tsunami_flag"]
        and event["magnitude"] >= 6.5
        and event["depth_km"] <= 70
        and age_hours <= 24
        and distance <= 3500
    )
    if not eligible:
        return 0.0
    return min(100.0, max(0.0, 60 + 20 * (event["magnitude"] - 6.5) - distance / 100))


def earthquake_score(
    zone: Zone,
    events: list[dict[str, Any]],
    now: float,
    simulated_magnitude: float | None = None,
) -> tuple[float, str | None]:
    baseline = SEISMIC_BASELINE[zone.seismic_zone]
    severity = 0.0
    tsunami = 0.0
    for event in events:
        distance = distance_km(zone.lat, zone.lon, event["lat"], event["lon"])
        age_hours = (now - event["time"]) / HOUR
        severity = max(
            severity, shaking_severity(event["magnitude"], distance, event["depth_km"], age_hours)
        )
        tsunami = max(tsunami, tsunami_score(zone, event, distance, age_hours))
    if simulated_magnitude is not None:
        severity = max(
            severity,
            shaking_severity(simulated_magnitude, SIMULATED_DISTANCE_KM, SIMULATED_DEPTH_KM, 0),
        )
        scenario = {
            "magnitude": simulated_magnitude,
            "depth_km": SIMULATED_DEPTH_KM,
            "tsunami_flag": True,
        }
        tsunami = max(tsunami, tsunami_score(zone, scenario, SIMULATED_DISTANCE_KM, 0))
    shaking = baseline + (100 - baseline) * severity
    advisory = (
        "Possible tsunami source. Check INCOIS for official tsunami bulletins."
        if tsunami >= 30
        else None
    )
    return max(shaking, tsunami), advisory


def score_conditions(
    conditions: list[dict[str, float]],
    earthquake_scores: list[float],
    for_replays: bool = False,
) -> list[dict[str, float]]:
    columns = {
        hazard: hazard_models.predict_scores(hazard, conditions, for_replays)
        for hazard in WEATHER_HAZARDS
    }
    columns["earthquake"] = earthquake_scores
    return [
        {hazard: columns[hazard][position] for hazard in HAZARDS}
        for position in range(len(conditions))
    ]
