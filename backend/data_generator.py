import numpy as np
import pandas as pd

from backend import config
from backend.data_sources import saturation_vapour_pressure

SITE_COUNT = 300
ROWS_PER_SITE = 20
MISSING_RATE = 0.03

FEATURES: dict[str, dict[str, int]] = {
    "flood": {
        "rain_24h_mm": 1,
        "rain_72h_mm": 1,
        "basin_saturation": 1,
        "drainage_proximity": 1,
    },
    "cyclone": {
        "wind_speed_kmh": 1,
        "wind_gust_kmh": 1,
        "pressure_fall_24h_hpa": 1,
        "surge_exposure": 1,
        "coast_distance_km": -1,
    },
    "landslide": {
        "slope_deg": 1,
        "rain_72h_mm": 1,
        "soil_moisture": 1,
        "terrain_susceptibility": 1,
    },
    "heatwave": {
        "temperature_anomaly_c": 1,
        "heat_index_c": 1,
        "cape_jkg": 1,
    },
    "wildfire": {
        "temperature_c": 1,
        "humidity_pct": -1,
        "wind_speed_kmh": 1,
        "vapour_pressure_deficit_kpa": 1,
        "vegetation_index": 1,
        "days_since_rain": 1,
    },
}
STATIC_FEATURES = {
    "drainage_proximity",
    "surge_exposure",
    "coast_distance_km",
    "slope_deg",
    "terrain_susceptibility",
    "vegetation_index",
}


def flood_severity(frame: pd.DataFrame) -> pd.Series:
    rain = np.maximum(frame.rain_24h_mm / 200, frame.rain_72h_mm / 350).clip(0, 1.4)
    return rain * (0.55 + 0.25 * frame.basin_saturation + 0.35 * frame.drainage_proximity)


def cyclone_severity(frame: pd.DataFrame) -> pd.Series:
    wind = np.maximum(frame.wind_speed_kmh / 110, frame.wind_gust_kmh / 140).clip(0, 1.6)
    pressure = (frame.pressure_fall_24h_hpa / 25).clip(0, 1.4)
    exposure = 0.45 + 0.4 * np.exp(-frame.coast_distance_km / 150) + 0.3 * frame.surge_exposure
    return (0.6 * wind + 0.35 * pressure) * exposure


def landslide_severity(frame: pd.DataFrame) -> pd.Series:
    rain = (frame.rain_72h_mm / 250).clip(0, 1.4)
    soil = (frame.soil_moisture / 0.45).clip(0, 1.2)
    slope = (frame.slope_deg / 35).clip(0, 1.2)
    return slope * (0.65 * rain + 0.25 * soil) * (0.5 + 0.6 * frame.terrain_susceptibility)


def heatwave_severity(frame: pd.DataFrame) -> pd.Series:
    anomaly = (frame.temperature_anomaly_c / 8).clip(0, 1.3)
    heat_index = ((frame.heat_index_c - 32) / 16).clip(0, 1.3)
    heat = np.where(heat_index > 0, 0.35 * anomaly + 0.65 * heat_index, 0)
    storm = 0.65 * (frame.cape_jkg / 4000).clip(0, 1.4)
    return pd.Series(np.maximum(heat, storm), index=frame.index)


def wildfire_severity(frame: pd.DataFrame) -> pd.Series:
    weather = (
        0.25 * ((frame.temperature_c - 15) / 25).clip(0, 1.2)
        + 0.25 * ((70 - frame.humidity_pct) / 55).clip(0, 1.2)
        + 0.15 * (frame.wind_speed_kmh / 40).clip(0, 1.4)
        + 0.20 * (frame.vapour_pressure_deficit_kpa / 4).clip(0, 1.3)
        + 0.15 * (frame.days_since_rain / 7).clip(0, 1)
    )
    return weather * (0.4 + 0.7 * frame.vegetation_index)


