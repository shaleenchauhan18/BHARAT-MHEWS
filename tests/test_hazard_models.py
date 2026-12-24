import math

import numpy as np
import pytest

from backend import hazard_models, replays
from backend.hazards import WEATHER_HAZARDS

CALM = {
    "rain_24h_mm": 0,
    "rain_72h_mm": 0,
    "soil_moisture": 0.2,
    "drainage_proximity": 0.7,
    "wind_speed_kmh": 8,
    "wind_gust_kmh": 15,
    "pressure_fall_24h_hpa": 0,
    "pressure_deficit_hpa": 0,
    "coast_distance_km": 1,
    "slope_deg": 30,
    "terrain_susceptibility": 0.9,
    "temperature_max_24h_c": 26,
    "temperature_anomaly_c": 0,
    "humidity_pct": 75,
    "elevation_m": 50,
    "vapour_pressure_deficit_kpa": 0.7,
    "days_since_rain": 0,
    "vegetation_index": 0.7,
}
SEVERE = {
    "flood": {"rain_24h_mm": 250, "rain_72h_mm": 350, "soil_moisture": 0.45},
    "cyclone": {
        "wind_speed_kmh": 110,
        "wind_gust_kmh": 160,
        "pressure_fall_24h_hpa": 18,
        "pressure_deficit_hpa": 35,
        "rain_24h_mm": 150,
    },
    "landslide": {"rain_24h_mm": 250, "rain_72h_mm": 400, "soil_moisture": 0.45},
    "heatwave": {"temperature_max_24h_c": 47, "temperature_anomaly_c": 8, "humidity_pct": 12},
    "wildfire": {
        "temperature_max_24h_c": 36,
        "humidity_pct": 20,
        "wind_speed_kmh": 25,
        "vapour_pressure_deficit_kpa": 4.5,
        "days_since_rain": 7,
        "soil_moisture": 0.08,
    },
}
RANGES = {
    "rain_24h_mm": (0, 500),
    "rain_72h_mm": (0, 700),
    "soil_moisture": (0.05, 0.5),
    "wind_speed_kmh": (0, 200),
    "wind_gust_kmh": (0, 280),
    "pressure_fall_24h_hpa": (-10, 40),
    "temperature_max_24h_c": (0, 50),
    "temperature_anomaly_c": (-8, 12),
    "humidity_pct": (5, 100),
    "days_since_rain": (0, 7),
}
LOWERS_RISK = {("heatwave", "humidity_pct"), ("wildfire", "humidity_pct"), ("wildfire", "soil_moisture")}


def score(hazard, **changes):
    return hazard_models.predict_scores(hazard, [{**CALM, **changes}])[0]


@pytest.mark.parametrize("hazard", WEATHER_HAZARDS)
def test_calm_weather_is_normal_and_severe_weather_is_red(hazard):
    assert score(hazard) < 30
    assert score(hazard, **SEVERE[hazard]) >= 75


@pytest.mark.parametrize("hazard", WEATHER_HAZARDS)
def test_inputs_never_push_a_score_the_wrong_way(hazard):
    for name in hazard_models.load_models()["hazards"][hazard]["inputs"]:
        if name not in RANGES:
            continue
        rows = [{**CALM, name: value} for value in np.linspace(*RANGES[name], 60)]
        steps = np.diff(hazard_models.predict_scores(hazard, rows))
        if (hazard, name) in LOWERS_RISK:
            steps = -steps
        assert (steps >= -1e-9).all(), name


@pytest.mark.parametrize("hazard", WEATHER_HAZARDS)
def test_missing_readings_still_give_a_score(hazard):
    result = score(hazard, **dict.fromkeys(CALM, math.nan))
    assert 0 <= result <= 100


@pytest.mark.parametrize("hazard", WEATHER_HAZARDS)
def test_levels_are_in_order(hazard):
    points = hazard_models.load_models()["hazards"][hazard]["score_points"]
    assert points["score"] == [0, 30, 50, 75, 100]
    assert points["predictor"] == sorted(set(points["predictor"]))


@pytest.mark.parametrize("hazard", WEATHER_HAZARDS)
def test_new_models_catch_more_than_the_first_ones(hazard):
    test = hazard_models.load_models()["hazards"][hazard]["test"]
    new, old = test["methods"]["model"], test["methods"]["first_model"]
    assert new["auc"] > old["auc"]
    assert new["levels"]["watch"]["caught"] >= old["levels"]["watch"]["caught"]
    for level in ("alert", "action"):
        assert new["levels"][level]["caught"] > old["levels"][level]["caught"]
    # No level was made to look better by raising more false alarms.
    for level in ("watch", "alert", "action"):
        share = "quiet_days_flagged_share"
        assert new["levels"][level][share] <= old["levels"][level][share]


def test_replays_use_models_that_never_saw_the_replayed_year():
    unseen = hazard_models.load_models(for_replays=True)
    assert {scenario.end_time.year for scenario in replays.SCENARIOS.values()} == {
        unseen["left_out_year"]
    }
    assert unseen["hazards"]["flood"]["weights"] != (
        hazard_models.load_models()["hazards"]["flood"]["weights"]
    )
