import math
import time

import httpx
import pytest

from backend import config, data_sources, hazards
from backend.hazards import HAZARDS
from backend.zones import ZONES
from tests.conftest import earthquake_response, weather_response

ENDPOINTS = [
    "/",
    "/api/health",
    "/api/metadata",
    "/api/zones?hazard=all",
    "/api/earthquakes/live",
    "/api/zones/guwahati/forecast",
    "/api/model/metrics",
    "/api/reports",
]


@pytest.mark.parametrize("path", ENDPOINTS)
def test_endpoints_return_200(client, path):
    assert client.get(path).status_code == 200


@pytest.mark.parametrize("path", ENDPOINTS)
def test_endpoints_survive_an_upstream_outage(client, upstream, path):
    upstream.mode = "timeout"
    assert client.get(path).status_code == 200


@pytest.mark.parametrize("hazard", ["all", *HAZARDS])
def test_zone_feed_contract(client, hazard):
    feed = client.get("/api/zones", params={"hazard": hazard}).json()
    scores = [zone["display_score"] for zone in feed["zones"]]
    assert len(scores) == 24
    assert scores == sorted(scores, reverse=True)
    assert sum(feed["summary"]["tier_counts"].values()) == 24
    for zone in feed["zones"]:
        assert set(zone["scores"]) == set(HAZARDS)
        expected = zone["composite"] if hazard == "all" else zone["scores"][hazard]
        assert zone["display_score"] == expected
        assert zone["scores"][zone["dominant_hazard"]] == max(zone["scores"].values())
        assert zone["inputs"]["basin_saturation"]["source"] == "simulated_sensor"
        assert zone["inputs"]["temperature_c"]["source"] == "live_api"


def test_outage_is_labelled_as_sample_data(client, upstream):
    upstream.mode = "timeout"
    feed = client.get("/api/zones").json()
    assert feed["feeds"]["weather"]["status"] == "sample_fallback"
    assert feed["zones"][0]["inputs"]["temperature_c"]["source"] == "sample_fallback"
    earthquakes = client.get("/api/earthquakes/live").json()
    assert earthquakes["source_status"] == "sample_fallback"
    assert all(event["place"].startswith("SAMPLE") for event in earthquakes["events"])


def test_forecast_contract(client):
    forecast = client.get("/api/zones/puri/forecast").json()
    assert len(forecast["points"]) == 24
    assert len({point["scores"]["earthquake"] for point in forecast["points"]}) == 1
    assert client.get("/api/zones/atlantis/forecast").status_code == 404


def test_earthquake_filters(client, upstream):
    base = {"id": "a", "place": "Test", "depth_km": 10, "tsunami_flag": False, "lat": 28.6, "lon": 77.2}
    upstream.events = [
        {**base, "id": "new", "magnitude": 5.0, "time": time.time() - 3600},
        {**base, "id": "small", "magnitude": 3.2, "time": time.time() - 3600},
        {**base, "id": "old", "magnitude": 6.0, "time": time.time() - 10 * 86400},
    ]
    feed = client.get("/api/earthquakes/live?days=7&min_magnitude=4").json()
    assert [event["id"] for event in feed["events"]] == ["new"]
    assert feed["events"][0]["nearest_zone_id"] == "delhi"


def test_simulation_changes_only_the_chosen_zone_and_is_stateless(client):
    before = {zone["id"]: zone["composite"] for zone in client.get("/api/zones").json()["zones"]}
    body = {"hazard": "flood", "zone_ids": ["mumbai"], "rainfall_24h_mm": 350, "soil_moisture": 0.5}
    result = client.post("/api/simulate", json=body).json()
    assert result["simulated"] is True and result["assumptions"]
    zones = {zone["id"]: zone for zone in result["zones"]}
    assert zones["mumbai"]["tier"] == "red" and zones["mumbai"]["delta"] > 0
    assert zones["mumbai"]["inputs"]["rain_24h_mm"]["source"] == "scenario_override"
    assert all(zone["delta"] == 0 for name, zone in zones.items() if name != "mumbai")
    after = {zone["id"]: zone["composite"] for zone in client.get("/api/zones").json()["zones"]}
    assert after == before


