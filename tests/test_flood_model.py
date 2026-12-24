import math

import numpy as np
import pytest

from backend import flood_model
from backend.data_sources import simulated_basin_saturation
from backend.zones import ZONES


def score(**changes):
    row = {
        "rain_24h_mm": 40,
        "rain_72h_mm": 80,
        "basin_saturation": 0.5,
        "drainage_proximity": 0.7,
        **changes,
    }
    return flood_model.flood_scores([row])[0]


def test_weights_and_score_points_never_reverse():
    model = flood_model.load_model()
    points = model["score_points"]
    assert all(weight >= 0 for weight in model["weights"])
    assert points["predictor"] == sorted(points["predictor"])
    assert points["score"] == [0, 30, 50, 75, 100]


def test_alarm_levels_match_the_limits_used_in_the_test():
    model = flood_model.load_model()
    levels = model["test"]["methods"]["new"]["levels"].values()
    assert [round(value, 3) for value in model["score_points"]["predictor"][1:4]] == [
        level["limit"] for level in levels
    ]


@pytest.mark.parametrize("name", ["rain_24h_mm", "basin_saturation", "drainage_proximity"])
def test_wetter_conditions_raise_the_score(name):
    low, high = (0, 200) if name == "rain_24h_mm" else (0.1, 1.0)
    assert score(**{name: high}) > score(**{name: low})


def test_dry_places_are_normal_and_extreme_rain_is_red():
    for zone in ZONES:
        for rain, soil, check in ((0, 0.15, lambda value: value < 30), (350, 0.45, lambda value: value >= 75)):
            basin = simulated_basin_saturation(zone, soil, rain)
            assert check(
                score(
                    rain_24h_mm=rain,
                    rain_72h_mm=rain,
                    basin_saturation=basin,
                    drainage_proximity=zone.drainage_proximity,
                )
            )


def test_missing_and_extreme_values_give_valid_scores():
    for value in (math.nan, 0, 1000):
        result = score(rain_24h_mm=value, rain_72h_mm=value)
        assert np.isfinite(result) and 0 <= result <= 100


def test_training_and_test_floods_do_not_overlap():
    test = flood_model.load_model()["test"]
    assert test["training_period"][1] < test["test_period"][0]
