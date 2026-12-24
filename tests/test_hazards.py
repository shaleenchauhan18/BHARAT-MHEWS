import math
import time

import pytest

from backend import data_sources, hazards
from backend.zones import ZONES, ZONES_BY_ID

NOW = 1_800_000_000.0


def event(zone, magnitude=7.0, depth=10.0, age_hours=0.0, tsunami=False):
    return {
        "lat": zone.lat,
        "lon": zone.lon + 0.3,
        "magnitude": magnitude,
        "depth_km": depth,
        "time": NOW - age_hours * 3600,
        "tsunami_flag": tsunami,
    }


def conditions(zone, overrides=None):
    series = data_sources.sample_weather()[zone.id]
    index = data_sources.current_index(series["time"], time.time())
    normals = data_sources.load_normals()[zone.id]
    return hazards.build_conditions(zone, series, index, normals, overrides)


@pytest.mark.parametrize(
    ("score", "tier"),
    [
        (0, "green"),
        (29.99, "green"),
        (30, "yellow"),
        (49.99, "yellow"),
        (50, "orange"),
        (74.99, "orange"),
        (75, "red"),
        (100, "red"),
    ],
)
def test_tier_edges(score, tier):
    assert hazards.tier_for(score) == tier


@pytest.mark.parametrize("values", [(0,) * 6, (100,) * 6, (90, 5, 5, 5, 5, 5), (40, 39, 38, 1, 2, 3)])
def test_composite_is_bounded_and_never_below_highest(values):
    result = hazards.composite_score(dict(zip(hazards.HAZARDS, values, strict=True)))
    assert max(values) <= result <= 100


def test_zones_are_complete_and_unique():
    assert len(ZONES) == 24 == len(ZONES_BY_ID)
    assert set(data_sources.load_normals()) == set(ZONES_BY_ID)
    for zone in ZONES:
        assert 6 <= zone.lat <= 37.5 and 68 <= zone.lon <= 97.5
        assert zone.seismic_zone in hazards.SEISMIC_BASELINE
        for value in (
            zone.terrain_susceptibility,
            zone.drainage_proximity,
            zone.surge_exposure,
            zone.vegetation_index,
        ):
            assert 0 <= value <= 1


def test_normals_are_plausible():
    for values in data_sources.load_normals().values():
        assert len(values["max_c"]) == len(values["mean_c"]) == 12
        for maximum, mean in zip(values["max_c"], values["mean_c"], strict=True):
            assert -25 < mean < maximum < 48


def test_seismic_baseline_alone_is_green():
    for zone in ZONES:
        score, advisory = hazards.earthquake_score(zone, [], NOW)
        assert hazards.tier_for(score) == "green"
        assert advisory is None


def test_earthquake_score_falls_with_age_depth_and_distance():
    zone = ZONES_BY_ID["delhi"]
    near, _ = hazards.earthquake_score(zone, [event(zone)], NOW)
    old, _ = hazards.earthquake_score(zone, [event(zone, age_hours=100)], NOW)
    deep, _ = hazards.earthquake_score(zone, [event(zone, depth=300)], NOW)
    far, _ = hazards.earthquake_score(ZONES_BY_ID["kochi"], [event(zone)], NOW)
    assert near >= 75
    assert near > old and near > deep and near > far


def test_tsunami_needs_coast_flag_shallow_depth_and_magnitude():
    coast, inland = ZONES_BY_ID["nicobar"], ZONES_BY_ID["delhi"]
    assert hazards.earthquake_score(coast, [event(coast, 8.5, tsunami=True)], NOW)[1]
    assert not hazards.earthquake_score(coast, [event(coast, 8.5)], NOW)[1]
    assert not hazards.earthquake_score(coast, [event(coast, 6.0, tsunami=True)], NOW)[1]
    assert not hazards.earthquake_score(coast, [event(coast, 8.5, 200, tsunami=True)], NOW)[1]
    assert not hazards.earthquake_score(inland, [event(inland, 8.5, tsunami=True)], NOW)[1]


def test_heat_index_matches_published_values():
    assert hazards.heat_index_c(32.2, 70) == pytest.approx(41, abs=1)
    assert hazards.heat_index_c(20, 50) == pytest.approx(19.4, abs=1)


def test_rain_override_keeps_earlier_rain():
    zone = ZONES_BY_ID["mumbai"]
    series = data_sources.sample_weather()[zone.id]
    index = data_sources.current_index(series["time"])
    series["precipitation"][index - 30] = 40
    series["precipitation"][index - 2] = 10
    result = hazards.build_conditions(
        zone, series, index, data_sources.load_normals()[zone.id], {"rainfall_24h_mm": 100}
    )
    assert result["rain_24h_mm"] == 100
    assert result["rain_72h_mm"] == 140
    assert result["days_since_rain"] == 0


def test_temperature_override_dries_the_air():
    zone = ZONES_BY_ID["nagpur"]
    before, after = conditions(zone), conditions(zone, {"temperature_c": 47})
    assert after["humidity_pct"] < before["humidity_pct"]
    assert after["heat_index_c"] > before["heat_index_c"]


def test_missing_readings_become_nan_not_errors():
    zone = ZONES_BY_ID["patna"]
    series = data_sources.sample_weather()[zone.id]
    index = data_sources.current_index(series["time"])
    series["cape"][index] = None
    series["relative_humidity_2m"][index] = None
    result = hazards.build_conditions(zone, series, index, data_sources.load_normals()[zone.id])
    assert math.isnan(result["cape_jkg"]) and math.isnan(result["heat_index_c"])
    scores = hazards.score_conditions([result], [10])[0]
    assert all(0 <= score <= 100 for score in scores.values())


def test_scenario_rain_wets_the_soil_up_to_a_limit():
    zone = ZONES_BY_ID["wayanad"]
    dry = conditions(zone)["soil_moisture"]
    some = conditions(zone, {"rainfall_24h_mm": 40})["soil_moisture"]
    flood = conditions(zone, {"rainfall_24h_mm": 500})["soil_moisture"]
    assert dry < some < flood == hazards.FULL_SOIL_MOISTURE
    chosen = conditions(zone, {"rainfall_24h_mm": 500, "soil_moisture": 0.1})
    assert chosen["soil_moisture"] == 0.1


def test_a_minor_second_hazard_does_not_raise_the_overall_score():
    quiet = {**dict.fromkeys(hazards.HAZARDS, 0.0), "earthquake": 28.0, "wildfire": 25.0}
    assert hazards.composite_score(quiet) == 28
    assert hazards.composite_score({**quiet, "wildfire": 60.0, "flood": 50.0}) == pytest.approx(61.2)