@pytest.mark.parametrize(
    ("override", "hazard", "zone"),
    [
        ({"rainfall_24h_mm": 350}, "landslide", "wayanad"),
        ({"wind_speed_kmh": 160}, "cyclone", "puri"),
        ({"temperature_c": 48}, "heatwave", "nagpur"),
        ({"seismic_magnitude": 7.5}, "earthquake", "shimla"),
    ],
)
def test_each_override_raises_its_hazard(client, override, hazard, zone):
    before = {item["id"]: item for item in client.get("/api/zones").json()["zones"]}
    result = client.post("/api/simulate", json={"hazard": hazard, **override}).json()
    after = {item["id"]: item for item in result["zones"]}
    assert after[zone]["scores"][hazard] > before[zone]["scores"][hazard] + 20


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"hazard": "flood"},
        {"hazard": "volcano", "rainfall_24h_mm": 10},
        {"rainfall_24h_mm": -1},
        {"soil_moisture": 0.9},
        {"seismic_magnitude": 12},
        {"rainfall_24h_mm": 10, "zone_ids": []},
        {"rainfall_24h_mm": 10, "zone_ids": ["atlantis"]},
        {"rainfall_24h_mm": 10, "unknown": 1},
    ],
)
def test_invalid_simulations_are_rejected(client, body):
    assert client.post("/api/simulate", json=body).status_code == 422


def test_invalid_hazard_is_rejected(client):
    assert client.get("/api/zones?hazard=volcano").status_code == 422


def test_metrics_state_their_limits(client):
    metrics = client.get("/api/model/metrics").json()
    assert "had not seen" in metrics["caveat"] and "live results will be worse" in metrics["caveat"]
    assert metrics["hazards"]["earthquake"]["method"] == "rule_based"
    assert {name for name, item in metrics["hazards"].items() if item["method"] == "ml"} == set(
        HAZARDS
    ) - {"earthquake"}


def test_every_weather_model_is_tested_on_real_events(client):
    metrics = client.get("/api/model/metrics").json()
    assert set(metrics["tests"]) == {"flood", "cyclone", "landslide", "heatwave", "wildfire"}
    for name, test in metrics["tests"].items():
        shown = metrics["hazards"][name]
        watch = test["methods"]["model"]["levels"]["watch"]
        assert shown["tested_on"] == "real_events" and test["events"] > 50
        assert shown["recall"] == round(watch["caught"] / test["events"], 4)
        assert shown["roc_auc"] == test["methods"]["model"]["auc"]
    assert metrics["hazards"]["earthquake"]["method"] == "rule_based"


def test_metadata_separates_live_and_simulated_feeds(client):
    kinds = {feed["type"] for feed in client.get("/api/metadata").json()["data_feeds"]}
    assert kinds == {"live_open_api", "simulated_ground_sensor", "static_reference"}


TIER_EDGES = [
    (0.0, "green"),
    (29.99, "green"),
    (29.996, "yellow"),
    (30.0, "yellow"),
    (49.99, "yellow"),
    (49.996, "orange"),
    (50.0, "orange"),
    (74.99, "orange"),
    (74.996, "red"),
    (75.0, "red"),
    (100.0, "red"),
]
LABELS = {
    "green": "Normal",
    "yellow": "Watch / Be Updated",
    "orange": "Alert / Be Prepared",
    "red": "Action / Take Action",
}
STAGES = {"yellow": "watch", "orange": "alert", "red": "action"}
ZERO_INPUTS = {
    "rainfall_24h_mm": 0,
    "temperature_c": 0,
    "wind_speed_kmh": 0,
    "soil_moisture": 0,
}


def tier_from_published_score(score):
    return next(tier for threshold, tier in config.TIER_THRESHOLDS if score >= threshold)