SEVERITY = {
    "flood": (flood_severity, 0.50),
    "cyclone": (cyclone_severity, 0.50),
    "landslide": (landslide_severity, 0.50),
    "heatwave": (heatwave_severity, 0.50),
    "wildfire": (wildfire_severity, 0.65),
}


def sample_feature(name: str, size: int, rng: np.random.Generator) -> np.ndarray:
    ranges = {
        "basin_saturation": (0.05, 1.0),
        "drainage_proximity": (0.1, 1.0),
        "surge_exposure": (0.0, 1.0),
        "slope_deg": (0.0, 45.0),
        "soil_moisture": (0.05, 0.55),
        "terrain_susceptibility": (0.0, 1.0),
        "vegetation_index": (0.1, 0.95),
        "temperature_anomaly_c": (-8.0, 12.0),
        "heat_index_c": (0.0, 60.0),
    }
    if name in ranges:
        return rng.uniform(*ranges[name], size)
    if name == "coast_distance_km":
        return np.where(rng.random(size) < 0.5, rng.uniform(0, 100, size), rng.uniform(100, 1200, size))
    if name == "cape_jkg":
        return np.minimum(rng.exponential(1300, size), 6000)
    raise KeyError(name)


def sample_fire_weather(size: int, rng: np.random.Generator) -> dict[str, np.ndarray]:
    dryness = rng.random(size)
    temperature = np.clip(8 + 34 * dryness + rng.normal(0, 5, size), -5, 50)
    humidity = np.clip(95 - 80 * dryness + rng.normal(0, 9, size), 4, 100)
    saturation = np.array([saturation_vapour_pressure(value) for value in temperature])
    return {
        "temperature_c": temperature,
        "humidity_pct": humidity,
        "vapour_pressure_deficit_kpa": saturation * (1 - humidity / 100),
        "days_since_rain": np.clip(9 * dryness + rng.normal(0, 1.5, size), 0, 7),
    }


def generate(hazard: str, seed: int = config.RANDOM_SEED) -> tuple[pd.DataFrame, pd.Series, pd.Series]:
    rng = np.random.default_rng([seed, list(FEATURES).index(hazard)])
    size = SITE_COUNT * ROWS_PER_SITE
    sites = np.repeat(np.arange(SITE_COUNT), ROWS_PER_SITE)
    values: dict[str, np.ndarray] = {}
    fire_weather = sample_fire_weather(size, rng) if hazard == "wildfire" else {}
    for name in FEATURES[hazard]:
        if name in STATIC_FEATURES:
            values[name] = np.repeat(sample_feature(name, SITE_COUNT, rng), ROWS_PER_SITE)
        elif name in fire_weather:
            values[name] = fire_weather[name]
        elif name == "rain_24h_mm":
            wet = rng.random(size) < 0.7
            values[name] = np.where(wet, np.minimum(rng.exponential(110, size), 600), 0)
        elif name == "rain_72h_mm":
            earlier = np.where(rng.random(size) < 0.6, rng.exponential(100, size), 0)
            daily = values.get("rain_24h_mm", rng.exponential(140, size) * (rng.random(size) < 0.6))
            values[name] = np.minimum(daily + earlier, 1000)
        elif name == "wind_speed_kmh":
            values[name] = np.minimum(rng.gamma(1.6, 28, size), 260)
        elif name == "wind_gust_kmh":
            values[name] = values["wind_speed_kmh"] * rng.uniform(1.2, 1.7, size)
        elif name == "pressure_fall_24h_hpa":
            values[name] = values["wind_speed_kmh"] * 0.2 + rng.normal(-2, 6, size)
        else:
            values[name] = sample_feature(name, size, rng)
    frame = pd.DataFrame(values)
    severity_function, midpoint = SEVERITY[hazard]
    probability = 1 / (1 + np.exp(-10 * (severity_function(frame) - midpoint)))
    labels = pd.Series((rng.random(size) < probability).astype(int), name="severe")
    frame = frame.mask(rng.random(frame.shape) < MISSING_RATE)
    return frame, labels, pd.Series(sites, name="site")