def fix_scores(monkeypatch, hazard, score):
    def fixed(conditions, *_):
        return [{name: score if name == hazard else 0.0 for name in HAZARDS} for _ in conditions]

    monkeypatch.setattr(hazards, "score_conditions", fixed)


def assert_scores_are_valid(feed):
    assert len(feed["zones"]) == 24
    for zone in feed["zones"]:
        for score in [*zone["scores"].values(), zone["composite"], zone["display_score"]]:
            assert math.isfinite(score) and 0 <= score <= 100
        assert zone["tier"] == tier_from_published_score(zone["display_score"])


@pytest.mark.parametrize("hazard", HAZARDS)
def test_hazard_filter_ranks_and_alerts_on_that_hazard_only(client, hazard):
    scenario = {"rainfall_24h_mm": 300, "wind_speed_kmh": 120, "temperature_c": 47, "seismic_magnitude": 7}
    feed = client.post("/api/simulate", json={"hazard": hazard, **scenario}).json()
    assert feed["hazard"] == hazard
    assert_scores_are_valid(feed)
    ranked = [zone["scores"][hazard] for zone in feed["zones"]]
    assert ranked == sorted(ranked, reverse=True)
    assert feed["summary"]["highest_zone_id"] == feed["zones"][0]["id"]
    assert {alert["hazard"] for alert in feed["alerts"]} == {hazard}


def test_hazard_filter_defaults_to_all_and_keeps_scores_unchanged(client):
    default, flood = client.get("/api/zones").json(), client.get("/api/zones?hazard=flood").json()
    assert default["hazard"] == "all"
    scores = {zone["id"]: zone["scores"] for zone in default["zones"]}
    assert scores == {zone["id"]: zone["scores"] for zone in flood["zones"]}


@pytest.mark.parametrize("value", ["", "FLOOD", "volcano", "flood,cyclone"])
def test_malformed_hazard_filters_are_rejected(client, value):
    assert client.get("/api/zones", params={"hazard": value}).status_code == 422


def test_metadata_publishes_the_four_tiers(client):
    tiers = client.get("/api/metadata").json()["tiers"]
    assert {item["tier"]: item["minimum_score"] for item in tiers} == {
        "red": 75,
        "orange": 50,
        "yellow": 30,
        "green": 0,
    }
    assert {item["tier"]: item["label"] for item in tiers} == LABELS


@pytest.mark.parametrize("hazard", ["all", "flood"])
@pytest.mark.parametrize(("score", "tier"), TIER_EDGES)
def test_published_score_and_tier_agree_at_every_edge(client, monkeypatch, score, tier, hazard):
    fix_scores(monkeypatch, "flood", score)
    feed = client.get("/api/zones", params={"hazard": hazard}).json()
    for zone in feed["zones"]:
        assert zone["display_score"] == round(score, 2)
        assert (zone["tier"], zone["tier_label"]) == (tier, LABELS[tier])
    assert feed["summary"]["tier_counts"] == {name: 24 * (name == tier) for name in LABELS}
    stages = {alert["stage"] for alert in feed["alerts"]}
    assert stages == ({STAGES[tier]} if tier in STAGES else set())


@pytest.mark.parametrize(("score", "tier"), TIER_EDGES)
def test_forecast_tiers_agree_at_every_edge(client, monkeypatch, score, tier):
    fix_scores(monkeypatch, "flood", score)
    points = client.get("/api/zones/puri/forecast").json()["points"]
    assert {(point["composite"], point["tier"]) for point in points} == {(round(score, 2), tier)}


def test_simulating_all_zeros_is_a_real_scenario(client):
    feed = client.post("/api/simulate", json=ZERO_INPUTS).json()
    assert_scores_are_valid(feed)
    for zone in feed["zones"]:
        assert zone["affected"] is True
        for key in ("rain_24h_mm", "temperature_c", "wind_speed_kmh", "wind_gust_kmh", "soil_moisture"):
            assert zone["inputs"][key]["value"] == 0
            assert zone["inputs"][key]["source"] == "scenario_override"
        assert all(zone["scores"][name] < 30 for name in ("flood", "cyclone", "heatwave", "wildfire"))


@pytest.mark.parametrize("name", ZERO_INPUTS)
def test_a_single_zero_counts_as_an_override(client, name):
    reply = client.post("/api/simulate", json={name: 0, "zone_ids": ["puri"]})
    assert reply.status_code == 200
    puri = next(zone for zone in reply.json()["zones"] if zone["id"] == "puri")
    assert "scenario_override" in {item["source"] for item in puri["inputs"].values()}


def respond_with(monkeypatch, values):
    def reply(request):
        if request.url.host != "api.open-meteo.com":
            return httpx.Response(200, json=earthquake_response())
        results = weather_response()
        for result in results:
            for name, value in values.items():
                result["hourly"][name] = [value] * len(result["hourly"]["time"])
        return httpx.Response(200, json=results)

    monkeypatch.setattr(
        data_sources, "create_client", lambda: httpx.Client(transport=httpx.MockTransport(reply))
    )


def test_weather_of_all_zeros_is_scored(client, monkeypatch):
    respond_with(monkeypatch, dict.fromkeys(data_sources.WEATHER_VARIABLES, 0))
    feed = client.get("/api/zones").json()
    assert feed["feeds"]["weather"]["status"] == "live_api"
    assert_scores_are_valid(feed)


def test_missing_weather_values_are_reported_not_invented(client, monkeypatch):
    missing = [name for name in data_sources.WEATHER_VARIABLES if name != "temperature_2m"]
    respond_with(monkeypatch, dict.fromkeys(missing))
    feed = client.get("/api/zones").json()
    assert_scores_are_valid(feed)
    for zone in feed["zones"]:
        assert zone["inputs"]["wind_speed_kmh"]["value"] == "unavailable"
        assert zone["inputs"]["rain_24h_mm"]["value"] == "unavailable"
    assert client.post("/api/simulate", json=ZERO_INPUTS).status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {"rainfall_24h_mm": 1000},
        {"temperature_c": -30},
        {"temperature_c": 55},
        {"wind_speed_kmh": 350},
        {"soil_moisture": 0.6},
        {"seismic_magnitude": 3},
        {"seismic_magnitude": 9.5},
    ],
)
def test_simulation_accepts_its_documented_limits(client, body):
    reply = client.post("/api/simulate", json=body)
    assert reply.status_code == 200
    assert_scores_are_valid(reply.json())


def test_more_rain_never_lowers_flood_or_landslide_risk(client):
    previous = None
    for rain in (0, 50, 150, 300, 600):
        feed = client.post("/api/simulate", json={"rainfall_24h_mm": rain}).json()
        current = {
            (zone["id"], name): zone["scores"][name]
            for zone in feed["zones"]
            for name in ("flood", "landslide")
        }
        if previous:
            assert all(current[key] >= previous[key] for key in current)
        previous = current


def test_simulation_covers_many_zones_and_labels_its_result(client):
    chosen = ["puri", "kolkata"]
    feed = client.post("/api/simulate", json={"wind_speed_kmh": 150, "zone_ids": chosen}).json()
    assert {zone["id"] for zone in feed["zones"] if zone["affected"]} == set(chosen)
    assert {zone["id"] for zone in feed["zones"]} == {zone.id for zone in ZONES}
    assert feed["disclaimer"] == config.DISCLAIMER
    assert all(alert["cap"]["status"] == "Exercise" for alert in feed["alerts"])


@pytest.mark.parametrize("content", [b"", b"not json", b"[]", b'{"rainfall_24h_mm": NaN}'])
def test_malformed_simulation_bodies_are_rejected(client, content):
    reply = client.post("/api/simulate", content=content, headers={"Content-Type": "application/json"})
    assert reply.status_code == 422
